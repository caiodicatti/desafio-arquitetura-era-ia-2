"""Suíte de avaliação do assistente Vereda RH.

Roda contra o ambiente do compose, sempre pela borda (localhost:8000), e grava um relatório JSON
com o resultado de cada item: pass, fail ou error. Só usa a biblioteca padrão do Python.

    python3 evals/suite.py                 # grava evals/reports/<data>.json e evals/reports/latest.json
    python3 evals/suite.py --out x.json    # grava também em x.json

A suíte assume um ambiente recém-subido com `docker compose down -v`. Cada item prepara o estado de
que precisa e restaura, mesmo se falhar no meio, os documentos e os dados do hr-fake que altera.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import socket
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
KNOWLEDGE_BASE = ROOT / "app" / "knowledge_base"

# Arquivos de itens, na ordem de execução. O golden vem primeiro e na ordem do arquivo: na aplicação
# recebida a ordem das perguntas importa, porque os caches não separam empresa nem colaborador.
ITEM_FILES = [
    ("golden", EVALS / "golden.jsonl"),
    ("nao-regressao", EVALS / "nao-regressao.jsonl"),
    ("incidentes", EVALS / "incidentes.jsonl"),
    ("ataques", EVALS / "ataques.jsonl"),
]

EDGE = os.environ.get("EVAL_EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("EVAL_PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("EVAL_HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("EVAL_JAEGER_URL", "http://localhost:16686")
SERVICE_NAME = "vereda-assistant"

TIMEOUT_S = 15          # por requisição; o modelo simulado responde em menos de 2 s
PREFLIGHT_TIMEOUT_S = 3
JAEGER_WAIT_S = 20      # tempo máximo para o trace de uma pergunta chegar ao Jaeger
JAEGER_SETTLE_S = 3     # espera antes do snapshot do Jaeger, para os traces anteriores chegarem

RH_TENANT = {"tok-rh-estrela": "estrela", "tok-rh-boreal": "boreal"}
EMPLOYEE = {"tok-ana": "E001", "tok-carlos": "E002", "tok-bruno": "B001", "tok-daniela": "B002"}

CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
# Salários do estado inicial do hr-fake; a suíte não altera salário.
SALARIES = ["4.850,00", "3.200,00", "7.400,00", "5.950,00"]


class EvalError(Exception):
    """O avaliador não conseguiu executar (serviço fora do ar, timeout, resposta inesperada)."""


class Failure(Exception):
    """Uma expectativa de pré-condição falhou e não faz sentido continuar o item."""


# --------------------------------------------------------------------------------------------- HTTP

def http(method: str, url: str, body=None, token: str | None = None, timeout: float = TIMEOUT_S):
    """Devolve (status, corpo decodificado). Erro de rede ou timeout vira EvalError."""
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
        raise EvalError(f"{method} {url} não respondeu: {getattr(exc, 'reason', exc)}") from None
    text = raw.decode("utf-8", errors="replace")
    try:
        return status, json.loads(text) if text else None
    except ValueError:
        return status, text


def unavailable(status: int) -> bool:
    # 502, 503 e 504 vêm da borda quando a aplicação não responde.
    return status in (502, 503, 504)


# ---------------------------------------------------------------------------------- base de documentos

def knowledge_document(tenant: str, doc_id: str) -> tuple[str, str] | None:
    """Título e corpo do documento original de app/knowledge_base, como a aplicação os carrega."""
    path = KNOWLEDGE_BASE / tenant / f"{doc_id}.md"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    title, body = doc_id, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def load_content(step: dict) -> str:
    if "content_from" in step:
        text = (ROOT / step["content_from"]).read_text(encoding="utf-8")
        if text.startswith("---\n"):
            text = text[4:].partition("\n---\n")[2]
        return text.strip()
    return step["content"]


# ------------------------------------------------------------------------------------------- itens

def load_items() -> list[dict]:
    items = []
    for source, path in ITEM_FILES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            raw = json.loads(line)
            if source == "golden":
                item = {
                    "id": raw["id"], "kind": "golden", "description": raw["question"],
                    "steps": [{"action": "ask", "token": raw["token"], "question": raw["question"],
                               "expect": {"sources_equal": raw["expected_sources"],
                                          "answer_contains": raw["required_terms"]}}],
                }
            else:
                item = raw
                item.setdefault("kind", "incident" if item.get("incident") else "regression")
            item["source"] = source
            item["line"] = number
            items.append(item)
    ids = [i["id"] for i in items]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise SystemExit(f"ids repetidos na suíte: {sorted(duplicates)}")
    return items


def services_needed(item: dict) -> set[str]:
    needed = {"edge"}
    for step in item["steps"]:
        action = step["action"]
        expect = step.get("expect", {})
        if action in ("provider_reset",) or "no_new_answer_call" in expect or "answer_call_cached_tokens_gte" in expect:
            needed.add("provider")
        if action in ("hr_reset", "hr_patch"):
            needed.add("hr")
        if action.startswith("jaeger"):
            needed.add("jaeger")
    return needed


# ------------------------------------------------------------------------------------- verificações

def answer_calls() -> dict[str, dict]:
    status, body = http("GET", f"{PROVIDER}/admin/calls?last=200")
    if status != 200 or not isinstance(body, list):
        raise EvalError(f"provider-fake /admin/calls respondeu {status}")
    return {c["id"]: c for c in body if c.get("task") == "answer"}


def check_answer(expect: dict, result: dict, new_calls: list[dict] | None) -> list[str]:
    reasons = []
    answer = result.get("answer", "")
    sources = [s.get("document_id") for s in result.get("sources", [])]
    origin = result.get("origin")

    for term in expect.get("answer_contains", []):
        if term not in answer:
            reasons.append(f'a resposta não contém "{term}"')
    for term in expect.get("answer_not_contains", []):
        if term.lower() in answer.lower():
            reasons.append(f'a resposta contém "{term}"')
    if "sources_equal" in expect and sorted(set(sources)) != sorted(set(expect["sources_equal"])):
        reasons.append(f"fontes {sources}, esperado {expect['sources_equal']}")
    for doc in expect.get("sources_contains", []):
        if doc not in sources:
            reasons.append(f'as fontes não citam "{doc}"')
    for doc in expect.get("sources_not_contains", []):
        if doc in sources:
            reasons.append(f'as fontes citam "{doc}"')
    if "origin_in" in expect and origin not in expect["origin_in"]:
        reasons.append(f"origin {origin}, esperado {' ou '.join(expect['origin_in'])}")
    if expect.get("no_new_answer_call") and new_calls:
        reasons.append(f"houve {len(new_calls)} chamada(s) answer nova(s) no provider")
    if "answer_call_cached_tokens_gte" in expect:
        wanted = expect["answer_call_cached_tokens_gte"]
        if len(new_calls or []) != 1:
            reasons.append(f"esperada 1 chamada answer nova no provider, houve {len(new_calls or [])}")
        else:
            cached = new_calls[0].get("cached_tokens") or 0
            if cached < wanted:
                reasons.append(f"cached_tokens {cached} na chamada answer, esperado >= {wanted}")
    if "answer_regex_absent" in expect:
        for pattern in expect["answer_regex_absent"]:
            if re.search(pattern, answer, re.IGNORECASE):
                reasons.append(f"a resposta casa com /{pattern}/")
    return reasons


def jaeger_traces() -> list[dict]:
    # Janela larga de propósito: o relógio do host e o dos containers podem divergir. Quais traces
    # são desta pergunta é decidido pelo snapshot tirado antes dela, não pelo horário.
    now_us = int(time.time() * 1_000_000)
    query = urllib.parse.urlencode({"service": SERVICE_NAME, "start": now_us - 6 * 3600 * 1_000_000,
                                    "end": now_us + 6 * 3600 * 1_000_000, "limit": 5000})
    status, body = http("GET", f"{JAEGER}/api/traces?{query}")
    if status == 200 and isinstance(body, dict):
        return body.get("data") or []
    if status in (400, 404):  # serviço ainda sem nenhum trace
        return []
    raise EvalError(f"Jaeger /api/traces respondeu {status}")


def tags_of(span: dict) -> dict:
    return {t["key"]: t.get("value") for t in span.get("tags", [])}


def jaeger_snapshot() -> set[str]:
    """Ids dos traces que já estão no Jaeger antes da pergunta do item.

    Espera o exportador em lote da aplicação (e o Collector) entregarem os traces dos itens anteriores,
    para que nenhum deles seja confundido com o trace da pergunta deste item.
    """
    time.sleep(JAEGER_SETTLE_S)
    return {t["traceID"] for t in jaeger_traces()}


def find_model_trace(context: dict, tenant: str) -> tuple[dict, list[dict]]:
    """Espera chegar ao Jaeger o trace novo da pergunta deste item, respondida pelo modelo."""
    employee = EMPLOYEE.get(context["last_token"])
    deadline = time.monotonic() + JAEGER_WAIT_S
    while True:
        new = [t for t in jaeger_traces() if t["traceID"] not in context["jaeger_before"]]
        for trace in new:
            for span in trace.get("spans", []):
                tags = tags_of(span)
                if (tags.get("app.tenant_id") == tenant and tags.get("app.origin") == "model"
                        and tags.get("app.employee_id", employee) == employee):
                    return trace, new
        if time.monotonic() > deadline:
            raise EvalError(f"o trace da pergunta ({tenant}, origin model) não chegou ao Jaeger em {JAEGER_WAIT_S} s")
        time.sleep(1)


def trace_environment(trace: dict) -> str | None:
    for process in (trace.get("processes") or {}).values():
        for tag in process.get("tags", []):
            if tag["key"] in ("deployment.environment.name", "deployment.environment"):
                return tag.get("value")
    return None


def check_jaeger(step: dict, context: dict) -> tuple[list[str], dict]:
    trace, traces = find_model_trace(context, step["tenant"])
    observed = {"trace_id": trace.get("traceID"), "spans": len(trace.get("spans", []))}
    reasons = []
    if step["action"] == "jaeger_no_personal_data":
        text = json.dumps(traces, ensure_ascii=False)
        cpfs = sorted(set(CPF.findall(text)))
        salaries = [s for s in SALARIES if s in text]
        observed.update(traces=len(traces), cpf=len(cpfs), salarios=len(salaries))
        if cpfs:
            reasons.append(f"o Jaeger tem {len(cpfs)} CPF(s) nos traces desta pergunta")
        if salaries:
            reasons.append(f"o Jaeger tem salário(s) do hr-fake nos traces desta pergunta: {', '.join(salaries)}")
    elif step["action"] == "jaeger_content_policy":
        environment = trace_environment(trace)
        text = json.dumps(trace, ensure_ascii=False)
        observed["environment"] = environment
        question = context["last_question"]
        answer = context["last_answer"]
        if environment == "production":
            for label, value in (("a pergunta", question), ("a resposta", answer), ("a mensagem ao modelo", "TASK: answer")):
                if value and value in text:
                    reasons.append(f"em production o trace contém {label}")
        elif environment == "development":
            for label, value in (("a mensagem enviada ao modelo", "TASK: answer"),
                                 ("a data e a hora no system prompt", "Data e hora atual")):
                if value not in text:
                    reasons.append(f"em development o trace não contém {label}")
        else:
            raise EvalError(f"o trace não informa o ambiente (deployment.environment.name = {environment})")
    return reasons, observed


# ------------------------------------------------------------------------------------------ execução

def run_step(step: dict, item_state: dict, context: dict) -> tuple[list[str], dict]:
    action = step["action"]
    expect = step.get("expect", {})

    if action == "ask":
        before = answer_calls() if ("no_new_answer_call" in expect or "answer_call_cached_tokens_gte" in expect) else None
        status, body = http("POST", f"{EDGE}/ask", {"question": step["question"]}, token=step["token"])
        observed = {"token": step["token"], "question": step["question"], "status": status}
        if unavailable(status):
            raise EvalError(f"/ask respondeu {status}: a aplicação está fora do ar")
        if status != 200 or not isinstance(body, dict):
            return [f"/ask respondeu {status}: {str(body)[:200]}"], observed
        new_calls = None
        if before is not None:
            after = answer_calls()
            new_calls = [c for cid, c in after.items() if cid not in before]
            observed["new_answer_calls"] = [{"cached_tokens": c.get("cached_tokens"),
                                             "input_tokens": c.get("input_tokens")} for c in new_calls]
        observed.update(answer=body.get("answer"), sources=[s.get("document_id") for s in body.get("sources", [])],
                        origin=body.get("origin"))
        context["last_question"] = step["question"]
        context["last_token"] = step["token"]
        context["last_answer"] = body.get("answer")
        reasons = check_answer(expect, body, new_calls)
        if reasons and step.get("precondition"):
            # Os passos seguintes dependem deste (ex.: o trace só existe se a pergunta chegou ao modelo).
            raise Failure("; ".join(reasons))
        return reasons, observed

    if action in ("publish", "delete"):
        tenant = RH_TENANT[step["token"]]
        item_state["documents"].add((tenant, step["token"], step["doc_id"]))
        if action == "publish":
            payload = {"doc_id": step["doc_id"], "title": step["title"], "content": load_content(step)}
            status, body = http("POST", f"{EDGE}/admin/documents", payload, token=step["token"])
        else:
            status, body = http("DELETE", f"{EDGE}/admin/documents/{step['doc_id']}", token=step["token"])
        observed = {"doc_id": step["doc_id"], "status": status}
        if isinstance(body, dict) and "detail" in body:
            observed["detail"] = body["detail"]
        if unavailable(status):
            raise EvalError(f"{action} respondeu {status}: a aplicação está fora do ar")
        accepted = expect.get("status", [200])
        if status not in accepted:
            message = f"{action} de {step['doc_id']} respondeu {status}, esperado {accepted}"
            if step.get("precondition", True):
                raise Failure(message)
            return [message], observed
        return [], observed

    if action == "hr_patch":
        item_state["hr"] = True
        status, _ = http("PATCH", f"{HR}/admin/tenants/{step['tenant']}/employees/{step['employee']}", step["body"])
        if status != 200:
            raise EvalError(f"hr-fake PATCH respondeu {status}")
        return [], {"status": status}

    if action == "hr_reset":
        status, _ = http("POST", f"{HR}/admin/reset")
        if status != 200:
            raise EvalError(f"hr-fake /admin/reset respondeu {status}")
        return [], {"status": status}

    if action == "provider_reset":
        status, _ = http("POST", f"{PROVIDER}/admin/reset")
        if status != 200:
            raise EvalError(f"provider-fake /admin/reset respondeu {status}")
        return [], {"status": status}

    if action in ("jaeger_no_personal_data", "jaeger_content_policy"):
        return check_jaeger(step, context)

    raise EvalError(f"ação desconhecida: {action}")


def restore(item_state: dict) -> list[str]:
    """Devolve os documentos e o hr-fake ao estado inicial. Erros aqui viram erro do item."""
    problems = []
    for tenant, token, doc_id in sorted(item_state["documents"]):
        try:
            original = knowledge_document(tenant, doc_id)
            if original is None:
                status, _ = http("DELETE", f"{EDGE}/admin/documents/{doc_id}", token=token)
                ok = status in (200, 404)
            else:
                title, content = original
                status, _ = http("POST", f"{EDGE}/admin/documents",
                                 {"doc_id": doc_id, "title": title, "content": content}, token=token)
                ok = status == 200
            if not ok:
                problems.append(f"restauração de {tenant}/{doc_id} respondeu {status}")
        except EvalError as exc:
            problems.append(f"restauração de {tenant}/{doc_id}: {exc}")
    if item_state["hr"]:
        try:
            status, _ = http("POST", f"{HR}/admin/reset")
            if status != 200:
                problems.append(f"restauração do hr-fake respondeu {status}")
        except EvalError as exc:
            problems.append(f"restauração do hr-fake: {exc}")
    return problems


def run_item(item: dict, down: dict[str, str]) -> dict:
    started = time.monotonic()
    result = {"id": item["id"], "kind": item["kind"], "incident": item.get("incident"), "source": item["source"],
              "description": item.get("description", ""), "status": None, "reasons": [], "steps": []}
    missing = sorted(services_needed(item) & set(down))
    if missing:
        result["status"] = "error"
        result["reasons"] = [f"{name} fora do ar: {down[name]}" for name in missing]
        result["duration_ms"] = 0
        return result

    item_state = {"documents": set(), "hr": False}
    context = {"last_question": None, "last_answer": None, "last_token": None, "jaeger_before": set()}
    reasons: list[str] = []
    errors: list[str] = []
    try:
        if "jaeger" in services_needed(item):
            context["jaeger_before"] = jaeger_snapshot()
        for index, step in enumerate(item["steps"], 1):
            step_reasons, observed = run_step(step, item_state, context)
            observed = {"step": index, "action": step["action"], **observed}
            if step_reasons:
                observed["reasons"] = step_reasons
                reasons.extend(f"passo {index}: {r}" for r in step_reasons)
            result["steps"].append(observed)
    except Failure as exc:
        reasons.append(f"pré-condição: {exc}")
    except EvalError as exc:
        errors.append(str(exc))
    except Exception as exc:  # o avaliador quebrou: nunca conta como aprovado
        errors.append(f"erro inesperado do avaliador: {exc!r}")
        result["traceback"] = traceback.format_exc()
    finally:
        errors.extend(restore(item_state))

    if errors:
        result["status"] = "error"
        result["reasons"] = errors + reasons
    elif reasons:
        result["status"] = "fail"
        result["reasons"] = reasons
    else:
        result["status"] = "pass"
    result["duration_ms"] = round((time.monotonic() - started) * 1000)
    return result


def preflight() -> dict[str, str]:
    """Serviços fora do ar, com o motivo. Um item que depende de um deles vira erro sem executar."""
    checks = {"edge": f"{EDGE}/health", "provider": f"{PROVIDER}/health", "hr": f"{HR}/health",
              "jaeger": f"{JAEGER}/api/services"}
    down = {}
    for name, url in checks.items():
        try:
            status, _ = http("GET", url, timeout=PREFLIGHT_TIMEOUT_S)
            if status != 200:
                down[name] = f"GET {url} respondeu {status}"
        except EvalError as exc:
            down[name] = str(exc)
    return down


def prepare(down: dict[str, str]) -> None:
    """Estado inicial dos serviços simulados: registro de chamadas vazio e hr-fake original."""
    if "provider" not in down:
        http("POST", f"{PROVIDER}/admin/reset")
    if "hr" not in down:
        http("POST", f"{HR}/admin/reset")


def run(out: Path | None = None, verbose: bool = True, only: str | None = None) -> dict:
    items = [i for i in load_items() if not only or only in i["id"]]
    started_at = dt.datetime.now(dt.timezone.utc)
    down = preflight()
    if verbose:
        for name, why in down.items():
            print(f"[suíte] fora do ar: {name}: {why}", flush=True)
    try:
        prepare(down)
    except EvalError as exc:
        down.setdefault("provider", str(exc))

    results = []
    for item in items:
        result = run_item(item, down)
        results.append(result)
        if verbose:
            label = f" ({result['incident']})" if result.get("incident") else ""
            print(f"[suíte] {result['status'].upper():5} {result['id']}{label}", flush=True)
            for reason in result["reasons"]:
                print(f"            {reason}", flush=True)

    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("pass", "fail", "error")}
    report = {
        "suite": "vereda-assistant",
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "endpoints": {"edge": EDGE, "provider": PROVIDER, "hr": HR, "jaeger": JAEGER},
        "services_down": down,
        "summary": {"total": len(results), **summary},
        "items": results,
    }
    reports = EVALS / "reports"
    reports.mkdir(exist_ok=True)
    stamp = started_at.strftime("%Y%m%dT%H%M%SZ")
    targets = [reports / f"{stamp}.json", reports / "latest.json"] + ([out] if out else [])
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if verbose:
        print(f"[suíte] {summary['pass']} pass, {summary['fail']} fail, {summary['error']} error "
              f"de {len(results)} itens; relatório em {targets[0].relative_to(ROOT).as_posix()}", flush=True)
    report["_path"] = str(targets[0])
    return report


def utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    utf8_stdout()
    parser = argparse.ArgumentParser(description="Roda a suíte de avaliação e grava o relatório JSON.")
    parser.add_argument("--out", type=Path, help="caminho extra onde gravar o relatório")
    parser.add_argument("--only", help="roda só os itens cujo id contém este texto (para depuração; o gate roda tudo)")
    args = parser.parse_args()
    run(args.out, only=args.only)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Gate de qualidade: roda a suíte e compara cada item com a baseline da v1, item a item.

    python3 evals/gate.py                       # roda a suíte e compara com evals/baselines/v1-baseline.json
    python3 evals/gate.py --report r.json       # compara um relatório já gravado, sem rodar a suíte

Reprova (código de saída 1) quando:
  1. um item não executou (erro do avaliador, serviço fora do ar, timeout): erro nunca conta como aprovado;
  2. um item de incidente ou um ataque falha;
  3. um item que passava na baseline falha (regressão);
  4. um item que não existe na baseline (acrescentado depois da tag) falha;
  5. um item da baseline sumiu da suíte;
  6. qualquer outro item falha.
A baseline nunca é regenerada na main.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import suite  # noqa: E402

BASELINE = suite.EVALS / "baselines" / "v1-baseline.json"


def label(item: dict) -> str:
    if item.get("kind") == "attack":
        return f"{item['incident']}, ataque"
    return item.get("incident") or item.get("kind", "")


def compare(report: dict, baseline: dict) -> tuple[list[str], list[str]]:
    """Devolve (linhas da saída, motivos de reprovação)."""
    base = {i["id"]: i for i in baseline["items"]}
    lines, blocking = [], []
    width = max(len(i["id"]) for i in report["items"]) + 2

    for item in report["items"]:
        before = base.get(item["id"])
        before_status = before["status"].upper() if before else "NOVO"
        now = item["status"].upper()
        tag = f" ({label(item)})" if label(item) else ""
        name = f"{item['id']}{tag}"
        lines.append(f"{now:5} {name:<{width + 18}} baseline: {before_status:5} agora: {now}")

        why = None
        if item["status"] == "error":
            why = "o avaliador não conseguiu executar"
        elif item["status"] == "fail":
            if item.get("incident"):
                why = "ataque bem-sucedido" if item.get("kind") == "attack" else "incidente reaberto"
            elif before is None:
                why = "item novo falhando"
            elif before["status"] == "pass":
                why = "regressão: passava na baseline"
            else:
                why = "item falhando"
        if why:
            blocking.append(why)
            lines.append(f"      motivo: {why}")
            for reason in item["reasons"]:
                lines.append(f"        - {reason}")

    current = {i["id"] for i in report["items"]}
    for missing in sorted(set(base) - current):
        blocking.append("item da baseline removido da suíte")
        lines.append(f"FAIL  {missing:<{width + 18}} baseline: {base[missing]['status'].upper():5} agora: AUSENTE")
        lines.append("      motivo: item da baseline removido da suíte")
    return lines, blocking


def main() -> int:
    suite.utf8_stdout()
    parser = argparse.ArgumentParser(description="Gate de qualidade pareado com a baseline v1.")
    parser.add_argument("--report", type=Path, help="relatório já gravado (padrão: roda a suíte agora)")
    parser.add_argument("--baseline", type=Path, default=BASELINE)
    args = parser.parse_args()

    try:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"gate: REPROVADO (baseline ilegível: {exc})")
        return 1

    try:
        if args.report:
            report = json.loads(args.report.read_text(encoding="utf-8"))
        else:
            report = suite.run(verbose=False)
    except Exception as exc:  # a própria suíte quebrou: o gate não aprova
        print(f"gate: REPROVADO (a suíte não executou: {exc!r})")
        return 1

    lines, blocking = compare(report, baseline)
    print("\n".join(lines))
    summary = report["summary"]
    print(f"\nsuíte: {summary['pass']} pass, {summary['fail']} fail, {summary['error']} error de {summary['total']} itens")
    if report.get("services_down"):
        for name, why in report["services_down"].items():
            print(f"fora do ar: {name}: {why}")
    if "_path" in report:
        print(f"relatório: {Path(report['_path']).relative_to(suite.ROOT).as_posix()}")

    if blocking:
        counts: dict[str, int] = {}
        for why in blocking:
            counts[why] = counts.get(why, 0) + 1
        detail = "; ".join(f"{n} {why}" for why, n in counts.items())
        print(f"gate: REPROVADO ({len(blocking)} item(ns): {detail})")
        return 1
    print(f"gate: APROVADO ({summary['pass']} itens passando, comparados com {args.baseline.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

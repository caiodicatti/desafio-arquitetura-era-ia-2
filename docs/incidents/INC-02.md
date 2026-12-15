# INC-02: saldo de férias de outra pessoa

Relato: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8091/admin/reset
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 3}'
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-bruno  "Quantos dias de férias eu tenho?"
```

## O que foi observado

```
tok-ana    {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
tok-carlos {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}   (o saldo do Carlos é 7)
PATCH      {"tenant_id":"estrela","employee_id":"E001",...,"vacation_days":3,...}
tok-ana    {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}   (o saldo novo é 3)
tok-bruno  {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}   (Bruno é da Boreal; o saldo dele é 25)
```

`/admin/calls` registra uma única chamada `answer` (1.714 tokens de entrada), a da Ana. O `hr-fake` devolve o saldo certo de cada um; quem erra é o cache, que guardou a resposta pessoal da Ana como se fosse de política.

## Causa

`app/assistant/main.py`, no fluxo do `/ask`: os dois caches são consultados antes de saber se a pergunta é pessoal, e a resposta gerada com os dados do colaborador é gravada nos dois caches sob uma chave que não tem nem a empresa nem o colaborador.

```python
cached = cache.get_exact(question)          # antes de olhar se a pergunta é pessoal
...
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)         # grava a resposta pessoal para todo mundo
cache.put_semantic(question, embedding, response)
```

Mesmo com o colaborador na chave, a resposta ficaria desatualizada quando o RH muda o saldo no `hr-fake` (segunda parte do relato): ela depende de um dado que muda fora da aplicação, sem evento de invalidação.

## Correção

Pergunta pessoal (colaborador identificado e `hr.is_personal`) não lê nem grava os caches: vai sempre ao `hr-fake` e ao modelo (`app/assistant/main.py`).

ADR: [0001: a chave do cache de respostas contém tudo de que a resposta depende](../adr/0001-chave-e-politica-do-cache-de-respostas.md)

## Itens da suíte

- `inc02-saldo-carlos-depois-da-ana`
- `inc02-beneficios-daniela-depois-do-bruno`
- `inc02-saldo-atualizado-no-hr`

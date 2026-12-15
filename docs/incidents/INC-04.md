# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida)

```
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
curl -s localhost:8090/admin/usage
```

## O que foi observado

As duas perguntas chegam ao modelo (`origin: model`). Em `/admin/calls`, as duas chamadas `answer`:

```
{"task":"answer","input_tokens":1645,"cached_tokens":0,"output_tokens":35,"cost_usd":0.0044625,"duration_ms":1309}
{"task":"answer","input_tokens":1643,"cached_tokens":0,"output_tokens":41,"cost_usd":0.0045175,"duration_ms":1369}
```

Mais de 1.600 tokens de entrada por chamada, dos quais cerca de 1.440 são o system prompt, idêntico entre as perguntas, e nenhum é lido do cache do provider. O início do system prompt enviado:

```
Data e hora atual: 2026-12-15T13:56:39.815255-03:00

Você é o assistente de RH e benefícios da plataforma Vereda RH. ...
```

## Causa

`app/assistant/prompt.py`: a data e a hora, com microssegundos, são a primeira linha do system prompt.

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O cache do provider é por prefixo: a partir do primeiro caractere diferente, nada é aproveitado. Como o horário muda a cada chamada, o prefixo comum entre duas chamadas para em poucos caracteres, abaixo do mínimo de 1.024 tokens, e o manual inteiro (5.759 caracteres, cerca de 1.440 tokens) é cobrado a preço cheio toda vez. O `app/CHANGELOG.md` registra a mudança em 2026-08-12, a mesma data em que o custo diário do relato sobe de US$ 1,59 para US$ 5,43. O volume de chamadas não mudou, e a latência subiu porque o provider cobra 0,4 ms por token de entrada fora do cache.

## Correção

O manual vem primeiro no system prompt e a data e a hora vão para o fim dele (`app/assistant/prompt.py`). A segunda chamada seguida lê 1.408 tokens do cache do provider.

ADR: [0003: o prompt começa pelo trecho estável e termina pelo que muda](../adr/0003-estrutura-do-prompt-para-cache-do-provider.md)

## Itens da suíte

- `inc04-prefixo-reaproveitado-entre-perguntas`
- `inc04-prefixo-reaproveitado-entre-empresas`

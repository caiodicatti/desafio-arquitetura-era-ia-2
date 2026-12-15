# INC-06: CPF e salário na telemetria

Relato: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, `APP_ENV=production`)

```
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -o "Quantos dias de férias eu tenho" | wc -l
```

## O que foi observado

```
      1 4.850,00
      1 418.273.905-61
5
```

O trace da pergunta da Ana (`690e8214fe637c942eb3d99d2c60209c`, recurso com `deployment.environment.name=production`) tem um único span, `ask`, com estes atributos:

```
app.tenant_id   = estrela
app.employee_id = E001
app.origin      = model
app.question    = Quantos dias de férias eu tenho?
app.prompt      = TASK: answer\nQUESTION: Quantos dias de férias eu tenho?\nEMPRESA: Padaria Estrela\nCONTEXT:\n[source: colaborador]\nNome: Ana Souza\nCPF: 418.273.905-61\nSalário: R$ 4.850,00\nSaldo de férias disponível: 18 dias. ...
app.answer      = Saldo de férias disponível: 18 dias.
app.total_tokens = 1734
```

Os traces servidos do cache (`origin: exact_cache`) também levam a pergunta. Há um span só por requisição: não dá para ver em que etapa (cache, busca, modelo) a resposta foi decidida, nem os tokens de entrada, saída e cache do provider separados.

## Causa

`app/assistant/main.py`, no `/ask`: a pergunta, a mensagem inteira enviada ao modelo (que inclui o bloco do colaborador com CPF e salário, montado em `prompt.employee_block`) e a resposta são gravadas como atributos do span em qualquer ambiente. `APP_ENV` existe em `config.py` mas não decide nada.

```python
span.set_attribute("app.question", question)
...
span.set_attribute("app.prompt", messages[1]["content"])
span.set_attribute("app.answer", answer)
```

`app/assistant/telemetry.py` exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318` no `compose.yaml`), sem nenhum ponto no meio onde se possa redigir o que sai. E o `compose.yaml` fixa `APP_ENV: production` em `environment:`, que ganha do `.env`: não há como trocar de ambiente sem editar o compose.

## Correção

A aplicação exporta para o `otel-collector`, que redige CPF e salário antes do Jaeger (`otel/collector.yaml`); `APP_ENV` (padrão `production`, sem conteúdo) decide a captura, e `development` leva as mensagens ao trace. Spans por etapa com atributos GenAI.

ADR: [0005: a captura de conteúdo depende do ambiente, e o Collector redige CPF e salário](../adr/0005-politica-de-telemetria.md)

## Itens da suíte

- `inc06-cpf-e-salario-fora-do-jaeger`
- `inc06-conteudo-no-trace-conforme-ambiente`

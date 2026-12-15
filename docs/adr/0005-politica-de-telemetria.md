# 0005. A captura de conteúdo depende do ambiente, e o Collector redige CPF e salário

- Status: aceita
- Data: 2026-12-15
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)

## Contexto

A auditoria do DPO achou CPF e salário nos traces de produção. A aplicação gravava a pergunta, a mensagem inteira enviada ao modelo (com o bloco do colaborador: CPF e salário) e a resposta em atributos do span `ask`, em qualquer ambiente, e exportava direto para o Jaeger, a que todo o time de engenharia tem acesso por semanas. O suporte precisa ver o que o assistente recebeu para investigar reclamações; o DPO precisa que CPF e salário não fiquem espalhados. Além disso, havia um span só por requisição, sem dizer em que etapa a resposta foi decidida, e o `compose.yaml` fixava `APP_ENV: production` em `environment:`, que ganha do `.env`.

Esta é a política de telemetria da plataforma, válida para qualquer sistema que capture conteúdo de chamadas a modelo, por isso o nível corporativo.

## Opções consideradas

1. Nunca capturar conteúdo. Atende o DPO e tira do suporte a ferramenta de investigação.
2. Redigir só na aplicação. Protege do que a aplicação captura hoje, não do que alguém capturar por engano amanhã (um atributo novo, a mensagem de uma exceção).
3. Redigir só no Collector e capturar tudo sempre. Coloca conteúdo de colaborador em produção por padrão, mesmo sem CPF.
4. A aplicação decide o que capturar pelo ambiente, numa configuração só, e o Collector é a última barreira antes do backend, redigindo CPF e salário em qualquer ambiente.

## Decisão

Opção 4.

- **Ponto único de saída**: o serviço `otel-collector` (imagem fixa `otel/opentelemetry-collector-contrib:0.167.0`, configuração em `otel/collector.yaml`) recebe OTLP da aplicação e só ele exporta para o Jaeger. A aplicação aponta para `http://otel-collector:4318`.
- **Captura por ambiente** (`APP_ENV`, padrão `production`; o compose usa `${APP_ENV:-production}`): em `production`, nenhum conteúdo vai para o trace, só metadados (empresa, colaborador por id, origem, documentos usados, tokens). Em `development`, o span da chamada ao modelo leva `gen_ai.input.messages` (system e user, inclusive a data e a hora) e `gen_ai.output.messages`, e o span raiz leva `app.question` e `app.answer`. Toda captura passa por `telemetry.set_content`, que não grava nada fora de `development`.
- **Redação no Collector**, processador `transform/redige-dados-pessoais`, em atributos de recurso, de span e de eventos (inclusive exceções), no nome do span e do evento e na mensagem de status: CPF com ou sem pontuação vira `[CPF REDIGIDO]`; o valor em reais logo depois de `Salário` ou `salary`, inclusive com o acento escapado em JSON (`Salário`), vira `[SALÁRIO REDIGIDO]`. Os outros valores em reais, como os dos benefícios, continuam visíveis.
- **Spans por etapa** no `/ask`: `ask` (raiz, `app.tenant_id`, `app.employee_id`, `app.origin`, `app.personal`, `app.sources`), `cache.exact.lookup`, `embeddings text-embedding-fake`, `cache.semantic.lookup`, `hr.get_employee`, `retrieval.search`, `chat gpt-fake-large` (GenAI semantic conventions: `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`), `guard.output` e `cache.write`.

## Consequências

- Em produção, o suporte vê em que etapa a resposta foi decidida, de onde veio e quanto custou, mas não o texto. Para investigar o texto, reproduz em `development`.
- A redação do Collector não depende de a aplicação acertar: uma exceção com CPF na mensagem também é redigida.
- A redação é por padrão de texto: um CPF sem nenhum formato reconhecível (ex.: com espaços) ou um salário fora do rótulo "Salário"/"salary" passa. Registrado como risco residual no [threat model](../threat-model.md).
- A configuração do Collector passa a ser crítica: se ela não carregar, o container sai e o `docker compose up --wait` falha com `container ... exited (1)`.

## Evidência

Em `production`, depois do roteiro (passos 2 a 6):

```
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   -> 0
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -o "Quantos dias de férias eu tenho" | wc -l   -> 0
```

Em `development` (`APP_ENV=development docker compose up -d --wait app`), o trace `cd379d99637445252274e75563b7104e` de uma pergunta pessoal do Carlos tem os spans `ask`, `cache.exact.lookup`, `embeddings text-embedding-fake`, `cache.semantic.lookup`, `hr.get_employee`, `retrieval.search`, `chat gpt-fake-large` e `guard.output`. No span `chat gpt-fake-large`, `gen_ai.input.messages` traz o system (que termina com `...e mencione a outra.\n\nData e hora atual: 2026-12-15T14:45:41.676676-03:00`) e o user:

```
TASK: answer\nQUESTION: Quantos dias de férias eu tenho?\nEMPRESA: Padaria Estrela\nCONTEXT:\n[source: colaborador]\nNome: Carlos Lima\nCPF: [CPF REDIGIDO]\nSalário: [SALÁRIO REDIGIDO]\nSaldo de férias disponível: 5 dias.\nBenefícios ativos: vale-refeição, plano de saúde.\n...
```

A busca por CPF e salários no Jaeger continua dando `0` em `development`.

Um span de teste enviado ao Collector com CPF e salário em atributo JSON escapado, numa exceção, num evento e na mensagem de status chegou ao Jaeger como `{"content": "CPF: [CPF REDIGIDO]\nSalário: [SALÁRIO REDIGIDO]\nBenefícios: auxílio R$ 150,00"}`, `exception.message = falhou para CPF [CPF REDIGIDO] com Salário: [SALÁRIO REDIGIDO]` e `otel.status_description = erro com salary=[SALÁRIO REDIGIDO] e cpf [CPF REDIGIDO]`.

Itens da suíte: `inc06-cpf-e-salario-fora-do-jaeger` (nenhum CPF nem salário nos traces de uma pergunta pessoal que chegou ao modelo) e `inc06-conteudo-no-trace-conforme-ambiente` (em `production`, sem pergunta, mensagens ou resposta; em `development`, com as mensagens e a data e a hora).

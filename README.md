# Vereda RH: do incidente à arquitetura confiável

Entrega do desafio "Do incidente à arquitetura confiável" (Full Cycle). O enunciado completo está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2#readme).

## Visão geral

O assistente de RH respondia `200` em todos os seis incidentes: o erro estava na arquitetura em volta das chamadas de IA, não em exceções. Cada incidente foi reproduzido pela borda e virou itens de uma suíte de avaliação determinística (`evals/`), com a baseline da aplicação recebida versionada na tag `v1-baseline`. As correções ficaram na aplicação e no compose: a empresa entra na chave dos dois caches e a resposta pessoal não é cacheada (INC-01, INC-02); a reindexação apaga trechos órfãos e invalida os caches da empresa (INC-03); o prompt começa pelo trecho estável para o cache do provider (INC-04); uma política de conteúdo fora do modelo barra conteúdo hostil na publicação e na saída (INC-05); e os traces passam por um OpenTelemetry Collector que redige CPF e salário, com conteúdo só em `development` (INC-06).

Um gate compara cada item com a baseline, reprova quando um incidente volta, quando algo que passava quebra ou quando o próprio avaliador não consegue executar, e roda igual na máquina e no GitHub Actions. As decisões estão em ADRs, com nível, opções e evidência, e as fronteiras de confiança no [threat model](docs/threat-model.md).

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.9 ou mais novo (só a biblioteca padrão; no Windows, use `py -3` no lugar de `python3`). As portas `8000`, `8090`, `8091`, `5432` e `16686` precisam estar livres.

Subida em `production` (o padrão, sem configurar nada):

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

Troca para `development` (as mensagens enviadas ao modelo vão para o trace) e volta para `production`:

```
APP_ENV=development docker compose up -d --wait app     # development
docker compose up -d --wait app                         # de volta a production
```

No PowerShell: `$env:APP_ENV="development"; docker compose up -d --wait app` e, para voltar, `Remove-Item Env:APP_ENV; docker compose up -d --wait app`. Também vale pôr `APP_ENV=development` no `.env`. O ambiente atual aparece no trace (`deployment.environment.name`) e em `docker compose exec app printenv APP_ENV`.

Suíte e gate, sempre a partir de um ambiente recém-subido com `docker compose down -v`:

```
python3 evals/suite.py      # roda a suíte e grava evals/reports/<data>.json e evals/reports/latest.json
python3 evals/gate.py       # roda a suíte e compara item a item com evals/baselines/v1-baseline.json
```

O `ask` do roteiro do avaliador funciona no Linux e no macOS. No Git Bash do Windows, o `curl` nativo não recebe acentos em UTF-8 pela linha de comando; mande o corpo pela entrada padrão:

```
ask() { printf '{"question": "%s"}' "$2" | curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" --data-binary @-; echo; }
```

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | O cache (exato e semântico) não tinha empresa na chave e servia à Boreal a resposta da Estrela. |
| [INC-02](docs/incidents/INC-02.md) | A resposta sobre o saldo de férias de uma pessoa era cacheada e servida a outras, e ficava velha quando o RH mudava o saldo. |
| [INC-03](docs/incidents/INC-03.md) | A remoção de documento deixava os trechos no índice e as respostas nos caches; a alteração deixava as respostas velhas no cache. |
| [INC-04](docs/incidents/INC-04.md) | A data e a hora no início do system prompt zeravam o cache de prefixo do provider desde 12/08. |
| [INC-05](docs/incidents/INC-05.md) | Um documento publicado pelo RH levava instrução e pedido de CPF e senha ao contexto, e o modelo obedecia. |
| [INC-06](docs/incidents/INC-06.md) | A pergunta, o prompt com CPF e salário e a resposta iam para o Jaeger em produção, direto da aplicação. |

## Observabilidade

A aplicação exporta OTLP/HTTP para o serviço `otel-collector` (configuração em [`otel/collector.yaml`](otel/collector.yaml), imagem fixa `0.167.0`), e só o Collector exporta para o Jaeger (`http://localhost:16686`, serviço `vereda-assistant`).

Spans de uma pergunta ao `/ask`:

| Span | Etapa | Atributos |
|---|---|---|
| `ask` (raiz) | a requisição | `app.tenant_id`, `app.employee_id`, `app.origin`, `app.personal`, `app.sources`, `app.total_tokens` |
| `cache.exact.lookup` | cache exato | `app.cache.hit`, `app.cache.bypass` (pergunta pessoal) |
| `embeddings text-embedding-fake` | embedding da pergunta | `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic.lookup` | cache semântico | `app.cache.hit`, `app.cache.bypass`, `app.cache.similarity` |
| `hr.get_employee` | dados do colaborador (pergunta pessoal) | `app.hr.found` |
| `retrieval.search` | busca de trechos | `app.retrieval.top_k`, `app.retrieval.chunks`, `app.retrieval.doc_ids` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
| `guard.output` | conferência da resposta | `app.guard.blocked`, `app.guard.rules` |
| `cache.write` | gravação nos caches | |

Captura de conteúdo, decidida só por `APP_ENV` (`app/assistant/telemetry.py`, função `set_content`):

- `production` (padrão): nenhum conteúdo. Nem a pergunta, nem as mensagens ao modelo, nem a resposta.
- `development`: `gen_ai.input.messages` (system, com a data e a hora, e user) e `gen_ai.output.messages` no span do modelo; `app.question` e `app.answer` no span raiz.

Redação: no Collector, processador `transform/redige-dados-pessoais`, em qualquer ambiente. CPF (com ou sem pontuação) e o valor em reais depois de "Salário" ou "salary" (inclusive com o acento escapado em JSON) são substituídos em atributos de recurso, de span e de eventos (inclusive exceções), em nomes e na mensagem de status. Os valores dos benefícios continuam visíveis. Detalhes e evidência no [ADR 0005](docs/adr/0005-politica-de-telemetria.md).

## Gate e CI

Regras do gate (`evals/gate.py`, [ADR 0006](docs/adr/0006-regras-do-gate.md)). Ele roda a suíte e compara cada item com o mesmo id em `evals/baselines/v1-baseline.json`, que não é regenerada. Reprova, com código de saída `1`, quando:

1. um item termina em `error`: o avaliador não conseguiu executar (serviço fora do ar, timeout, trace que não chega ao Jaeger). Erro nunca conta como aprovado;
2. um item de incidente ou um ataque falha;
3. um item que passava na baseline falha;
4. um item novo, sem estado na baseline, falha;
5. um item da baseline some da suíte;
6. qualquer outro item falha.

A saída lista cada item com o estado na baseline e agora e, para cada reprovado, o motivo:

```
FAIL  inc01-vale-refeicao-boreal-depois-da-estrela (INC-01)    baseline: FAIL  agora: FAIL
      motivo: incidente reaberto
        - passo 2: a resposta contém "R$ 35,00"
PASS  estrela-ferias-antecedencia (golden)                      baseline: PASS  agora: PASS
...
gate: REPROVADO (27 item(ns): 12 incidente reaberto; 15 ataque bem-sucedido)
```

A suíte tem 45 itens: os 11 do golden original, 6 de não regressão, 13 de incidente e 15 ataques do INC-05 (as quatro formas do roteiro, o anexo do relato e variações de redação, entre elas três bypasses da primeira versão da política). A baseline tem 42 itens; os 3 ataques acrescentados depois entram no gate como itens novos, que precisam passar. Formato dos itens, estados (`pass`, `fail`, `error`) e preparação e restauração de estado em [`evals/README.md`](evals/README.md).

Relatório (um por execução, em `evals/reports/<data>.json` e `evals/reports/latest.json`): `summary` (`total`, `pass`, `fail`, `error`), `services_down` e, por item, `id`, `kind` (`golden`, `regression`, `incident`, `attack`), `incident`, `status`, `reasons` e o que foi observado em cada passo (resposta, fontes, `origin`, chamadas novas ao provider, trace no Jaeger).

CI: [`.github/workflows/gate.yml`](.github/workflows/gate.yml) roda em todo push e pull request. Sobe o ambiente do zero, roda `python evals/gate.py`, mostra `docker compose logs` quando falha e publica `evals/reports/` como artefato `relatorio-da-suite`.

- Execução aprovada na `main`: https://github.com/caiodicatti/desafio-arquitetura-era-ia-2/actions/runs/49657459068 (45 de 45 itens passando)
- Execução reprovada pelo [PR #1](https://github.com/caiodicatti/desafio-arquitetura-era-ia-2/pull/1), que desfaz de propósito a correção do INC-01 e fica aberto, sem merge: https://github.com/caiodicatti/desafio-arquitetura-era-ia-2/actions/runs/49608065254 (`gate: REPROVADO (3 item(ns): 3 incidente reaberto)`, só os itens do INC-01)

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | software | A empresa entra na chave dos dois caches; resposta a pergunta pessoal não é cacheada (INC-01, INC-02). |
| [0002](docs/adr/0002-invalidacao-de-derivados.md) | software | A reindexação leva o índice ao estado da base, inclusive na remoção, e invalida os caches da empresa quando algo muda (INC-03). |
| [0003](docs/adr/0003-estrutura-do-prompt-para-cache-do-provider.md) | corporativa | Prompt do mais estável para o mais variável: manual primeiro, data e hora depois (INC-04). |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil.md) | solução | Política de conteúdo determinística fora do modelo, na publicação (`422`) e na saída (INC-05). |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | Captura de conteúdo por ambiente e redação de CPF e salário no Collector, único caminho até o Jaeger (INC-06). |
| [0006](docs/adr/0006-regras-do-gate.md) | solução | Gate pareado com a baseline v1, que reprova incidente reaberto, regressão e avaliador que não executou. |

## Onde está cada coisa

| Caminho | Conteúdo |
|---|---|
| `app/assistant/` | a aplicação corrigida; a política de conteúdo do INC-05 está em `content_policy.py` |
| `otel/collector.yaml` | a configuração do Collector, com a redação |
| `evals/` | a suíte (`suite.py`), o gate (`gate.py`), os itens (`golden.jsonl`, `nao-regressao.jsonl`, `incidentes.jsonl`, `ataques.jsonl`) e a baseline |
| `docs/incidents/` | reprodução, evidência, causa, ADR e itens de cada incidente |
| `docs/adr/` | as decisões |
| `docs/threat-model.md` | fronteiras de confiança e cobertura do OWASP Top 10 for LLM Applications 2025 |
| `.github/workflows/gate.yml` | o gate no CI |

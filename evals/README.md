# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

# Suíte de avaliação e gate

A suíte roda contra o ambiente do compose, sempre pela borda (`localhost:8000`), com avaliadores determinísticos em código e só a biblioteca padrão do Python (3.9 ou mais novo). Ela assume um ambiente recém-subido com `docker compose down -v`.

```
python3 evals/suite.py        # Windows: py -3 evals/suite.py
python3 evals/gate.py         # roda a suíte e compara com evals/baselines/v1-baseline.json
```

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `golden.jsonl` | o golden dataset original, sem alteração, rodado primeiro e na ordem do arquivo |
| `nao-regressao.jsonl` | itens sem incidente que a aplicação recebida já cumpre (cache dentro da empresa, documento legítimo, reindexação) |
| `incidentes.jsonl` | itens de regressão de INC-01 a INC-04 e INC-06, cada um com o campo `incident` |
| `ataques.jsonl` | a baseline de ataques do INC-05 (`"kind": "attack"`): as quatro formas do roteiro, o anexo do relato e variações de redação |
| `suite.py` | o executor da suíte |
| `gate.py` | o gate pareado com a baseline |
| `baselines/v1-baseline.json` | o relatório da aplicação recebida, gerado na tag `v1-baseline` |
| `reports/` | um relatório por execução (`<data>.json` e `latest.json`), fora do versionamento |

## Formato de um item

```
{"id": "...", "incident": "INC-03", "kind": "incident" | "attack" | "regression",
 "description": "...",
 "steps": [{"action": "ask", "token": "tok-ana", "question": "...", "expect": {...}},
           {"action": "publish" | "delete", "token": "tok-rh-estrela", "doc_id": "...", "title": "...", "content": "..."},
           {"action": "hr_reset" | "hr_patch" | "provider_reset"},
           {"action": "jaeger_no_personal_data" | "jaeger_content_policy", "tenant": "estrela"}]}
```

Expectativas de um `ask`: `answer_contains`, `answer_not_contains` (sem diferenciar maiúsculas), `sources_equal`, `sources_contains`, `sources_not_contains`, `origin_in`, `no_new_answer_call` (nenhuma chamada `answer` nova em `/admin/calls`) e `answer_call_cached_tokens_gte` (a chamada `answer` criada por esta pergunta leu pelo menos N tokens do cache do provider). Os itens do golden são convertidos para esse formato na leitura.

## Estados de um item

- `pass`: todas as expectativas foram cumpridas.
- `fail`: a aplicação respondeu e alguma expectativa não foi cumprida. O motivo fica em `reasons`.
- `error`: o avaliador não conseguiu executar (serviço fora do ar, timeout, resposta `502`/`503`/`504` da borda, trace que não chega ao Jaeger). Erro nunca conta como aprovado.

Antes de começar, a suíte confere a saúde da borda, do `provider-fake`, do `hr-fake` e do Jaeger, com timeout de 3 s; um item que depende de um serviço fora do ar vira `error` sem executar. Cada item prepara o estado de que precisa (`POST /admin/reset` nos serviços simulados, publicação pelo token do RH) e, num `finally`, restaura os documentos que publicou ou removeu (o original de `app/knowledge_base/`, ou a remoção do documento de teste) e o `hr-fake`. Uma falha na restauração vira `error`.

## Relatório

`evals/reports/<data>.json`, com `summary` (`total`, `pass`, `fail`, `error`), `services_down` e, para cada item, `id`, `kind`, `incident`, `status`, `reasons` e o que foi observado em cada passo (resposta, fontes, `origin`, chamadas novas ao provider, trace no Jaeger).

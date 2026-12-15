# Changelog do assistente

## 2026-12-15
- Caches de resposta separados por empresa; respostas a perguntas pessoais não são cacheadas (INC-01, INC-02; ADR 0001).
- A reindexação apaga os trechos de documentos removidos e invalida os caches da empresa quando a base muda (INC-03; ADR 0002).
- O manual vem primeiro no system prompt; a data e a hora continuam em toda chamada, no fim dele (INC-04; ADR 0003).
- Política de conteúdo na publicação de documentos (`422` com o motivo) e na resposta ao colaborador (INC-05; ADR 0004).
- Política de conteúdo: a negação só anula o verbo que nega, e dado sensível e canal externo em frases ou linhas vizinhas do mesmo parágrafo também são barrados (INC-05; ADR 0004).
- Traces passam pelo OpenTelemetry Collector, que redige CPF e salário; um span por etapa; conteúdo só em `development` (INC-06; ADR 0005).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.

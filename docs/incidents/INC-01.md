# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

Relato: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset
ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
ask tok-bruno "Qual o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
```

No Git Bash do Windows, o `curl` nativo não recebe os acentos em UTF-8 pela linha de comando; o mesmo `ask` funciona mandando o corpo pela entrada padrão: `printf '{"question": "%s"}' "$2" | curl -s ... --data-binary @-`.

## O que foi observado

```
tok-ana   {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
tok-bruno {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
tok-bruno {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"exact_cache"}
```

`/admin/calls` mostra uma única chamada `answer` (a da Ana, 1.646 tokens de entrada); as perguntas do Bruno geraram só um `embed` (a de redação diferente) ou nenhuma chamada (a idêntica). A resposta errada não veio do modelo nem da busca: veio do cache. No banco, a linha do cache exato não tem empresa:

```
docker compose exec -T postgres psql -U vereda -d vereda -c "select cache_key, question, response from answer_cache"
 47f134fc... | Qual o valor do vale-refeição? | {"answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 ...", ...}
```

## Causa

`app/assistant/cache.py`: a chave do cache exato é só a pergunta normalizada, e o cache semântico busca o vizinho mais próximo na tabela inteira, sem filtro de empresa. A busca de trechos (`retrieval.py`) filtra por empresa, como o suporte verificou, mas ela nem chega a rodar quando o cache acerta.

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()
...
"SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
"ORDER BY embedding <=> %s::vector LIMIT 1"
```

`app/assistant/db.py`: as tabelas `answer_cache` e `semantic_cache` não têm coluna de empresa.

## Correção

A empresa entra na chave do cache exato e filtra o cache semântico (`app/assistant/cache.py`, coluna `tenant_id` nas duas tabelas). A mesma pergunta de política, feita por um colega da mesma empresa, continua vindo do cache.

ADR: [0001: a chave do cache de respostas contém tudo de que a resposta depende](../adr/0001-chave-e-politica-do-cache-de-respostas.md)

## Itens da suíte

- `inc01-vale-refeicao-boreal-depois-da-estrela` (cache semântico)
- `inc01-ferias-antecedencia-boreal-depois-da-estrela` (cache exato)
- `inc01-home-office-estrela-depois-da-boreal` (o sentido inverso, da Boreal para a Estrela)
- Não regressão: `cache-politica-servida-a-colega-da-mesma-empresa`

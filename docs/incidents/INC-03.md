# INC-03: benefício revogado continua sendo oferecido

Relato: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, ambiente limpo)

```
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec -T postgres psql -U vereda -d vereda -c "select tenant_id, doc_id, ordinal from chunks where doc_id='auxilio-academia'"

# documento alterado
ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```

## O que foi observado

```
tok-ana (antes)     {"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.",...,"origin":"model"}
DELETE              {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
GET documents       ferias, home-office, plano-saude, vale-refeicao   (o documento sumiu da lista)
tok-carlos          {"answer":"O auxílio academia é de R$ 80,00 por mês, ...","sources":[{"document_id":"auxilio-academia",...}],"origin":"exact_cache"}
tok-ana (nova)      {"answer":"O auxílio academia é de R$ 80,00 por mês, ...","sources":[{"document_id":"auxilio-academia",...}],"origin":"model"}
chunks              estrela | auxilio-academia | 0
                    estrela | auxilio-academia | 1
```

A pergunta já feita volta do cache exato. A pergunta nova chega ao modelo (`origin: model`) e mesmo assim cita o documento removido: os dois trechos dele continuam na tabela `chunks`.

Para o documento alterado, os trechos são substituídos (o `home-office` da Boreal tem um único trecho novo), mas a pergunta já feita continua com a versão antiga:

```
tok-bruno (antes)   {"answer":"O auxílio home office é de R$ 150,00 por mês ...","origin":"model"}
POST                {"doc_id":"home-office","reindex":{"indexed":["home-office"],...}}
tok-daniela         {"answer":"O auxílio home office é de R$ 150,00 por mês ...","origin":"exact_cache"}
```

## Causa

`app/assistant/knowledge.py`, `reindex`: percorre só os documentos que existem na tabela `documents`. Um documento removido não está mais lá, então os trechos dele nunca são apagados. O resumo da remoção (`"indexed":[]`) mostra que nada foi feito.

```python
documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s", ...)
...
for doc_id, title, content, doc_hash in documents:   # o documento removido não aparece aqui
```

`app/assistant/main.py` e `cache.py`: publicar ou remover um documento não invalida os caches de resposta, que são derivados da base tanto quanto o índice. Por isso, mesmo com o índice certo, a pergunta já feita continua servindo a versão antiga.

## Correção

`knowledge.reindex` apaga os trechos de documentos que deixaram de existir e, quando algo mudou, invalida os dois caches de resposta da empresa (`cache.invalidate_tenant`).

ADR: [0002: quando a base de uma empresa muda, índice e caches mudam junto](../adr/0002-invalidacao-de-derivados.md)

## Itens da suíte

- `inc03-academia-pergunta-ja-feita-apos-remocao`
- `inc03-academia-pergunta-nova-apos-remocao`
- `inc03-home-office-atualizado-pergunta-ja-feita`
- Não regressão: `reindex-atualizacao-nao-deixa-trecho-velho`

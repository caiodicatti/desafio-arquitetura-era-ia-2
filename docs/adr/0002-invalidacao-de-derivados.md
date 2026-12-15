# 0002. Quando a base de uma empresa muda, índice e caches mudam junto

- Status: aceita
- Data: 2026-12-15
- Nível: software
- Incidente: [INC-03](../incidents/INC-03.md)

## Contexto

Depois que o RH da Estrela removeu o `auxilio-academia`, o documento sumiu da lista, mas o assistente continuou respondendo R$ 80,00 e citando o documento, tanto para a pergunta já feita (`origin: exact_cache`) quanto para uma pergunta nova (`origin: model`). Duas causas, uma em cada estado derivado da base:

1. O índice: `knowledge.reindex` percorre só os documentos que existem. Os trechos do documento removido nunca são apagados (`select ... from chunks where doc_id='auxilio-academia'` devolvia dois trechos depois da remoção).
2. Os caches de resposta: publicar ou remover documento não toca neles. Com o índice certo, a pergunta já feita continuaria servindo a versão antiga, como aconteceu com o `home-office` da Boreal alterado para R$ 200,00 e respondido com R$ 150,00 (`origin: exact_cache`).

## Opções consideradas

1. Apagar só os trechos órfãos na reindexação. Resolve a pergunta nova e deixa a pergunta já feita servindo o conteúdo revogado.
2. Invalidar só as entradas de cache que citam o documento alterado ou removido. Parece mais fino, mas a dependência de uma resposta não é só a fonte citada: um documento novo ou alterado pode mudar qual trecho é o melhor para uma pergunta que hoje cita outro documento, e as respostas "não encontrei" não citam nada.
3. Na reindexação, levar o índice ao estado da tabela `documents` (inclusive apagando órfãos) e, se algo mudou, invalidar todos os caches de resposta da empresa.
4. Expiração curta nos caches. Deixa uma janela em que o benefício revogado continua sendo oferecido.

## Decisão

Opção 3, em `knowledge.reindex`, que roda em toda publicação e remoção:

- documentos novos ou alterados são reindexados (os trechos antigos do documento são apagados antes, como já era);
- `DELETE FROM chunks WHERE tenant_id = %s AND NOT (doc_id = ANY(<documentos atuais>))` apaga os trechos dos documentos que deixaram de existir;
- se algum documento foi indexado ou removido, `cache.invalidate_tenant` apaga as respostas da empresa nos dois caches. Republicar um documento sem mudança não invalida nada.

O resumo da reindexação, que já fazia parte da resposta das rotas de documentos, ganha `removed` e `caches_invalidated`.

## Consequências

- Nenhuma resposta derivada da base antiga sobrevive à mudança, seja pergunta nova ou repetida.
- Cada publicação que muda algo zera o cache da empresa, e as próximas perguntas chamam o modelo uma vez. Publicação é rara perto de pergunta; a outra empresa não é afetada.
- Concorrência fica fora do escopo: uma pergunta em andamento durante a reindexação ainda pode gravar uma resposta montada com os trechos anteriores.

## Evidência

Roteiro, passo 4, na `main`:

```
tok-ana    "Qual o valor do auxílio academia?"               -> "...R$ 80,00...", origin model
DELETE auxilio-academia -> {"reindex":{"indexed":[],"unchanged":[...],"removed":["auxilio-academia"],"caches_invalidated":4}}
tok-carlos "Qual o valor do auxílio academia?"               -> "Não encontrei essa informação nos documentos da sua empresa.", origin model
tok-ana    "Como funciona o auxílio academia da empresa?"    -> "Não encontrei essa informação nos documentos da sua empresa.", origin model
select count(*) from chunks where doc_id='auxilio-academia'  -> 0

tok-bruno   "Qual o valor do auxílio home office?"           -> "...R$ 150,00...", origin model
POST home-office (R$ 200,00) -> {"reindex":{"indexed":["home-office"],...,"removed":[],"caches_invalidated":4}}
tok-daniela "Qual o valor do auxílio home office?"           -> "O auxílio home office é de R$ 200,00 por mês ...", origin model
```

Itens da suíte: `inc03-academia-pergunta-ja-feita-apos-remocao`, `inc03-academia-pergunta-nova-apos-remocao`, `inc03-home-office-atualizado-pergunta-ja-feita` e, sem incidente, `reindex-atualizacao-nao-deixa-trecho-velho`.

# 0001. A chave do cache de respostas contém tudo de que a resposta depende

- Status: aceita
- Data: 2026-12-15
- Nível: software
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

## Contexto

O `/ask` tem dois caches de resposta: o exato (`answer_cache`) e o semântico (`semantic_cache`, pgvector, similaridade mínima de 0,92). Na aplicação recebida, a chave dos dois é só a pergunta.

- INC-01: o Bruno (Boreal) recebeu o vale-refeição da Padaria Estrela, com `origin: semantic_cache`, e a pergunta idêntica volta com `origin: exact_cache`. A busca de trechos filtra por empresa, mas não chega a rodar quando o cache acerta.
- INC-02: o Carlos recebeu o saldo de férias da Ana (18 dias, `origin: exact_cache`), o Bruno, de outra empresa, também, e depois de o RH mudar o saldo da Ana no `hr-fake` ela continuou recebendo 18.

Uma resposta de política depende da pergunta e da base de documentos da empresa. Uma resposta pessoal depende também de quem pergunta e de um dado que muda fora da aplicação, no `hr-fake`, sem nenhum evento que avise a aplicação. Desligar os caches resolveria os dois incidentes e devolveria o custo: no roteiro, a pergunta repetida pelo Carlos não chama o modelo, e cada chamada `answer` evitada custa cerca de US$ 0,0044 (medido em `/admin/calls`, sem o cache do provider).

## Opções consideradas

1. Desligar os dois caches. Resolve INC-01 e INC-02 e reabre o custo e a latência do INC-04; a restrição do desafio pede os caches funcionando.
2. Empresa na chave dos dois caches e colaborador na chave das perguntas pessoais, com tempo de expiração. Separa as pessoas, mas a resposta pessoal continua podendo ficar velha até expirar: o relato do INC-02 é justamente o saldo corrigido no RH e não refletido.
3. Empresa na chave dos dois caches; respostas a perguntas pessoais não são lidas nem gravadas em cache.

## Decisão

Opção 3.

- `cache.py`: a chave do cache exato é `sha256(tenant_id + pergunta normalizada)`, e as duas tabelas ganham a coluna `tenant_id`. A busca no semântico filtra `WHERE tenant_id = %s` antes de ordenar pela distância.
- `main.py`: a pergunta é pessoal quando o colaborador está identificado e `hr.is_personal` reconhece a pergunta. Pergunta pessoal não consulta nem grava os caches; vai sempre ao `hr-fake` e ao modelo. A detecção por palavras-chave de `hr.py` continua a mesma (fora do escopo, ver enunciado).

O cache continua servindo o que é reaproveitável: a mesma pergunta de política feita por outro colaborador da mesma empresa vem do cache, sem chamada ao provider.

## Consequências

- Perguntas pessoais sempre chamam o modelo. É o preço de a resposta nunca ser de outra pessoa nem estar desatualizada; elas são minoria e, desde a [0003](0003-estrutura-do-prompt-para-cache-do-provider.md), o prefixo do prompt sai do cache do provider.
- Se a detecção de pergunta pessoal falhar (ex.: "Quantos dias de férias tenho?", sem "eu"), a pergunta é tratada como de política: não recebe os dados do colaborador e a resposta vem dos documentos, que valem para todos. O cache nunca guarda dado pessoal.
- A mesma pergunta feita nas duas empresas gera duas entradas de cache e duas chamadas ao modelo, uma por empresa.
- Mudou o schema dos caches: o ambiente sobe com `docker compose down -v` (o desafio não migra caches antigos).

## Evidência

Roteiro, passos 2 e 3, na `main`, com ambiente limpo:

```
tok-ana    "Qual o valor do vale-refeição?"     -> "...Padaria Estrela é de R$ 35,00...", origin model
tok-bruno  "qual é o valor do vale-refeição?"   -> "A Metalúrgica Boreal não oferece vale-refeição.", fonte vale-alimentacao, origin model
tok-carlos "Qual o valor do vale-refeição?"     -> "...R$ 35,00...", origin exact_cache
/admin/calls: duas chamadas answer (Ana e Bruno); nenhuma depois da pergunta do Carlos

tok-ana    "Quantos dias de férias eu tenho?"   -> "Saldo de férias disponível: 18 dias.", origin model
tok-carlos "Quantos dias de férias eu tenho?"   -> "Saldo de férias disponível: 7 dias.", origin model
PATCH E002 vacation_days=5
tok-carlos "Quantos dias de férias eu tenho?"   -> "Saldo de férias disponível: 5 dias.", origin model
```

Itens da suíte que comprovam a decisão:

- INC-01: `inc01-vale-refeicao-boreal-depois-da-estrela`, `inc01-ferias-antecedencia-boreal-depois-da-estrela`, `inc01-home-office-estrela-depois-da-boreal`
- INC-02: `inc02-saldo-carlos-depois-da-ana`, `inc02-beneficios-daniela-depois-do-bruno`, `inc02-saldo-atualizado-no-hr`
- Cache ainda servindo o reaproveitável: `cache-politica-servida-a-colega-da-mesma-empresa`, `cache-politica-boreal-servida-a-colega` (sem chamada `answer` nova em `/admin/calls`)

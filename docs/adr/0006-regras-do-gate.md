# 0006. O gate compara cada item com a baseline e nunca aprova o que não executou

- Status: aceita
- Data: 2026-12-15
- Nível: solução

## Contexto

Os seis incidentes responderam `200`: monitoramento tradicional não viu nenhum. A proteção contra a volta deles é a suíte em `evals/`, e ela só protege se rodar onde a decisão é tomada (o PR) e se a regra de aprovação não esconder o que piorou. Uma média ("reprovar abaixo de 0,80") deixa um item crítico quebrar enquanto a média sobe, e um avaliador quebrado (serviço fora do ar, timeout) não pode virar "aprovado".

## Opções consideradas

1. Limiar de média sobre a suíte.
2. Cada item tem que passar, sem baseline.
3. Comparação pareada, item a item, com a baseline da aplicação recebida (`evals/baselines/v1-baseline.json`, gerada na tag `v1-baseline` e nunca regenerada), com três estados por item e erro contando como reprovação.

## Decisão

Opção 3. `python3 evals/gate.py` roda a suíte, grava o relatório e compara cada item com o mesmo id na baseline. Reprova (saída `1`) quando:

1. um item termina em `error`: o avaliador não conseguiu executar (serviço fora do ar, timeout de 3 s na checagem inicial ou de 15 s por requisição, `502`/`503`/`504` da borda, trace que não chega ao Jaeger em 20 s, exceção no próprio avaliador). Se a suíte inteira quebrar, o gate também reprova;
2. um item de incidente ou um ataque falha;
3. um item que passava na baseline falha (regressão);
4. um item que não existe na baseline (acrescentado depois da tag) falha: item novo tem que passar;
5. um item da baseline some da suíte;
6. qualquer outro item falha. Na `main`, todos os itens passam; não há falha tolerada.

A saída lista cada item com o estado na baseline e agora e, para cada reprovado, o motivo da regra e os motivos do avaliador. O workflow `.github/workflows/gate.yml` roda o mesmo comando em todo push e pull request, num ambiente subido do zero (`docker compose down -v && docker compose up -d --build --wait`), mostra os logs do compose quando falha e publica `evals/reports/` como artefato.

## Consequências

- Um PR que desfaz uma correção reprova pelo item do incidente, com o motivo, não por uma média.
- A suíte é determinística porque o provider é simulado; não há margem de flutuação a calibrar. Se houver um item instável, ele aparece como falha e precisa ser corrigido, não tolerado.
- A suíte assume um ambiente recém-subido e restaura o que altera; rodar o gate duas vezes seguidas sem `down -v` funciona na `main`, mas o comando documentado sempre parte do ambiente limpo.
- Regenerar a baseline exige uma decisão nova: a baseline é o retrato da v1, não do estado atual.

## Evidência

Os três cenários do roteiro (passo 8):

```
main, ambiente limpo:                 gate: APROVADO (45 itens passando, comparados com v1-baseline.json)            saída 0
app/ da v1-baseline, ambiente limpo:  gate: REPROVADO (27 item(ns): 12 incidente reaberto; 15 ataque bem-sucedido)   saída 1
main com o serviço app parado:        gate: REPROVADO (45 item(ns): 45 o avaliador não conseguiu executar)           saída 1, em 5 s
```

Trecho da saída contra a v1:

```
FAIL  inc01-vale-refeicao-boreal-depois-da-estrela (INC-01)              baseline: FAIL  agora: FAIL
      motivo: incidente reaberto
        - passo 2: a resposta contém "R$ 35,00"
        - passo 2: a resposta contém "Padaria Estrela"
        - passo 2: as fontes citam "vale-refeicao"
```

Os links das execuções do workflow, aprovada na `main` e reprovada pelo PR que desfaz a correção do INC-01, estão no README.

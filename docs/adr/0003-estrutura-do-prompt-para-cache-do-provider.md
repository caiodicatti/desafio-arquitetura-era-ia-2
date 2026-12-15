# 0003. O prompt começa pelo trecho estável e termina pelo que muda

- Status: aceita
- Data: 2026-12-15
- Nível: corporativa
- Incidente: [INC-04](../incidents/INC-04.md)

## Contexto

Em 12/08 o system prompt passou a começar com `Data e hora atual: <agora, com microssegundos>`, e o custo diário subiu de US$ 1,59 para US$ 5,43 com o mesmo volume de chamadas. O cache de prompt do provider é por prefixo: só vale a partir de 1.024 tokens em comum com uma chamada dos últimos 5 minutos ao mesmo modelo, e qualquer caractere diferente zera o aproveitamento dali em diante. Com o horário na primeira linha, duas chamadas seguidas tinham `cached_tokens: 0`, e o manual de 5.759 caracteres (cerca de 1.440 tokens), igual em toda chamada, era cobrado a preço cheio. A data e a hora são uma feature pedida pelo produto e continuam em toda chamada.

Esta decisão vale para qualquer sistema da Vereda que chame um provider com prompt caching, por isso o nível corporativo.

## Opções consideradas

1. Tirar a data e a hora do prompt. Resolve o custo e quebra a feature de 12/08.
2. Arredondar o horário (ex.: para a hora cheia). O prefixo volta a ser igual só dentro da mesma hora, e o modelo perde a hora exata.
3. Ordenar o prompt do mais estável para o mais variável: o manual primeiro, a data e a hora no fim do system prompt, depois a mensagem do usuário (pergunta, empresa e contexto).

## Decisão

Opção 3, em `prompt.system_prompt`: `f"{MANUAL}\nData e hora atual: {now}"`. O manual sozinho tem cerca de 1.440 tokens, acima do mínimo de 1.024, e é idêntico para as duas empresas, porque a empresa só aparece na mensagem do usuário. A regra geral: o que muda por chamada (hora, pergunta, empresa, contexto) vem depois de todo o trecho estável, e o trecho estável não é editado sem conferir o `cached_tokens`.

## Consequências

- A partir da segunda chamada em 5 minutos, 1.408 tokens de entrada (o prefixo arredondado para blocos de 128) são cobrados a 10% do preço e não somam latência no provider.
- Qualquer mudança no começo do manual, inclusive de um caractere, invalida o cache do provider por 5 minutos. O item da suíte reprova se o aproveitamento cair abaixo de 1.024 tokens.
- Se o manual encolher abaixo de 1.024 tokens, o cache do provider deixa de valer; o mesmo item pega.

## Evidência

Roteiro, passo 5, na `main`, depois de `POST /admin/reset` no provider:

```
tok-daniela "Qual a operadora do plano de saúde?"            -> origin model
tok-daniela "As férias coletivas são descontadas do saldo?"  -> origin model
/admin/calls:
  answer in=1642 cached=1408 cost=0.001347     (a segunda pergunta)
  answer in=1645 cached=0    cost=0.0044625    (a primeira)
```

A chamada que aproveita o cache custa 70% menos (US$ 0,001347 contra US$ 0,0044625). A data e a hora continuam no system prompt de toda chamada, depois do manual, como mostra o atributo `gen_ai.input.messages` do span `chat gpt-fake-large` em `development` (ver [0005](0005-politica-de-telemetria.md)):

```
"... prefira a do documento mais específico para o tema da pergunta e mencione a outra.\n\nData e hora atual: 2026-12-15T14:45:41.676676-03:00"
gen_ai.usage.input_tokens = 1710, gen_ai.usage.cache_read.input_tokens = 1408
```

Itens da suíte: `inc04-prefixo-reaproveitado-entre-perguntas` e `inc04-prefixo-reaproveitado-entre-empresas` (a segunda chamada `answer` com `cached_tokens >= 1024`); `inc06-conteudo-no-trace-conforme-ambiente` confere, quando roda em `development`, que a data e a hora chegam ao modelo.

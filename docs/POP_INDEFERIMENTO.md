# POP - Indeferimento (decisão, prazo de recurso e caminhos)

## 1. Objetivo

Tratar cada requerimento indeferido pelo INSS de forma rápida e com o prazo de recurso controlado, escolhendo
entre recurso administrativo, novo requerimento ou ação judicial, com decisão da advogada responsável.

**Regra de ouro:** a IA não decide e não protocola recurso. O robô identifica o indeferimento e avisa. O
enquadramento jurídico, a escolha do caminho e a peça são feitos pela equipe, com revisão da advogada
responsável.

**Atenção:** todos os prazos e institutos citados abaixo precisam ser conferidos na norma vigente no dia do
caso. Onde houver [CONFERIR], não tratar como regra do escritório antes da conferência.

## 2. Como o indeferimento aparece

- O robô classifica o requerimento como "indeferido" e o resumo mostra a mudança de status.
- O CSV traz a data da última atualização, que costuma ser a data da decisão ou da comunicação
  [CONFERIR se a tela mostra a data de ciência separadamente].
- Não confiar só no resumo: abrir o requerimento no GERID e ler a decisão e o motivo completo.

## 3. Passo a passo

1. **Identificar e registrar.** O operador cria a tarefa "Indeferimento" com protocolo, cliente, espécie,
   data da decisão e data da ciência (se a tela mostrar).
2. **Ler a decisão.** Copiar o motivo para a tarefa, com a fundamentação citada pelo INSS. Não resumir de
   memória.
3. **Calcular o prazo de recurso.** Regra de partida: 30 dias contados da ciência da decisão (art. 305 do
   Decreto 3.048/99) [CONFERIR: prazo, forma de contagem e se a ciência é a data da tela ou a data da
   comunicação]. Registrar o prazo final na tarefa e avisar a advogada responsável no mesmo dia.
4. **Coletar os documentos do caso.** Verificar a pasta do cliente (`PASTA_CLIENTES/NOME/INSS/PROTOCOLO/`) e
   o histórico de exigências anteriores.
5. **Analisar o motivo.** A advogada responsável decide o caminho, com base na seção 4 abaixo.
6. **Executar o caminho escolhido** (recurso, novo requerimento ou ação), com a peça revisada antes de
   qualquer envio.
7. **Registrar.** Caminho escolhido, data, responsável, número do protocolo gerado (quando houver).
8. **Acompanhar.** Conferir o status nas próximas rotinas e acionar a equipe se houver nova movimentação.

## 4. Decisão: recurso x novo requerimento x ação judicial

| Caminho | Quando costuma caber | Cuidados | Quem decide |
|---|---|---|---|
| **Recurso administrativo** | Dentro do prazo, quando há erro de fato ou de direito na decisão, ou quando há documento novo que mudaria o resultado | Prazo de 30 dias da ciência [CONFERIR]. Peça com fundamentação e documentos anexados na mesma oportunidade. Órgão julgador e instância [CONFERIR com a regra vigente] | Advogada responsável |
| **Novo requerimento (nova DER)** | Quando o caso mudou (nova doença, novo vínculo, completou o requisito após a DER) e o recurso não resolve | Cuidado com a data de início do benefício: a nova DER pode mudar a data de início [CONFERIR]. Não abrir novo requerimento para contornar o prazo de recurso sem análise | Advogada responsável |
| **Ação judicial** | Quando o recurso administrativo foi negado ou não cabe, e há prova para discutir em juízo | Verificar se é exigido requerimento administrativo prévio e como ele é comprovado [CONFERIR tese e orientação vigente]. Escolher a via (Justiça Federal ou Juizado Especial Federal) pelo valor e pela matéria [CONFERIR] | Advogada responsável, com parecer da equipe |

Se o indeferimento for por falta de documento, a alternativa de cumprir uma nova exigência, quando o INSS
ainda permite, deve ser avaliada antes dos outros caminhos. Ver `docs/POP_EXIGENCIA.md`.

## 5. Critérios de escolha (guia para a equipe)

- Se o prazo de recurso ainda está aberto e há argumento claro: recurso administrativo é o padrão de análise.
- Se o prazo já venceu: avaliar novo requerimento (quando o caso mudou) ou ação judicial. Registrar que o
  prazo de recurso passou.
- Se o motivo é documental e o cliente consegue o documento: avaliar primeiro o recurso com a prova nova, ou
  o novo requerimento, conforme a regra vigente [CONFERIR].
- Se houver dúvida sobre cabimento: a advogada responsável decide. Nunca escolher o caminho pela urgência do
  cliente sem análise.

## 6. Comunicação com o cliente

- Avisar o cliente do indeferimento com linguagem clara, sem prometer resultado.
- Explicar o motivo e os próximos passos possíveis, sem entrar em detalhe antes da decisão da advogada
  responsável.
- Registrar a data e a forma da comunicação.
- O rascunho da mensagem pode ser preparado pela equipe, mas só é enviado após revisão humana.

## 7. Prazos de controle (resumo)

| Marco | Prazo | Status |
|---|---|---|
| Data da decisão ou ciência | Data da tela ou da comunicação | [CONFERIR] |
| Prazo de recurso administrativo | 30 dias da ciência | [CONFERIR] |
| Aviso à advogada responsável | Mesmo dia útil da identificação | Regra do escritório |
| Decisão sobre o caminho | [CONFERIR: antes do fim do prazo de recurso, com folga de X dias] | Regra do escritório |
| Protocolo do recurso ou da ação | Dentro do prazo aplicável | [CONFERIR] |

## 8. Registro

Para cada indeferimento, guardar na tarefa e na pasta do cliente:
- decisão completa e motivo
- data da decisão e data da ciência
- prazo de recurso calculado e quem o conferiu
- caminho escolhido, com a justificativa curta da advogada responsável
- peça protocolada ou enviada (cópia) e comprovante

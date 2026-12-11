# POP - Exigência (do recebimento ao acompanhamento)

## 1. Objetivo

Conduzir cada exigência do INSS do recebimento ao acompanhamento depois do cumprimento, com prazo controlado,
documentos conferidos pela advogada responsável e registro de cada passo.

**Regra de ouro:** a IA (o robô e os agentes do projeto) lê, organiza, calcula prazo, prepara rascunhos e
avisa. Quem cumpre a exigência é uma pessoa autorizada, no GERID, com o próprio login/certificado. Nenhuma
mensagem, anexo ou confirmação sai sem revisão humana.

## 2. Fluxo ponta a ponta

```
Recebida (robô) -> Análise -> Pedido ao cliente -> Conferência -> Cumprimento humano -> Acompanhamento
```

| Etapa | Quem | Entrada | Saída | Prazo interno |
|---|---|---|---|---|
| 1. Recebida | Robô (diário) + operador | Resumo com categoria "exigência" | Tarefa criada e distribuída | Mesmo dia útil |
| 2. Análise | Responsável da tarefa, com apoio do analista de exigências | Texto da exigência, prazo real, histórico | Checklist de documentos e rascunho de orientação | [CONFERIR: 1 dia útil] |
| 3. Pedido ao cliente | Equipe de atendimento | Checklist aprovado pela advogada responsável | Cliente avisado, com lista do que falta | Mesmo dia da análise |
| 4. Conferência | Advogada responsável | Documentos recebidos do cliente | Documentos aprovados ou devolvidos para ajuste | [CONFERIR: 1 dia útil após recebimento] |
| 5. Cumprimento humano | Pessoa autorizada | Documentos aprovados | Exigência cumprida no GERID | Com folga de [CONFERIR] dias antes do prazo |
| 6. Acompanhamento | Operador | Protocolo cumprido | Status atualizado no sistema e no resumo | Conferir em 1 a 3 dias úteis [CONFERIR] |

## 3. Passo a passo

### 3.1 Recebida

1. O robô marca o requerimento como "exigência" no resumo e no CSV. Ele também baixa os documentos da
   exigência para a pasta do cliente (`PASTA_CLIENTES/NOME/INSS/PROTOCOLO/`).
2. O operador abre o item no GERID e confirma três coisas: o texto completo da exigência, o prazo da tela e
   o que o INSS pede exatamente.
3. Se o prazo não aparecer na tela, o resumo mostra o prazo estimado (30 dias da última movimentação, por
   padrão). Marcar a data como estimada até confirmar.
4. Criar a tarefa interna com protocolo, cliente, espécie, prazo real e responsável.

### 3.2 Análise

5. Ler o texto da exigência e separar:
   - **O que o INSS pede** (documentos, esclarecimentos, cumprimento de tarefa específica)
   - **O que o escritório já tem** (pasta do cliente, documentos anteriores)
   - **O que falta** (vira pedido ao cliente)
6. Verificar se a exigência é compatível com o requerimento. Exigência que pede algo fora do escopo ou que
   parece erro do INSS: não cumprir por conta própria. Levar à advogada responsável.
7. Montar o checklist usando a seção 4 deste POP. Marcar tudo que o INSS pediu e não está na lista como
   "pedido específico do INSS".
8. Sugerir um rascunho de mensagem ao cliente. A IA pode preparar o rascunho, mas o texto só é enviado depois
   de revisão humana.

### 3.3 Pedido ao cliente

9. Enviar ao cliente a lista do que falta, com prazo de resposta curto e claro. Exemplo de estrutura (sem
   dados reais): "Precisamos de [documento] até [data], para responder ao INSS dentro do prazo."
10. Registrar: data do pedido, forma de contato, documentos pedidos, data de resposta esperada.
11. Se o cliente não responder em [CONFERIR] dias úteis, comunicar a advogada responsável. Não esperar o prazo
    final para avisar.

### 3.4 Conferência

12. Receber os documentos. Conferir:
    - Legibilidade (documento inteiro, sem corte, sem sombra)
    - Titular correto (nome e CPF batem com o cliente)
    - Data de emissão compatível com o que o INSS pede [CONFERIR se o INSS exige validade específica para o documento]
    - Ordem e nomes de arquivo padronizados
13. A advogada responsável aprova ou devolve. Devolução sempre por escrito, com o motivo.
14. Documentos aprovados ficam na pasta do cliente, em subpasta própria da exigência.

### 3.5 Cumprimento humano

15. A pessoa autorizada entra no GERID com o próprio login/certificado e cumpre a exigência. Nenhum robô
    ou agente faz esse passo.
16. Anexar somente os documentos aprovados. Conferir o tamanho e o formato permitidos pela tela [CONFERIR
    limites de tamanho e formato do GERID].
17. Antes de confirmar, conferir protocolo, texto e anexos com a advogada responsável, se ela não tiver
    aprovado o envio diretamente.
18. Guardar o comprovante de cumprimento (número ou recibo da tela) na pasta do cliente.

### 3.6 Acompanhamento

19. Registrar no sistema do escritório: data do cumprimento, quem cumpriu, número do recibo.
20. Nas próximas rotinas, conferir se o status mudou. Esperado: sair de "Exigência" para análise ou outra
    situação [CONFERIR o status que aparece após o cumprimento na tela real].
21. Se o status não mudar em [CONFERIR] dias úteis, verificar no GERID e registrar a pendência.
22. Quando houver decisão, seguir `docs/POP_INDEFERIMENTO.md` se for negativa, ou encerrar a tarefa se for
    positiva.

## 4. Checklist de documentos comuns por espécie

Lista de partida, não exaustiva. Em toda exigência, conferir o texto oficial do INSS: o que ele pedir
prevalece sobre esta lista. Tudo marcado [CONFERIR] deve ser confirmado com a regra vigente antes de virar
padrão do escritório.

### 4.1 Rural (segurado especial e trabalhador rural)

- [ ] Documentos pessoais: RG, CPF, certidão de nascimento ou casamento [CONFERIR]
- [ ] Declaração do exercício de atividade rural (autodeclaração ou declaração de sindicato, conforme a regra) [CONFERIR]
- [ ] Documentos que comprovem a atividade no período: notas fiscais de produtor, recibos de venda, comprovantes de entrega à cooperativa [CONFERIR a lista de início de prova material]
- [ ] Documento de imóvel rural ou contrato de parceria, arrendamento ou comodato, com registro quando exigido [CONFERIR]
- [ ] CCIR, ITR, cadastro do imóvel rural (INCRA) [CONFERIR se são exigidos]
- [ ] DAP ou CAF, quando aplicável ao segurado especial [CONFERIR]
- [ ] Documentos da família que mostrem a vida no campo (escolar, saúde, comprovantes em nome do grupo familiar) [CONFERIR]
- [ ] Declaração de residência no imóvel rural [CONFERIR]

### 4.2 BPC (Benefício de Prestação Continuada)

- [ ] Documentos pessoais do requerente e do representante legal, se houver
- [ ] Inscrição no CadÚnico atualizada [CONFERIR]
- [ ] Comprovantes de renda de todo o grupo familiar [CONFERIR quais e a forma]
- [ ] Comprovante de residência
- [ ] Laudo ou relatório médico, para deficiência [CONFERIR modelo e validade]
- [ ] Documentos de avaliação social, quando exigidos [CONFERIR]
- [ ] Certidão de óbito, se houver falecimento que mude a composição familiar [CONFERIR]

### 4.3 Auxílio por incapacidade (auxílio por incapacidade temporária ou aposentadoria por incapacidade)

- [ ] Documentos pessoais
- [ ] Atestados e relatórios médicos com CID, data de início dos sintomas e prognóstico [CONFERIR]
- [ ] Exames complementares que fundamentem o quadro
- [ ] Prontuários e receitas de tratamento, quando solicitados
- [ ] Comprovante de vínculo ou contribuição (CNIS, CTPS) [CONFERIR se é necessário em exigência]
- [ ] Laudos de internação ou de acompanhamento especializado, se houver

### 4.4 Salário-maternidade

- [ ] Documentos pessoais
- [ ] Certidão de nascimento ou documento de adoção/guarda [CONFERIR]
- [ ] Comprovante de vínculo: carteira de trabalho, contrato, registro no CNIS, ou comprovante de atividade
      rural quando for segurada especial [CONFERIR]
- [ ] Documentos de contribuição ou de atividade no período de carência e no período de afastamento [CONFERIR]
- [ ] Atestado médico, quando o caso exigir [CONFERIR]

### 4.5 Aposentadorias (idade, tempo de contribuição, especial, rural)

- [ ] Documentos pessoais e certidão de casamento, se houver alteração de nome [CONFERIR]
- [ ] CNIS atualizado e extrato de vínculos
- [ ] CTPS, inclusive páginas de anotações e alterações de contrato
- [ ] Para atividade especial: PPP, LTCAT, laudos técnicos e formulários da empresa [CONFERIR quais são exigidos no caso]
- [ ] Documentos de rural, quando for o caso (ver 4.1)
- [ ] Declaração de tempo de contribuição de outros regimes ou de servidor público, se houver [CONFERIR]
- [ ] Documentos de recolhimento como contribuinte individual ou facultativo, se houver [CONFERIR]

## 5. Regras de ouro da etapa de cumprimento

- Nunca cumprir sem a aprovação da advogada responsável.
- Nunca usar login, certificado ou senha de outra pessoa.
- Nunca enviar documento de um cliente dentro do processo de outro.
- Em dúvida sobre o que o INSS pede, parar e perguntar. Melhor perder um dia do que cumprir errado.
- O resumo do robô e as sugestões dos agentes são rascunhos. Quem decide é a advogada responsável.

## 6. Indicadores desta etapa

- Tempo entre recebimento e análise concluída
- Tempo de resposta do cliente
- Exigências devolvidas na conferência (motivo mais frequente)
- Cumprimentos feitos com folga de prazo
- Exigências sem mudança de status no prazo de acompanhamento

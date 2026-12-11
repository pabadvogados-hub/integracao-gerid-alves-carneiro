# POP - Rotina diária do GERID

## 1. Objetivo

Garantir que todo requerimento do escritório no INSS (GERID / Portal de Atendimento) seja lido todo dia útil,
que nenhuma exigência passe sem ser vista, distribuída e acompanhada dentro do prazo, e que o sistema do
escritório reflita a situação real do INSS.

Este POP cobre a rotina diária. Os detalhes de cada tipo de situação estão em:
- `docs/POP_EXIGENCIA.md` (exigência, do recebimento ao acompanhamento)
- `docs/POP_INDEFERIMENTO.md` (indeferimento e recurso)
- `docs/FALHAS_E_SOLUCOES.md` (quando algo não funciona)

**Regra de ouro:** o robô não protocola nada. Ele lê, organiza e avisa. Cumprir exigência, anexar e enviar
são sempre feitos por uma pessoa autorizada, no GERID, com o certificado dela.

## 2. Responsáveis

| Papel | Quem | Função |
|---|---|---|
| Operador da rotina | Pessoa designada pela advogada responsável | Confere a execução do robô, lê o resumo, distribui, acompanha as pendências |
| Advogada responsável | [CONFERIR nome do cargo/pessoa no escritório] | Decide a estratégia, aprova o cumprimento, assina o que for enviado ao INSS |
| Pessoa autorizada a cumprir | Advogado ou equipe com acesso ao GERID | Cumpre a exigência manualmente no GERID, com seu próprio login/certificado |
| Responsável pelo PC | [CONFERIR] | Mantém o PC ligado, o token espetado e o usuário Windows logado |

Nomes e funções precisam ser preenchidos pelo escritório. Não preencher com dados fictícios em versões usadas de verdade.

## 3. Frequência e horários

- **07:00, de segunda a sábado:** o Agendador do Windows roda `rodar_diario.bat` (`python -m gerid diario`).
  Faz a leitura, baixa documentos, gera o resumo e envia o lote ao sistema.
- **Até 08:30:** o operador lê o resumo e trata os urgentes (passos 1 a 4 abaixo).
- **13:00, de segunda a sábado:** o robô roda de novo. O operador faz a conferência da tarde (passo 9).
- **Domingo e feriados:** sem rotina. Feriados: [CONFERIR se o escritório quer desligar a rotina nesses dias].

## 4. Entradas

- `saida/resumo_AAAA-MM-DD.md`: resumo do dia, com os urgentes no topo
- `saida/requerimentos_AAAA-MM-DD.csv`: planilha completa (separador `;`), com prazo e se o prazo é estimado
- `saida/SESSAO_EXPIRADA.txt`: existe só quando o robô não conseguiu entrar no GERID
- `saida/lote_PENDENTE_*.json`: lote que não chegou ao sistema e aguarda reenvio
- `logs/gerid_AAAA-MM.log`: log mensal da rotina
- Mensagens de comunicação do cliente e documentos recebidos (para cobrança de documentos)

## 5. Passo a passo

### Manhã (07:00 a 08:30)

1. **Confirmar que a rotina rodou.** Abrir `saida/` e ver se existe o `resumo_AAAA-MM-DD.md` do dia.
   - Se existir `saida/SESSAO_EXPIRADA.txt`: a rotina não leu nada. Seguir `docs/FALHAS_E_SOLUCOES.md`
     (seção "Sessão expirada") antes de qualquer outra coisa.
   - Se não existir resumo nem aviso: ver o log em `logs/` e acionar o responsável técnico.
2. **Ler o resumo.** Começar pelo bloco URGENTE. Anotar para cada item: protocolo, requerente, serviço,
   prazo (e se é estimado), categoria.
3. **Tratar os urgentes.** Urgente é exigência com prazo em até `ALERTA_DIAS` dias (padrão: 5 dias corridos),
   ou prazo já vencido. Para cada um:
   - Confirmar o prazo real no GERID, principalmente se o resumo marcar "estimado"
   - Avisar a advogada responsável no mesmo dia
   - Abrir o `docs/POP_EXIGENCIA.md` e seguir a partir da etapa de análise
4. **Ler as mudanças do dia.** O resumo separa:
   - **Mudou de status:** ex.: "Em análise" para "Exigência" (vira tarefa de análise); "Em exigência" para
     "Concedido" ou "Indeferido" (ver `docs/POP_INDEFERIMENTO.md` se for indeferido)
   - **Novos:** requerimentos que apareceram. Conferir se o escritório já tinha o cliente e registrar o
     responsável
   - **Sumiram:** requerimentos que saíram da lista. Não assumir que foram concluídos: confirmar no GERID
     pelo protocolo antes de dar como encerrado
5. **Distribuir as exigências.** Cada exigência nova recebe um responsável na tarefa interna do escritório
   (sistema do escritório ou planilha da equipe [CONFERIR qual é a ferramenta]), com:
   - protocolo, nome do cliente, espécie do benefício
   - prazo real (data limite) e a data que o prazo foi conferido
   - link ou caminho da pasta do cliente (`PASTA_CLIENTES/NOME/INSS/PROTOCOLO/`)
6. **Conferir o prazo estimado no sistema.** Para todo item com "prazo estimado: sim", o prazo do resumo é só
   uma estimativa (30 dias da última movimentação, por padrão). Confirmar a data no GERID e atualizar o
   sistema do escritório com a data correta. Estimativa não é prazo fatal.
7. **Contatar o cliente para documentos.** Quando a exigência pede documento que o escritório não tem:
   - Usar a lista do `docs/POP_EXIGENCIA.md` (checklist por espécie) para pedir só o que falta
   - Registrar a data do pedido e a forma de contato (WhatsApp, telefone, e-mail)
   - Não usar nenhum canal que o cliente não autorizou [CONFERIR política de contato do escritório]
8. **Cumprimento manual.** A pessoa autorizada cumpre a exigência no GERID, com o próprio login/certificado:
   - Documentos revisados pela advogada responsável antes do envio
   - Nunca cumprir com documento ilegível, incompleto ou de outro cliente
   - O robô nunca faz esse passo. A trava do código bloqueia cliques em "Cumprir exigência", "Enviar",
     "Anexar" e "Confirmar", de propósito
9. **Registro no sistema.** Depois de cumprir, a pessoa registra no sistema do escritório: data do
   cumprimento, quem cumpriu, documentos enviados e número do recibo (se o GERID mostrar). Esse registro
   fica junto da tarefa.

### Tarde (13:00 a 17:00)

10. **Conferência das 13h.** Abrir o resumo da tarde (`resumo_AAAA-MM-DD.md` é regerado; conferir a hora no
    cabeçalho do arquivo). Verificar:
    - Se alguma exigência cumprida de manhã mudou de status. Se não mudou, anotar e acompanhar no dia seguinte
    - Se apareceu alguma exigência nova
    - Se o lote foi enviado ao sistema (ver `docs/FALHAS_E_SOLUCOES.md`, seção "Lote pendente")
11. **Fechamento.** Anotar no registro diário do escritório: exigências novas, cumpridas, pendentes com
    cliente, indeferimentos e falhas da rotina.

### Dia seguinte

12. Repetir o passo 1. Itens cumpridos devem sair da lista de urgentes. Se ainda estiverem, investigar.

## 6. Saídas

- Sistema do escritório atualizado (upsert por protocolo)
- Documentos dos requerimentos na pasta do cliente (`PASTA_CLIENTES/NOME/INSS/PROTOCOLO/`)
- Tarefas distribuídas, com responsável e prazo
- Registro do cumprimento feito pela pessoa autorizada
- Anotação do fechamento do dia

## 7. Indicadores

Acompanhar semanalmente (o operador, com a advogada responsável):

| Indicador | Como medir | Meta |
|---|---|---|
| Rotinas que rodaram no horário | Resumos das 07:00 e 13:00 existentes em `saida/` | [CONFERIR] 100% dos dias úteis |
| Exigências novas por dia | Contagem de "novos" com categoria exigência | Só informativo |
| Urgentes sem responsável | Itens urgentes sem tarefa distribuída no mesmo dia | 0 |
| Cumprimentos no prazo | Cumprimentos com data menor ou igual ao prazo real | [CONFERIR meta do escritório] |
| Prazos estimados não conferidos | Itens com "prazo estimado: sim" sem confirmação no GERID | 0 ao fim do dia |
| Pendências com cliente | Exigências aguardando documento do cliente, com data do último contato | Ninguém sem contato há mais de [CONFERIR] dias |
| Lotes pendentes | Arquivos `saida/lote_PENDENTE_*.json` | 0 ao fim do dia |

## 8. Exceções

- **Sessão expirada ou PIN errado:** o robô não lê nada e grava `SESSAO_EXPIRADA.txt`. Não repetir o
  login várias vezes seguidas. Ver `docs/FALHAS_E_SOLUCOES.md`.
- **Lista vazia ou número de requerimentos caindo de repente:** possível mudança na tela do INSS. Não
  enviar nada manualmente ao sistema. Ver `docs/FALHAS_E_SOLUCOES.md`.
- **Rotina não rodou (PC desligado, Agendador parado):** ler o resumo do dia que foi perdido assim que o
  PC voltar, com `python -m gerid diario --ver` [CONFERIR se a tarefa agendada roda ao ligar o PC]. Tratar
  os urgentes manualmente no GERID enquanto isso.
- **Requerimento sem protocolo ou sem CPF na leitura:** registrar no sistema com a observação e conferir
  manualmente no GERID.
- **Cliente que não responde:** após [CONFERIR] tentativas, comunicar a advogada responsável. Não cumprir
  exigência sem os documentos necessários.

## 9. Relação com outros documentos

- Exigência nova ou em andamento: `docs/POP_EXIGENCIA.md`
- Indeferimento ou decisão desfavorável: `docs/POP_INDEFERIMENTO.md`
- Erro técnico, sessão, certificado, lote: `docs/FALHAS_E_SOLUCOES.md`
- Dados pessoais: `docs/LGPD.md`

---
description: Rotina diária do GERID - roda o diário, lê o resumo e aciona a controladoria de prazos
---

Rotina diária do GERID/INSS do escritório Alves Carneiro Advocacia. Siga na ordem. Não protocole, não cumpra exigência e não envie nada fora da rotina.

1. **Pré-checagem.** Confirme que estamos na raiz do repo e que `.env` existe (sem mostrar os valores). Verifique se já existe `saida/SESSAO_EXPIRADA.txt`. Se existir, leia o motivo, diga à advogada o que fazer (ver `CLAUDE.md`, seção SESSAO_EXPIRADA) e pare aqui: não rode o diário com sessão caída sem o login.

2. **Rotina.** Rode `python -m gerid diario`. Se o usuário pediu visualização, use `--ver`. Acompanhe a saída:
   - código 0: segue
   - código 2: sessão expirada. Pare e oriente o login
   - código 3: nenhum requerimento lido. Não envie nada. Acione o agente `operador-gerid` para diagnosticar (telas mudaram ou seletor)
   - erro de PIN, certificado ou Chrome: acione `operador-gerid` com o trecho do log

3. **Resumo.** Leia o `saida/resumo_AAAA-MM-DD.md` de hoje (ou o mais recente, se hoje não existir). Mostre, sem CPF e com primeiro nome apenas:
   - contagem por categoria (exigência, em análise, concedido, indeferido, cancelado, concluído)
   - mudanças de status, novos e sumidos
   - bloco URGENTE, se houver

4. **Controladoria.** Acione o agente `controladoria-prazos-inss` com o CSV de hoje para: prazos de exigência, recursos a avaliar (com marca [CONFERIR]), requerimentos parados e a pauta do dia. Peça que salve a pauta em `saida/pauta_AAAA-MM-DD.md`.

5. **Pendências de exigência.** Para cada exigência urgente (até 5 dias ou vencida), diga à advogada que o `analista-exigencias-inss` pode preparar checklist e mensagem ao cliente. Só acione se ela confirmar.

6. **Fechamento.** Responda curto: resultado do diário, contagens, urgentes, pauta do dia, o que depende da advogada. Sem CPF, NB ou nomes completos. Sem emoji.

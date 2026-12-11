# Falhas e soluções (GERID diário)

Consulta rápida para quem opera a rotina. Cada linha tem o sinal que aparece, a causa provável e o que fazer.
Quando a solução pedir mexer no certificado, no token ou na configuração, avisar o responsável técnico se não
for a própria pessoa que está operando.

**Antes de tudo:** nunca insistir com o PIN do token. Nunca rodar o login em loop. Nunca enviar lote manual
para o sistema para "consertar" a rotina.

## Tabela

| Problema | Sinal (como aparece) | Causa provável | Solução | Quem resolve |
|---|---|---|---|---|
| **Token não espetado** | `SESSAO_EXPIRADA.txt` com motivo de certificado ou janela do token não aberta. Chrome não lista o certificado | Token A3 retirado da porta USB ou da leitora | Espetar o token no PC onde a rotina roda e rodar `python -m gerid login` (navegador visível) | Operador |
| **PIN errado** | Motivo "PIN" no `SESSAO_EXPIRADA.txt`. A janela do driver pede o PIN de novo | PIN guardado no Gerenciador de Credenciais está desatualizado (troca de PIN, digitação) | Rodar `python -m gerid pin` uma vez, com o PIN correto. **Não tentar várias vezes.** | Advogada responsável |
| **PIN bloqueado** | O driver do token avisa que o token está bloqueado. O login falha sempre, mesmo com o PIN certo | O token bloqueia depois de um número limitado de tentativas erradas [CONFERIR número no manual do fabricante] | Não tentar mais. Desbloquear com o PUK ou com a certificadora, conforme o manual [CONFERIR]. Se o desbloqueio não for possível, pedir novo certificado à certificadora | Advogada responsável, com a certificadora |
| **Certificado vencido** | Chrome não lista o certificado, ou o login gov.br rejeita o certificado. Data de validade passada | Validade do certificado A3 terminou | Verificar a validade no Windows (Certificados do usuário). Renovar ou emitir novo com a certificadora [CONFERIR prazo e procedimento]. Depois, rodar `configurar_certificado.ps1` para apontar o novo certificado | Advogada responsável |
| **Chrome atualizou** | Login abre o gov.br mas não escolhe o certificado, ou a janela do token não aparece | Atualização do Chrome mudou o comportamento da política de seleção de certificado | Abrir `chrome://policy` e conferir se a política do certificado está aplicada. Se não estiver, rodar `configurar_certificado.ps1` de novo e depois `python -m gerid login` | Operador |
| **Política sumiu** | Mesmo sintoma do Chrome atualizado. Em `chrome://policy` a política do certificado não aparece | Política removida (reinstalação do Chrome, perfil novo, atualização de política) | Rodar `configurar_certificado.ps1` de novo, com o usuário Windows correto. Se pedir permissão de administrador, [CONFERIR com o responsável técnico] | Operador, com apoio técnico |
| **Telas do INSS mudaram** | Lista vazia, número de requerimentos caindo a zero, erro de coluna não encontrada, resumo com `"completo": false`, ou contagem muito diferente do dia anterior | O GERID mudou o layout, os nomes das colunas ou a paginação | **Não enviar lote manual.** Rodar `python -m gerid consultar --ver` para ver o que foi lido. Com a advogada, rodar `python -m gerid mapear` e ajustar `telas.local.json` (nunca o `telas.json` padrão). Ver `docs/MAPA_TELAS.md` | Operador, com a advogada e apoio técnico |
| **Sistema do escritório fora do ar** | Robô lê o INSS normalmente, mas o envio ao sistema falha. Aparece `saida/lote_PENDENTE_*.json` | Servidor do sistema (`SISTEMA_URL`) indisponível, token (`SISTEMA_TOKEN`) inválido ou rede caiu | Confirmar se o sistema abre no navegador. Esperar e rodar `python -m gerid reenviar`. Se o token estiver inválido, avisar o responsável técnico | Operador; responsável técnico se o token mudou |
| **Lote pendente** | Arquivo `saida/lote_PENDENTE_*.json` que não sumiu depois de dias | O reenvio ainda não foi feito, ou falhou de novo | Rodar `python -m gerid reenviar`. Conferir no sistema se o protocolo apareceu. Se o reenvio falhar, guardar o arquivo (não apagar) e avisar o responsável técnico | Operador |
| **PC desligado** | Não há resumo das 07:00 ou das 13:00 em `saida/`. Sem registro no log do dia | PC estava desligado, em suspensão ou sem usuário logado no horário | Ligar o PC, logar o usuário e rodar `python -m gerid diario --ver` para recuperar a leitura. Tratar urgentes manualmente no GERID enquanto isso. [CONFERIR se o Agendador executa tarefas perdidas ao ligar] | Operador |
| **Sessão expirada (gov.br)** | `SESSAO_EXPIRADA.txt` com motivo de sessão. Nada foi apagado nem enviado | Sessão do gov.br caiu | Rodar `python -m gerid login` e aguardar. O arquivo some na próxima rotina bem-sucedida | Operador |
| **Rotina abortou sem envio** | Log com "nenhum requerimento lido". O sistema não recebeu o lote do dia | Login entrou mas a lista veio vazia, ou a tela mudou | Tratar como "telas mudaram" (linha acima). Nunca enviar lote vazio | Operador |

## Notas

- **Limite de tentativas do PIN:** o número exato depende do token e do driver [CONFERIR no manual]. Por isso a
  primeira regra é não errar o PIN de propósito nem testar.
- **PUK:** guardado pela certificadora ou pelo escritório, nunca no repositório, nunca em mensagem. [CONFERIR onde
  o escritório guarda com segurança.]
- **Sem dados reais aqui:** este documento não tem nome, CPF, protocolo ou PIN. Se for preciso exemplificar um
  erro, usar dados fictícios, como faz o comando `demo`.
- **Log:** `logs/gerid_AAAA-MM.log` é o primeiro lugar para olhar. Ao pedir ajuda técnica, mandar o trecho do log
  com os dados pessoais apagados, nunca o arquivo inteiro.

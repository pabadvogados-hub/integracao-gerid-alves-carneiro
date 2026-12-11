# GERID INSS - Alves Carneiro Advocacia (Dra. Fabiana)

## O que e

Robo que le **todo dia** os requerimentos do escritorio no GERID / Portal de Atendimento do INSS
(acesso das entidades com Acordo de Cooperacao Tecnica), baixa comunicacoes e documentos para a pasta
do cliente, gera o resumo do dia e envia o lote ao sistema do escritorio (`SISTEMA_URL`).

Escritorio: previdenciario, forte em rural, tambem geral (aposentadorias, BPC, salario-maternidade,
auxilio por incapacidade, etc.). Quem opera: Dra. Fabiana e equipe.

Este repositorio e **publico**. Leia o `README.md` para a visao completa e `docs/MAPA_TELAS.md` para a
sessao de mapeamento das telas.

## Regra de ouro

**A IA nunca protocola, anexa, envia, confirma ou cumpre exigencia.** Ela le, organiza, calcula prazo,
prepara rascunhos e avisa. Quem cumpre e a advogada/equipe, no GERID, com o certificado dela.
A trava anti-protocolo (`gerid/navegador.py`) bloqueia POST/PUT/PATCH/DELETE fora de
`seguranca.posts_de_consulta` e recusa clicar em textos como "Cumprir exigencia", "Enviar", "Protocolar",
"Anexar", "Confirmar". Nunca enfraquecer a trava, nem remover textos da lista, para "fazer o robo funcionar".

## Comandos

Rodar sempre na raiz do repo, com o token A3 espetado no PC do escritorio (Windows, usuario logado).

| Comando | Para que |
|---|---|
| `python -m gerid pin` | guarda o PIN do token A3 no Gerenciador de Credenciais do Windows |
| `python -m gerid login` | testa o login com o A3 (navegador visivel) e salva a sessao em `.sessao/` |
| `python -m gerid mapear` | sessao com a advogada: o robo aprende as telas e grava `saida/mapa_*.md` |
| `python -m gerid consultar [--ver]` | so le e gera resumo e planilha. NAO baixa documentos, NAO envia ao sistema |
| `python -m gerid diario [--ver] [--sem-docs]` | rotina completa: le, baixa documentos, gera resumo, envia ao sistema |
| `python -m gerid reenviar` | reenvia lotes `saida/lote_PENDENTE_*.json` que o sistema nao recebeu |
| `python -m gerid demo` | resumo com dados ficticios (sem INSS). Usar para mostrar o formato |

Testes: `python -m pytest -q`. Instalacao: `pip install -r requirements.txt`.
Agendamento: `powershell -File agendar_diario.ps1` (07:00 e 13:00, seg-sab). `rodar_diario.bat` e o
disparo usado pelo Agendador.

Configuracao: `.env` (a partir de `.env.example`) e `gerid/telas.json` (padrao, versionado) sobrescrito por
`telas.local.json` (ajustes do escritorio, fora do git). `configurar_certificado.ps1` escolhe o certificado.

## Onde ficam as saidas

- `saida/resumo_AAAA-MM-DD.md`: resumo do dia, urgentes primeiro
- `saida/requerimentos_AAAA-MM-DD.csv`: planilha (separador `;`) com protocolo, requerente, CPF, servico,
  status, categoria, datas, prazo, se o prazo e estimado, dias restantes, unidade
- `saida/lote_AAAA-MM-DD.json` ou `saida/lote_PENDENTE_*.json`: lote enviado / aguardando reenvio
- `saida/mapa_*.md` e `.json`: mapa de telas do `mapear` (ja mascarado)
- `saida/SESSAO_EXPIRADA.txt`: aviso de sessao caida (ver abaixo)
- `PASTA_CLIENTES/NOME/INSS/PROTOCOLO/`: documentos baixados (pasta do cliente no Drive sincronizado;
  se `PASTA_CLIENTES` estiver vazio, cai em `saida/clientes/`)
- `logs/gerid_AAAA-MM.log`: log mensal da rotina
- `.dados/gerid.db`: banco local de leituras anteriores (comparacao de mudancas)
- `.sessao/storage_state.json`: sessao do navegador (cookies). Segredo

## SESSAO_EXPIRADA.txt

Aparece em `saida/` quando o robo nao consegue entrar (sessao gov.br caiu, PIN errado, janela do token
nao abriu, certificado nao encontrado). Nesse caso **nada foi apagado e nada foi enviado vazio**.
Passos:
1. Ler o motivo gravado no arquivo.
2. Confirmar que o token A3 esta espetado e o usuario Windows logado.
3. Se for PIN: `python -m gerid pin` de novo.
4. `python -m gerid login` (navegador visivel). Se o login funcionar, o arquivo e apagado na proxima rotina.
5. Se persistir, rodar `python -m gerid login` e mandar o print ao suporte. Nao tentar contornar o gov.br.

## Contrato com o sistema

`POST SISTEMA_URL` com `origem`, `lido_em`, `completo`, `requerimentos[]`, `mudancas[]`, `novos[]`,
`sumiram[]`. O sistema faz upsert por protocolo. Se `SISTEMA_URL` estiver vazio, o lote so e gravado em
`saida/`. Nunca enviar lote vazio: `diario` aborta quando nenhum requerimento e lido.

## LGPD (repo publico)

- **Nunca** commitar: `.env`, `.sessao/`, `.dados/`, `saida/` (exceto `.gitkeep`), `telas.local.json`,
  `logs/`, PDFs, planilhas, cookies, certificados, tokens, dados de cliente.
- **Nunca** colar CPF, NB, nome de cliente, numero de protocolo real, token ou sessao em issue, PR,
  mensagem ou servico externo. Para exemplos, usar dados ficticios (como o `demo`).
- O `mapear` mascara CPF, numeros, datas e e-mails antes de salvar. Os CSV e resumos de `saida/` **nao**
  sao mascarados (tem CPF real): tratar como dado sensivel.
- Antes de cada commit, rodar o agente `auditor-lgpd-repo` e `git status`. Commit e push so quando a
  advogada pedir.

## Agentes e comandos do projeto

- `/gerid-dia`: roda a rotina diaria, le o resumo e aciona a controladoria
- `/gerid-mapear`: guia a sessao de mapeamento com a Dra. Fabiana
- `operador-gerid`: roda as rotinas, interpreta logs e erros, ajusta `telas.local.json` a partir de `saida/mapa_*.md`
- `analista-exigencias-inss`: le a exigencia e prepara checklist, mensagem ao cliente e minuta de cumprimento (revisao humana)
- `controladoria-prazos-inss`: prazos de exigencia, recurso administrativo, requerimentos parados, pauta do dia
- `auditor-lgpd-repo`: varre o diff antes de commit e bloqueia dados pessoais ou segredos

## Cuidados com o INSS

- Prazos: calcular com o prazo da tela. Quando a tela nao mostra, o robo estima pela ultima movimentacao
  (`prazo_estimado`). Estimativa nao e prazo fatal: confirmar no GERID.
- Recurso administrativo: 30 dias da ciencia da decisao (art. 305 do Decreto 3.048/99). Marcar `[CONFERIR]`.
- Nunca inventar jurisprudencia, numero de tema, sumula ou artigo. Em duvida, `[CONFERIR]`.

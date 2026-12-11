# Instalacao do robo GERID (INSS)

Guia para implantar o robo no PC do escritorio, onde o **token A3 fica espetado**.
Quem executa e um tecnico no cliente. Os passos devem ser feitos nesta ordem.

## Antes de comecar

- PC com Windows, ligado e com o **usuario da advogada logado** (o robo precisa da area de trabalho)
- **Token A3 da advogada** e o PIN dele
- Acesso a internet
- Acesso ao GERID (endereco do Portal de Atendimento usado pela advogada)
- A pasta do projeto `ALVES_CARNEIRO_GERID` no computador

Abra o **Prompt de Comando** ou o **PowerShell** dentro da pasta do projeto para os comandos abaixo
(na barra de endereco do Explorador, digite `cmd` e tecle Enter).

## 1. Driver do token

Instale o driver do fabricante do token (SafeNet, GD Starsign, Watchdata, SafeSign ou o que a
certificadora entregou). Espete o token e confira:

1. Tecle `Win + R`, digite `certmgr.msc` e Enter
2. Em **Pessoal > Certificados**, o certificado da advogada aparece, com a validade correta

Se o certificado nao aparece, o robo tambem nao vai achar. Resolva isso antes de seguir.

## 2. Google Chrome

Instale o Google Chrome em `google.com/chrome`. O robo usa o **Chrome**, nao o Edge.

## 3. Python 3.10 ou mais novo

1. Baixe em `python.org/downloads`
2. Na primeira tela do instalador, marque **Add python.exe to PATH**
3. Confira em um Prompt de Comando novo: `python --version`

## 4. Instalar o robo (instalar.bat)

De dois cliques em **`instalar.bat`**. Ele:

- instala as dependencias (`requirements.txt`)
- cria o arquivo `.env` a partir do `.env.example`, se ainda nao existir
- roda `verificar.py` no final

Depois, abra o **`.env`** no Bloco de Notas e preencha:

- `GERID_URL` (endereco do GERID, confirmado com a advogada)
- `PASTA_CLIENTES` (pasta dos clientes no Drive sincronizado)
- `SISTEMA_URL` e `SISTEMA_TOKEN` (se o envio ao sistema do escritorio for usado)

Nao preencha o PIN no `.env`. O PIN nunca vai para arquivo.

## 5. Configurar o certificado no Chrome

Com o **token espetado**, no Prompt de Comando da pasta do projeto:

```bat
powershell -ExecutionPolicy Bypass -File configurar_certificado.ps1
```

Escolha o numero do certificado **da advogada** na lista (o que vence mais tarde e foi emitido
pela ICP-Brasil). O script grava a regra que faz o Chrome escolher esse certificado sozinho no gov.br.

Confira: abra o Chrome, digite `chrome://policy` na barra de endereco e clique em **Recarregar politicas**.
A regra para `acesso.gov.br` deve aparecer.

## 6. Guardar o PIN do token

```bat
python -m gerid pin
```

Digite o PIN. Ele **nao aparece na tela**. Fica guardado no Gerenciador de Credenciais do Windows,
nunca em arquivo.

## 7. Testar o login

```bat
python -m gerid login
```

Abre o navegador (com a janela fora da tela). O robo clica em "Seu certificado digital", o Chrome
escolhe o certificado e o robo digita o PIN sozinho. Ao terminar, a sessao fica salva.

Se der erro, o motivo fica em `saida\SESSAO_EXPIRADA.txt`. As causas mais comuns estao na secao
**Problemas comuns**, no fim deste guia.

## 8. Mapear as telas com a advogada

```bat
python -m gerid mapear
```

Este passo precisa da **advogada sentada ao lado**, porque o robo aprende as telas do GERID
navegando junto. Os dados sao mascarados antes de salvar (CPF, numeros, datas e e-mails).
Nada e enviado ao sistema. Detalhes em `docs\MAPA_TELAS.md`.

## 9. Primeira leitura assistida

```bat
python -m gerid consultar --ver
```

Lê os requerimentos e **nao envia nada ao sistema**. O resumo sai em `saida\`. Confira com a
advogada se os protocolos, status e prazos batem com o que ela ve no GERID.

Quando estiver tudo certo, a rotina completa assistida fica assim (opcional):

```bat
python -m gerid diario --ver
```

## 10. Agendar a rotina diaria

```bat
powershell -ExecutionPolicy Bypass -File agendar_diario.ps1
```

Cria a tarefa **GERID diario** no Agendador do Windows: **07:00 e 13:00, de segunda a sabado**.

Lembre a advogada: para a tarefa rodar, o **PC precisa estar ligado, com o usuario logado e o token
espetado**.

## 11. Verificar tudo

```bat
python verificar.py
```

A saida deve terminar com **PRONTO**. Se aparecer **PENDENCIAS**, cada item diz o que fazer.
Avisos (linhas AVISO) nao impedem o funcionamento, mas merecem conferencia.

---

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| `verificar.py` diz que o certificado nao aparece | Espete o token, confira o driver e o `certmgr.msc` (passo 1) |
| Chrome nao escolhe o certificado certo | Rode de novo `configurar_certificado.ps1` com o certificado correto e recarregue as politicas em `chrome://policy` |
| "PIN do token nao cadastrado" | `python -m gerid pin` |
| PIN recusado ou janela do PIN nao aparece | Confira o PIN com a advogada (cuidado: o token pode bloquear apos varias tentativas). Confira se o token esta espetado e se o usuario esta logado |
| `SESSAO_EXPIRADA.txt` aparece | Rode `python -m gerid login`. A sessao do gov.br expira com o tempo |
| "Sistema do escritorio" nao alcancado | Confira a internet e o `SISTEMA_URL` no `.env`. As leituras continuam salvas e sao reenviadas com `python -m gerid reenviar` |
| Certificado vence em menos de 30 dias | A advogada precisa renovar o certificado A3 |

## Seguranca

- O `.env`, a sessao, o `.sessao\`, `.dados\` e `telas.local.json` **nunca** vao para o Git
- Nao envie dados de clientes por e-mail ou WhatsApp como parte da instalacao
- Este repositorio e publico: confira `git status` antes de qualquer commit

# Integração GERID (INSS): Alves Carneiro Advocacia

Robô que lê **todo dia** os requerimentos do escritório no ambiente do INSS acessado via **GERID / Portal de
Atendimento** (o acesso das entidades com Acordo de Cooperação Técnica) e **atualiza o sistema do escritório**.
Ele também baixa as comunicações e os documentos para a pasta do cliente e gera o resumo do dia.

> **Regra de ouro:** a IA **não protocola** nada. Ela lê, organiza e avisa.
> Cumprir exigência, anexar e enviar continuam sendo feitos por uma pessoa do escritório. Uma trava no código impede o robô de fazer isso (veja abaixo).

## O que acontece todo dia (`python -m gerid diario`)

1. Abre o GERID e, se a sessão tiver caído, **entra sozinho com o certificado A3**
2. Lê **todos** os requerimentos: protocolo, requerente, serviço, status, datas e prazo
3. Classifica cada um: exigência, em análise, concedido, indeferido, cancelado ou concluído
4. Calcula o prazo da exigência. Usa o prazo da tela e, quando ele não aparece, estima 30 dias da última movimentação, com a marca "estimado"
5. Compara com a leitura anterior e separa o que **mudou de status**, os **novos** e os que **sumiram**
6. Baixa os documentos dos requerimentos em exigência ou decididos para `PASTA_CLIENTES/NOME/INSS/PROTOCOLO/`
7. Gera `saida/resumo_AAAA-MM-DD.md` (com urgentes primeiro) e `saida/requerimentos_AAAA-MM-DD.csv`
8. **Envia o lote ao sistema** (`SISTEMA_URL`). O sistema faz upsert por protocolo. Se o envio falhar, o lote fica guardado e é reenviado com `python -m gerid reenviar`

Se a sessão do gov.br expirar, nada é apagado nem enviado vazio. O robô cria `saida/SESSAO_EXPIRADA.txt`, e basta rodar `python -m gerid login` de novo.

## Login com certificado A3

O robô entra **sozinho** no gov.br com o certificado A3 da advogada, sem código no celular:
1. Clica em "Seu certificado digital" no gov.br
2. O Chrome escolhe o certificado certo (política criada por `configurar_certificado.ps1`)
3. Quando o driver do token abre a janela do PIN, o robô digita o PIN, que fica guardado no Gerenciador de Credenciais do Windows

Requisitos: rodar no **PC onde o token fica espetado**, com o driver do token e o Google Chrome instalados e o usuário do Windows logado.
A janela do navegador abre fora da tela. Se algo falhar, o robô grava `saida/SESSAO_EXPIRADA.txt` com o motivo.

## Implantação (uma vez, no PC do escritório, com o token espetado)

```bash
pip install -r requirements.txt
copy .env.example .env           # preencher GERID_URL, PASTA_CLIENTES, SISTEMA_URL/TOKEN
python -m gerid demo             # vê o resumo com dados de exemplo (sem INSS)
powershell -ExecutionPolicy Bypass -File configurar_certificado.ps1   # escolhe o certificado da advogada
python -m gerid pin              # guarda o PIN do token (Gerenciador de Credenciais do Windows)
python -m gerid login            # testa o login com o A3 (navegador visível) e salva a sessão
python -m gerid mapear           # sessão com a advogada: o robô aprende as telas (ver docs/MAPA_TELAS.md)
python -m gerid consultar --ver  # primeira leitura assistida (sem enviar ao sistema)
python -m gerid diario --ver     # rotina completa assistida
powershell -File agendar_diario.ps1   # agenda 07:00 e 13:00, seg-sáb
```

## Como o robô lê as telas

O GERID não tem API pública. Existem duas estratégias, escolhidas em `gerid/telas.json`:
- **tabela** (padrão): lê a tabela da tela e encontra as colunas pelo nome ("Protocolo", "Serviço", "Situação"...), seguindo a paginação
- **api**: usa a mesma API interna que a tela chama (descoberta pelo `mapear`). É mais estável quando existe

Os ajustes do escritório ficam em `telas.local.json`, que fica fora do git e sobrescreve o padrão.

## Trava anti-protocolo

- Bloqueia no navegador **toda** requisição POST/PUT/PATCH/DELETE ao INSS, exceto as buscas listadas em `seguranca.posts_de_consulta`
- Recusa clicar em qualquer botão com "Cumprir exigência", "Enviar", "Protocolar", "Anexar", "Confirmar" etc.
- Testada em `tests/` (`python -m pytest -q`)

## Contrato com o sistema (POST em `SISTEMA_URL`)

```json
{"origem": "gerid", "lido_em": "2026-12-11T07:00:00", "completo": true,
 "requerimentos": [{"protocolo": "...", "requerente": "...", "cpf": "...", "servico": "...", "status": "...",
   "categoria": "exigencia", "data_entrada": "...", "ultima_atualizacao": "...", "prazo": "DD/MM/AAAA",
   "prazo_estimado": false, "unidade": "...", "documentos": ["carta.pdf"]}],
 "mudancas": [{"protocolo": "...", "de": "Em análise", "para": "Exigência"}],
 "novos": ["..."], "sumiram": ["..."]}
```

## Segurança e LGPD

Este repositório é **público**. Por isso:
- **Nunca** subir `.env`, sessões, cookies, certificados, `telas.local.json` ou `.dados/`
- **Nunca** subir dados de clientes. O `mapear` mascara CPF, números, datas e e-mails antes de salvar
- Tudo isso já está no `.gitignore`. Confira com `git status` antes de cada commit

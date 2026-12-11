---
description: Guia a sessao de mapeamento do GERID com a Dra. Fabiana para o robo aprender as telas
---

Guie a sessão de mapeamento das telas do GERID com a Dra. Fabiana (cerca de 30 minutos). O roteiro completo está em `docs/MAPA_TELAS.md`. Você conduz o passo a passo; quem clica e faz login é ela, no computador dela com o token A3.

**Regra:** nesta sessão ninguém clica em "Cumprir exigência", "Enviar", "Anexar" ou "Confirmar". Só se navega e se olha onde os botões ficam. O `mapear` não envia nada.

## Antes de começar

1. Confirme com a Dra. Fabiana: token A3 espetado, Chrome instalado, usuário Windows logado e um requerimento de teste visível no GERID dela.
2. Confirme que `.env` existe com `GERID_URL` e `LOGIN_MODO=certificado`. Não mostre os valores de token.
3. Se houver dúvida sobre o certificado, rode antes `powershell -ExecutionPolicy Bypass -File configurar_certificado.ps1`.

## Roteiro

1. `python -m gerid login`: ela entra com o gov.br e o certificado. Confirme que `.sessao/` foi criado.
2. `python -m gerid mapear`: o terminal pede ENTER a cada tela. Para cada tela, peça que ela vá até:
   - [ ] Tela de entrada, depois do login
   - [ ] Lista de requerimentos/tarefas do escritório (com filtro "todos", se houver)
   - [ ] Página 2 da lista (para o robô aprender a paginação)
   - [ ] Um requerimento **em exigência** (texto e prazo)
   - [ ] A aba ou área de **documentos e comunicações** desse requerimento
   - [ ] Só mostrar onde fica o "Cumprir exigência". **Não clicar**
   Quando terminar, ela digita `fim`.
3. Abra o `saida/mapa_*.md` mais recente (já vem com CPF e números mascarados) e pergunte à Dra. Fabiana o que está certo.
4. Monte o `telas.local.json` (fora do git) só com o que for diferente do padrão, por exemplo:
   ```json
   {
     "lista": {"url": "https://.../tarefas"},
     "colunas": {"protocolo": ["Nº da Tarefa"]}
   }
   ```
   Campos possíveis: `lista.url`, `colunas`, `estrategia` ("api" se o mapa mostrar API JSON, com `api.url`, `api.caminho_lista`, `campos_api`), `seguranca.posts_de_consulta` (só buscas de leitura confirmadas), `documentos.url_detalhe` (com `{protocolo}`).
5. Rode `python -m gerid consultar --ver` (não baixa nem envia) e confira com ela o CSV gerado em `saida/`.
6. Só depois de conferido, a rotina diária pode ser agendada (`powershell -File agendar_diario.ps1`).

## Ao final

Resuma em poucos itens: telas mapeadas, o que foi ajustado em `telas.local.json`, o que ficou pendente e o resultado do `consultar --ver`. Não cole no chat CPF, NB, nomes de clientes ou protocolos reais. Lembre que `saida/` e `telas.local.json` não vão para o git (ver `CLAUDE.md`).

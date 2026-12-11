# LGPD: tratamento de dados da rotina GERID

Este documento descreve como a rotina GERID trata dados pessoais e de saúde de clientes do escritório, à luz da
Lei 13.709/2018 (LGPD). Não substitui a política de privacidade do escritório nem a orientação do encarregado
de dados (DPO), que deve revisar este texto [CONFERIR nome e contato do encarregado].

## 1. Dados tratados

Pela leitura do GERID e pelos documentos baixados, a rotina pode tratar:

- **Identificação:** nome, CPF, número de benefício (NB) ou protocolo, data de nascimento [CONFERIR quais aparecem
  na tela]
- **Dados do requerimento:** serviço, situação, datas, prazo, unidade do INSS, motivo de exigência ou indeferimento
- **Documentos do cliente:** os anexos baixados das exigências e comunicações (podem incluir laudos, atestados,
  CID, prontuários, comprovantes de renda, CadÚnico, documentos pessoais)
- **Dados de contato:** só os que o escritório já tem no próprio cadastro, para pedir documentos (telefone, e-mail)

**Dado sensível:** laudos e atestados trazem dados de saúde (art. 5º, II, LGPD). Exigem cuidado redobrado.

## 2. Finalidade e base legal

| Tratamento | Finalidade | Base legal (rascunho, [CONFERIR] com o DPO) |
|---|---|---|
| Leitura diária dos requerimentos | Acompanhar prazos e situação do cliente no INSS | Execução de contrato de prestação de serviços (art. 7º, V) e exercício regular de direitos (art. 7º, VI) |
| Download de documentos para a pasta do cliente | Instruir exigência, recurso ou ação | Exercício regular de direitos (art. 7º, VI) e execução de contrato (art. 7º, V) |
| Tratamento de dados de saúde (laudos, CID) | Comprovar a condição de saúde no requerimento ou na ação | Exercício regular de direitos, inclusive em processo (art. 11, II, "d") [CONFERIR] |
| Envio do lote ao sistema do escritório | Manter o sistema atualizado com o que está no INSS | Mesma base da leitura diária |
| Logs e banco local | Comparar leituras e registrar falhas | Mesma base da leitura diária |

O tratamento não tem finalidade de marketing, perfil, venda ou compartilhamento com terceiros fora da execução
do serviço contratado.

## 3. Princípios aplicados

- **Finalidade:** só o que serve ao requerimento do cliente.
- **Necessidade:** a rotina lê a lista e baixa documentos apenas dos requerimentos em exigência ou decididos,
  não de todo o histórico do cliente.
- **Minimização:** o `mapear` mascara CPF, números, datas e e-mails antes de salvar mapas de tela. Os mapas são
  para desenvolvimento, não para uso cotidiano.
- **Segurança:** acesso restrito ao PC do escritório, ao usuário Windows logado e ao certificado da advogada.
- **Transparência:** o cliente deve saber que o escritório acompanha o requerimento no INSS. Texto de
  informação ao cliente [CONFERIR se já consta no contrato].

## 4. Onde ficam os dados

| Local | O que tem | Observação |
|---|---|---|
| `PASTA_CLIENTES/NOME/INSS/PROTOCOLO/` | Documentos baixados do INSS | Pasta sincronizada com o Drive. Acesso só da equipe autorizada [CONFERIR permissões no Drive] |
| `saida/resumo_AAAA-MM-DD.md` | Resumo do dia, com nomes e protocolos | Dado sensível, arquivo local |
| `saida/requerimentos_AAAA-MM-DD.csv` | Planilha com CPF, nome, protocolo, serviço e prazo | **Não é mascarada.** Tratar como dado sensível |
| `saida/lote_*.json` | Lote enviado ou aguardando reenvio, com os dados do requerimento | Dado sensível |
| `.dados/gerid.db` | Banco local com leituras anteriores (para detectar mudanças) | Dado sensível. Fora do git |
| `.sessao/storage_state.json` | Cookies da sessão do gov.br | Segredo. Fora do git |
| `logs/gerid_AAAA-MM.log` | Registro da rotina, com identificadores | Pode conter protocolo e nome. Fora do git |
| Sistema do escritório (`SISTEMA_URL`) | Cópia do lote (upsert por protocolo) | Acesso com `SISTEMA_TOKEN`. Quem tem o token acessa o sistema [CONFERIR controle de acesso] |
| `.env` | Endereços e token do sistema | Segredo. Fora do git |

## 5. Quem acessa

- **Advogada responsável e equipe autorizada:** acesso completo às pastas dos clientes e aos resumos.
- **Operador da rotina:** acesso ao PC, aos resumos, às pastas e ao sistema.
- **Responsável técnico:** acesso ao código e à configuração, sem necessidade de ver dados de clientes para
  manter a rotina. Se precisar de um log com dados, pedir o trecho mínimo, com os dados apagados.
- **Terceiros:** nenhum. A ferramenta de IA usada no desenvolvimento não deve receber dados de clientes. Ver
  seção 8.

## 6. Retenção

| Dado | Prazo sugerido | Status |
|---|---|---|
| Documentos do cliente na pasta | Enquanto o requerimento ou a ação existir, e pelo prazo de guarda que o escritório adotar | [CONFERIR com o escritório e com o DPO] |
| Resumos e CSV diários | [CONFERIR: sugestão de apagar ou arquivar após X meses] | A definir |
| Lotes PENDENTE já reenviados | Apagar após confirmação de recebimento pelo sistema | A definir |
| Logs mensais | [CONFERIR: sugestão de X meses] | A definir |
| Banco local `.dados/gerid.db` | Enquanto a rotina usar; pode ser apagado se a rotina for desativada | A definir |
| Sessão (`.sessao/`) | Apagar ao desligar a rotina ou trocar de certificado | Regra operacional |

Após o fim da finalidade, o dado deve ser eliminado ou anonimizado, salvo obrigação legal de guarda. Ver a
regra de guarda aplicável à advocacia [CONFERIR].

## 7. Direitos do titular

O cliente pode pedir, a qualquer momento: confirmação do tratamento, acesso, correção, informação sobre
compartilhamento e eliminação quando cabível. Os pedidos devem ser encaminhados ao encarregado de dados
[CONFERIR contato] e respondidos no prazo que a LGPD e a regulamentação indicarem [CONFERIR].

## 8. Repositório público do código

O repositório da rotina é **público**. Por isso:

- Nenhum dado real de cliente, protocolo, CPF, NB, nome de cliente, token, PIN, cookie ou certificado fica no
  repositório. Exemplos usam dados fictícios (comando `demo`).
- `.env`, `.sessao/`, `.dados/`, `saida/` (exceto `.gitkeep`), `telas.local.json`, `logs/`, PDFs e planilhas
  estão no `.gitignore`.
- Antes de cada commit: `git status` e revisão do diff. O agente de auditoria LGPD do projeto deve ser usado
  nesta etapa.
- Nenhum commit ou push é feito sem a autorização da advogada responsável.
- Este documento e os POPs não contêm dados reais. Se alguém colar um caso real em um documento do repositório,
  apagar o trecho e avisar o responsável técnico.

## 9. Uso de ferramentas de IA

- A rotina e os agentes do projeto leem dados de clientes apenas no computador do escritório.
- Os pedidos de ajuda a serviços externos (por exemplo, para revisar um erro) devem usar trechos mínimos e sem
  identificadores. Nunca enviar CPF, NB, protocolo real, nome de cliente, token ou sessão.
- A IA não protocola, não cumpre exigência e não envia nada ao INSS.

## 10. Incidentes

Se houver vazamento, envio errado (documento de um cliente para outro), perda de um PC ou acesso indevido:

1. Conter: parar a rotina, retirar o acesso indevido, preservar as evidências.
2. Avisar a advogada responsável e o encarregado de dados no mesmo dia.
3. Avaliar com o DPO a comunicação aos titulares e à ANPD, conforme o art. 48 da LGPD [CONFERIR prazo e forma].
4. Registrar o incidente, a causa e a correção.

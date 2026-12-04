# Integração GERID (INSS) — Alves Carneiro Advocacia

Automação para o escritório trabalhar no ambiente do INSS acessado via **GERID**
(Gerenciador de Identidade do INSS — acesso das entidades com Acordo de Cooperação Técnica)
direto do Claude Code: consultar requerimentos, acompanhar exigências e baixar documentos,
sem ficar abrindo o sistema na mão.

> **Regra de ouro:** a IA **não protocola** nada sozinha. Ela consulta, organiza e prepara.
> Todo envio ao INSS passa pela revisão e pelo clique final de uma pessoa do escritório.

## Escopo (fase 1)

1. Login no GERID com a conta do advogado (gov.br) — sessão salva localmente, nunca no repositório
2. Listar requerimentos/tarefas do escritório e o status de cada um
3. Detectar **exigências** em aberto e o prazo de cumprimento
4. Baixar comunicações e documentos do requerimento para a pasta do cliente
5. Gerar um resumo do dia (`saida/resumo_AAAA-MM-DD.md`)

Fase 2 (depois de validar a fase 1): montar o pacote de cumprimento de exigência para revisão humana.

## Como funciona

O GERID não tem API pública. A integração usa **navegador automatizado (Playwright)**
rodando na máquina do escritório, com o login feito pela própria advogada na primeira vez
(inclusive 2 fatores do gov.br). Depois disso a sessão fica salva em `.sessao/` (fora do git).

## Estrutura

```
gerid/          # código do robô (login, consultas, downloads)
docs/           # anotações do fluxo das telas do GERID
saida/          # resumos e downloads (fora do git)
.env.example    # modelo das configurações
```

## Instalação

```bash
pip install -r requirements.txt
playwright install chromium
copy .env.example .env      # preencher
python -m gerid.login        # abre o navegador para o primeiro login
python -m gerid.consultar    # lista requerimentos e exigências (em construção)
```

## Segurança e LGPD

Este repositório é **público**. Por isso:
- **Nunca** subir `.env`, senhas, sessões, cookies, certificados ou tokens
- **Nunca** subir dados de clientes (CPF, NB, nº de requerimento, documentos, prints de tela)
- Tudo isso já está no `.gitignore`; confira com `git status` antes de cada commit

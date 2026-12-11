# Receptor do GERID no sistema do escritório

Lado do **sistema** que recebe o lote que o robô (`gerid/sincronizar.py`) envia todo dia.
Não mexe no robô: só o `.env` dele aponta para o sistema.

```
receptor/
  backend/gerid_models.py    tabelas (gerid_requerimentos, gerid_historico, gerid_leituras)
  backend/gerid_router.py    POST /api/gerid/sincronizar  +  GETs (lista, resumo, detalhe)
  frontend/gerid.html        tela simples (HTML + JS, sem build)
  tests/test_receptor.py     testes com SQLite em memória/arquivo temporário
```

## 1. Copiar os arquivos para o sistema

| De (este repo)                    | Para (sistema do escritório)                  |
|-----------------------------------|-----------------------------------------------|
| `receptor/backend/gerid_models.py`  | `SISTEMA/backend/app/gerid_models.py`         |
| `receptor/backend/gerid_router.py`  | `SISTEMA/backend/app/routers/gerid_router.py` |
| `receptor/frontend/gerid.html`      | pasta pública do frontend (ex.: `SISTEMA/frontend/gerid.html`), servida na mesma origem do sistema |

Os imports seguem o padrão do sistema (`..database`, `..deps`, `..gerid_models`).

## 2. Registrar o router

Em `app/main_vps.py`, na lista `MODULOS`, incluir a linha:

```python
    ('gerid_router', 'GERID (INSS)'),
```

Como o `incluir()` importa de `routers/`, o arquivo precisa estar em `routers/gerid_router.py`.
As tabelas são criadas pelo `init_db()` (`create_all`) no start do sistema. Não há migração manual.

## 3. Variáveis de ambiente do sistema

No `.env` do sistema (VPS ou PC do escritório):

```
GERID_SYNC_TOKEN=<token longo, único>     # obrigatório. Sem ele o endpoint recusa tudo (503)
GERID_URGENTE_DIAS=5                      # opcional. Exigências com prazo em até N dias
GERID_ATRASO_HORAS=26                     # opcional. Última leitura OK mais velha que isso = atrasada
```

Gerar o token: `python -c "import secrets; print(secrets.token_urlsafe(32))"`

Reiniciar o serviço do sistema depois de copiar e configurar.

## 4. Apontar o robô para o sistema

No `.env` do robô (`ALVES_CARNEIRO_GERID/.env`):

```
SISTEMA_URL=https://<sistema>/api/gerid/sincronizar
SISTEMA_TOKEN=<o MESMO valor de GERID_SYNC_TOKEN>
```

Se o envio falhar, o lote fica em `saida/lote_PENDENTE_*.json` e sai com
`python -m gerid reenviar`.

## 5. Conferir

1. `POST` manual com o token errado deve dar 401.
2. Rodar `python -m gerid diario --ver` no PC do escritório. A mensagem deve mostrar "Sistema recebeu N requerimento(s) (HTTP 200)".
3. Abrir `https://<sistema>/gerid.html` no navegador onde a advogada já está logada no sistema. A tela lê o token do localStorage (`esc_token`).

## 6. Testes

```
python -m pytest receptor/tests -q
```

Precisa de `fastapi`, `SQLAlchemy[asyncio]`, `aiosqlite`, `httpx` e `pytest` (todos já estão no
`requirements.txt` do sistema, exceto `httpx` e `pytest`, que são só de teste).
Os testes copiam os dois arquivos reais do receptor para um pacote temporário e usam dados fictícios.

## Regras que o receptor garante

- **Upsert por protocolo.** Reenviar o mesmo lote não duplica nem altera nada (idempotente).
- **Histórico só com mudança real de status** (`de` -> `para`), com a data da leitura do robô.
- **Sumidos:** protocolo que saiu do lote completo, ou listado em `sumiram`, recebe `sumiu_em`. Nunca é apagado. Se voltar, `sumiu_em` é limpo.
- **Lote vazio não apaga nada** e não marca sumidos. Fica registrado como tentativa (`ok=false`).
- **Token do robô** (Bearer, comparação em tempo constante) é separado do login da tela. O token do robô não abre as rotas GET.
- **Repo público:** nenhum dado real neste receptor. Os exemplos dos testes são fictícios.

## Ponto de atenção

O robô roda de segunda a sábado (07:00 e 13:00). Com o limite de 26 horas, a tela pode mostrar
"atrasada" na segunda-feira de manhã, antes da primeira leitura, porque o intervalo do sábado
13:00 até segunda 07:00 passa de 26 horas. Se isso incomodar, aumentar `GERID_ATRASO_HORAS` para 66.

"""Analista de exigencias (INSS). SO LE e PREPARA para revisao humana.

REGRA DE OURO: nada e protocolado nem cumprido aqui.
- ler_texto_exigencia: abre o detalhe do requerimento (GET via navegador.ir) e extrai o texto da exigencia.
- analisar: regras offline (dicionario de documentos previdenciarios) e, se ANTHROPIC_API_KEY existir,
  refina com Claude. A IA recebe so o texto mascarado, sem CPF, nome nem protocolo.
- salvar_pacote: grava ANALISE_EXIGENCIA.md na pasta do cliente.
- processar: roda tudo para os requerimentos em exigencia, com cache por hash em .dados/exigencias.json.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page

from . import config, documentos
from .mascara import mascarar_texto
from .modelos import Requerimento, sem_acento
from .navegador import AcaoProibida, SessaoExpirada, clicar_seguro, ir

log = logging.getLogger("gerid")

ARQ_CACHE = config.PASTA_DADOS / "exigencias.json"
ARQ_ANALISE = "ANALISE_EXIGENCIA.md"
MODELO_PADRAO = "claude-sonnet-5-5"

# Padroes da leitura da tela. Podem ser sobrescritos em telas.json > "exigencia" (ou telas.local.json).
PADROES_LEITURA = {
    "url_detalhe": "",  # vazio = usa documentos.url_detalhe ({protocolo} e substituido)
    "botoes_expandir": ["Ver exigência", "Ver exigencia", "Ver detalhes da exigência", "Ver detalhes da exigencia"],
    "aguardar_seletor": "",
    "seletor_bloco": "",  # vazio = texto da pagina inteira
    "palavras_chave": ["exigência", "exigencia", "comunicação de exigência", "comunicacao de exigencia",
                       "documentos necessários", "documentos necessarios", "prazo"],
    "linhas_contexto": 10,
    "max_chars": 6000,
}

# (nome, padrao sem acento, quem providencia, observacao)
DOCUMENTOS = [
    ("Autodeclaração rural", r"autodeclaracao|regime de economia familiar|segurado especial", "cliente",
     "Assinatura do segurado. Conferir se pede homologacao do sindicato/STR."),
    ("CNIS", r"\bcnis\b|cadastro nacional de informacoes", "escritório",
     "Extrato pode ser baixado pelo advogado no Meu INSS. Conferir vinculos e recolhimentos."),
    ("CTPS", r"\bctps\b|carteira de trabalho", "cliente", "Originais e copias das paginas de registro."),
    ("Certidão de nascimento", r"certidao de nascimento", "cliente", ""),
    ("Certidão de casamento ou união estável", r"certidao de casamento|certidao de uniao estavel|declaracao de uniao estavel",
     "cliente", ""),
    ("Certidão de óbito", r"certidao de obito", "cliente", ""),
    ("Comprovante de residência", r"comprovante de residencia|comprovante de endereco", "cliente",
     "Em nome do requerente. Se estiver em nome de terceiro, consultar declaracao de residencia."),
    ("Laudos médicos", r"laudo|atestado medico|relatorio medico|prontuario", "cliente",
     "Laudo recente, assinado e com CRM. Conferir a data."),
    ("PPP / LTCAT", r"\bppp\b|perfil profissiografico|\bltcat\b", "cliente",
     "Obtido com o ex-empregador (RH/SST). Pode exigir o responsavel tecnico."),
    ("Grupo familiar / CadÚnico", r"cadunico|cadastro unico|grupo familiar|composicao familiar", "cliente",
     "Documentos de todos os integrantes do grupo familiar."),
    ("Procuração / termo de representação", r"procuracao|termo de representacao|representante legal", "escritório",
     "Gerar e colher a assinatura do cliente. Conferir os poderes."),
    ("RG e CPF", r"\brg\b|\bcpf\b|documento de identidade|documento oficial", "cliente",
     "Documento com foto, copia legivel."),
    ("Comprovante de renda / IR", r"imposto de renda|comprovante de renda|declaracao de ajuste", "cliente", ""),
    ("Extrato de pagamento do benefício", r"extrato de pagamento|extrato do beneficio|historico de creditos",
     "escritório", "Pode ser consultado pelo advogado no Meu INSS."),
    ("Certidão de tempo de contribuição", r"certidao de tempo de contribuicao|\bctc\b", "cliente",
     "Emitida pelo orgao de origem (ex.: prefeitura, RPPS)."),
    ("Justificação / testemunhas", r"justificacao administrativa|prova testemunhal|declaracao de testemunha|declaracoes de terceiros",
     "cliente", "Testemunhas com documento pessoal e copia."),
]

QUEM_VALIDOS = ("cliente", "escritório")
RISCOS_VALIDOS = ("alto", "medio", "baixo")
PROIBIDAS_MENSAGEM = ("garant", "com certeza", "aprovad", "sem duvida", "certeza de")

PROMPT_SISTEMA = (
    "Voce e apoio juridico previdenciario de um escritorio de advocacia. Voce NAO protocola, NAO cumpre "
    "exigencias e NAO promete resultado. Leia o texto de uma exigencia do INSS (dados pessoais ja foram "
    "removidos) e responda SOMENTE com um objeto JSON com as chaves: resumo (texto curto), documentos_pedidos "
    "(lista de textos), quem_providencia ('cliente' ou 'escritório'), prazo_citado (texto ou vazio), "
    "risco ('alto', 'medio' ou 'baixo'), mensagem_cliente (rascunho de WhatsApp simples, cordial, sem "
    "juridiques, sem prometer resultado e sem nomes), observacoes (texto). Nao invente documentos que o "
    "texto nao pede. Datas e numeros podem aparecer mascarados como <data> ou 999. Nao use markdown."
)


# ---------------------------------------------------------------- leitura da tela

def _cfg(telas: dict) -> dict:
    cfg = dict(PADROES_LEITURA)
    cfg.update({k: v for k, v in (telas.get("exigencia") or {}).items() if not k.startswith("_")})
    return cfg


def _recortar(texto: str, cfg: dict) -> str:
    """Pega as linhas com palavras-chave e algumas linhas de contexto depois delas."""
    linhas = [l.strip() for l in (texto or "").splitlines()]
    linhas = [l for l in linhas if l]
    chaves = [sem_acento(k) for k in cfg["palavras_chave"]]
    ctx = int(cfg.get("linhas_contexto", 10))
    marcadas: set[int] = set()
    for i, linha in enumerate(linhas):
        t = sem_acento(linha)
        if any(k in t for k in chaves):
            marcadas.update(range(max(0, i - 1), min(len(linhas), i + ctx + 1)))
    if not marcadas:
        return ""
    trecho = "\n".join(linhas[i] for i in sorted(marcadas))
    return trecho[: int(cfg.get("max_chars", 6000))]


def ler_texto_exigencia(pagina: Page, r: Requerimento, telas: dict) -> str:
    """Abre o detalhe do requerimento e devolve o texto da exigencia ('' se nao achar).
    So leitura: o unico clique possivel e em botoes de expandir, sempre pelo clicar_seguro."""
    cfg = _cfg(telas)
    padrao = (telas.get("documentos") or {}).get("url_detalhe") or ""
    url = (cfg.get("url_detalhe") or padrao).replace("{protocolo}", r.protocolo) or r.extras.get("link_detalhe")
    if not url:
        log.info("%s: sem endereco de detalhe para ler a exigencia", r.protocolo)
        return ""
    ir(pagina, url)
    if cfg.get("aguardar_seletor"):
        try:
            pagina.wait_for_selector(cfg["aguardar_seletor"], timeout=10000)
        except Exception:
            log.debug("%s: seletor de espera nao apareceu", r.protocolo)

    for botao in cfg.get("botoes_expandir", []):
        alvos = pagina.locator("a, button").filter(has_text=re.compile(re.escape(botao), re.I))
        if alvos.count():
            try:
                clicar_seguro(alvos.first, telas)
                pagina.wait_for_load_state("networkidle", timeout=8000)
            except AcaoProibida as e:
                log.warning("%s: %s", r.protocolo, e)
            except Exception as e:
                log.debug("%s: botao '%s' nao expandiu (%s)", r.protocolo, botao, e)
            break

    if cfg.get("seletor_bloco"):
        bruto = "\n".join(pagina.locator(cfg["seletor_bloco"]).all_inner_texts())
    else:
        bruto = pagina.inner_text("body")
    texto = _recortar(bruto, cfg)
    if not texto:
        log.info("%s: nenhum trecho de exigencia encontrado (conferir telas.json > exigencia)", r.protocolo)
    return texto


# ---------------------------------------------------------------- analise (regras + IA)

def _itens_lista(texto: str) -> list[str]:
    itens = []
    for linha in (texto or "").splitlines():
        m = re.match(r"^\s*(?:[-•*]|\d{1,2}[.)])\s+(.{3,200})$", linha)
        if m:
            itens.append(m.group(1).strip())
    return itens[:15]


def _analisar_regras(texto: str, r: Requerimento) -> dict:
    if not (texto or "").strip():
        return {
            "resumo": "Texto da exigência não foi lido. Abrir o GERID e conferir manualmente.",
            "documentos_pedidos": [],
            "quem_providencia": "escritório",
            "prazo_citado": "",
            "risco": "medio",
            "mensagem_cliente": "",
            "observacoes": "Texto não lido. Rascunho de mensagem não gerado.",
            "fonte": "regras",
        }

    t = sem_acento(texto)
    encontrados = [(nome, quem, obs) for nome, padrao, quem, obs in DOCUMENTOS if re.search(padrao, t)]
    padroes = [p for _, p, _, _ in DOCUMENTOS]
    extras = [i for i in _itens_lista(texto) if not any(re.search(p, sem_acento(i)) for p in padroes)]
    docs_nomes = [nome for nome, _, _ in encontrados] + extras

    if encontrados:
        quem = "cliente" if any(q == "cliente" for _, q, _ in encontrados) else "escritório"
    elif extras:
        quem = "cliente"
    else:
        quem = "escritório"

    m = re.search(r"prazo[^.\n]{0,80}?(\d{2}/\d{2}/\d{4}|\d{1,3}\s*dias?)", texto, re.I)
    prazo_citado = m.group(1).strip() if m else ""

    dias = r.dias_restantes()
    urgente = bool(re.search(r"ultimo prazo|improrrogavel|prazo final|vencid|expirad|perda do direito", t))
    if urgente or (dias is not None and dias <= config.ALERTA_DIAS):
        risco = "alto"
    elif len(docs_nomes) >= 3 or (dias is not None and dias <= 15):
        risco = "medio"
    else:
        risco = "baixo"

    if docs_nomes:
        resumo = f"Exigência com {len(docs_nomes)} item(ns): {', '.join(docs_nomes[:5])}."
    else:
        resumo = "Exigência lida, mas nenhum documento foi identificado pelas regras. Conferir o texto."
    if prazo_citado:
        resumo += f" Prazo citado: {prazo_citado}."

    obs = []
    if r.prazo_estimado:
        obs.append("Prazo estimado (não veio da tela). Conferir no GERID.")
    if not prazo_citado and not r.prazo_calculado:
        obs.append("Prazo não identificado.")
    if extras:
        obs.append("Itens de lista sem correspondência nas regras: conferir.")
    obs += [o for _, _, o in encontrados if o]
    obs.append("Rascunho para revisão humana. Nada foi protocolado.")

    return {
        "resumo": resumo,
        "documentos_pedidos": docs_nomes,
        "quem_providencia": quem,
        "prazo_citado": prazo_citado,
        "risco": risco,
        "mensagem_cliente": _mensagem(quem, docs_nomes, r, prazo_citado),
        "observacoes": " | ".join(obs),
        "fonte": "regras",
    }


def _mensagem(quem: str, docs: list[str], r: Requerimento, prazo: str) -> str:
    if quem == "cliente" and docs:
        lista = "\n".join(f"- {d}" for d in docs[:10])
        if prazo:
            frase = f"Pedimos o envio até {prazo}. "
        elif r.prazo_calculado:
            frase = f"O ideal é enviar até {r.prazo_calculado}. "
        else:
            frase = "Quanto antes conseguir, melhor. "
        return ("Olá! Tudo bem?\n\nEstamos acompanhando o seu pedido no INSS. Para dar andamento, "
                f"precisamos destes documentos:\n{lista}\n\n{frase}"
                "Se tiver alguma dúvida ou dificuldade para conseguir algum deles, é só nos chamar. Obrigado!")
    return ("Olá! Tudo bem?\n\nEstamos cuidando de uma etapa do seu pedido no INSS. "
            "Assim que precisarmos de algo de você, entramos em contato. Obrigado!")


def _anonimizar(texto: str, r: Requerimento) -> str:
    """Tira o que identifica a pessoa antes de mandar para a IA: nome, CPF, protocolo; depois mascara o resto."""
    v = texto or ""
    if r.cpf:
        v = re.sub(re.escape(r.cpf), "<cpf>", v)
    if r.protocolo:
        v = re.sub(re.escape(r.protocolo), "<protocolo>", v)
    partes = {r.requerente.strip()} | {p for p in r.requerente.split() if len(p) >= 4}
    for p in sorted((x for x in partes if x), key=len, reverse=True):
        v = re.sub(re.escape(p), "<nome>", v, flags=re.I)
    return mascarar_texto(v)


def _json_da_resposta(bruto: str) -> dict:
    ini, fim = bruto.find("{"), bruto.rfind("}")
    if ini < 0 or fim <= ini:
        raise ValueError("resposta sem JSON")
    dados = json.loads(bruto[ini:fim + 1])
    if not isinstance(dados, dict):
        raise ValueError("JSON nao e objeto")
    return dados


def _validar_ia(dados: dict, base: dict) -> dict:
    out = dict(base)
    resumo = str(dados.get("resumo") or "").strip()
    if resumo:
        out["resumo"] = resumo[:600]
    docs = dados.get("documentos_pedidos")
    if isinstance(docs, list) and all(isinstance(d, str) for d in docs):
        limpos = [d.strip()[:200] for d in docs if d.strip()][:30]
        if limpos:
            out["documentos_pedidos"] = limpos
    quem = sem_acento(str(dados.get("quem_providencia") or ""))
    if quem.startswith("cliente"):
        out["quem_providencia"] = "cliente"
    elif quem.startswith("escrit"):
        out["quem_providencia"] = "escritório"
    risco = sem_acento(str(dados.get("risco") or ""))
    if risco in RISCOS_VALIDOS and base["risco"] != "alto":  # a regra de prazo urgente nunca e rebaixada pela IA
        out["risco"] = risco
    msg = str(dados.get("mensagem_cliente") or "").strip()
    if msg and not any(p in sem_acento(msg) for p in PROIBIDAS_MENSAGEM):
        out["mensagem_cliente"] = msg
    prazo = str(dados.get("prazo_citado") or "").strip()
    if prazo and not base["prazo_citado"]:
        out["prazo_citado"] = prazo[:60]
    obs = str(dados.get("observacoes") or "").strip()
    if obs:
        out["observacoes"] = f"{base['observacoes']} | IA: {obs[:500]}"
    out["fonte"] = "ia"
    return out


def _refinar_com_ia(texto: str, r: Requerimento, base: dict) -> dict:
    import anthropic  # import tardio: o modulo funciona sem o SDK quando nao ha IA

    cliente = anthropic.Anthropic()
    modelo = os.getenv("EXIGENCIA_MODELO", "").strip() or MODELO_PADRAO
    prompt = (f"Serviço: {mascarar_texto(r.servico) or 'não informado'}\n\n"
              f"Texto da exigência:\n\"\"\"\n{_anonimizar(texto, r)}\n\"\"\"")
    resp = cliente.messages.create(
        model=modelo,
        max_tokens=2000,
        system=PROMPT_SISTEMA,
        messages=[{"role": "user", "content": prompt}],
    )
    bruto = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
    return _validar_ia(_json_da_resposta(bruto), base)


def _ia_disponivel() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY", "").strip())


def analisar(texto: str, r: Requerimento) -> dict:
    """Regras offline; se ANTHROPIC_API_KEY existir, refina com Claude. Se a IA falhar, fica a versao das regras."""
    base = _analisar_regras(texto, r)
    if not (texto or "").strip() or not _ia_disponivel():
        return base
    try:
        return _refinar_com_ia(texto, r, base)
    except Exception as e:  # rede, cota, JSON invalido: nunca derruba a rotina
        log.warning("%s: IA indisponivel, mantendo analise por regras (%s)", r.protocolo, type(e).__name__)
        base["observacoes"] += " | IA não usada (falha na chamada)."
        return base


# ---------------------------------------------------------------- arquivos e lote

def salvar_pacote(r: Requerimento, analise: dict, pasta: Path | None = None) -> Path:
    """Grava ANALISE_EXIGENCIA.md na pasta do cliente. Rascunho para revisao humana."""
    destino = Path(pasta) if pasta else documentos.pasta_do_cliente(r)
    destino.mkdir(parents=True, exist_ok=True)
    docs = analise.get("documentos_pedidos") or []
    linhas = [
        f"# Análise de exigência - protocolo {r.protocolo}",
        "",
        "> RASCUNHO PARA REVISÃO HUMANA. O robô não protocolou nem cumpriu nada.",
        "",
        f"Gerado em: {datetime.now():%d/%m/%Y %H:%M}",
        f"Risco: **{analise.get('risco', '')}**",
        f"Quem providencia: **{analise.get('quem_providencia', '')}**",
        f"Prazo citado: {analise.get('prazo_citado') or 'não identificado'}",
        f"Prazo (sistema): {r.prazo_calculado or 'não identificado'}{' (estimado)' if r.prazo_estimado else ''}",
        f"Fonte da análise: {analise.get('fonte', 'regras')}",
        "",
        "## Resumo",
        analise.get("resumo", ""),
        "",
        "## Documentos pedidos",
        *([f"- {d}" for d in docs] or ["- (nenhum identificado)"]),
        "",
        "## Mensagem ao cliente (rascunho, não enviada)",
        "```",
        analise.get("mensagem_cliente", "") or "(não gerada)",
        "```",
        "",
        "## Observações",
        analise.get("observacoes", ""),
        "",
    ]
    arq = destino / ARQ_ANALISE
    arq.write_text("\n".join(linhas), encoding="utf-8")
    return arq


def _ler_cache() -> dict:
    try:
        return json.loads(ARQ_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _gravar_cache(cache: dict) -> None:
    try:
        ARQ_CACHE.parent.mkdir(parents=True, exist_ok=True)
        ARQ_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        log.warning("nao consegui gravar cache de exigencias (%s)", e)


def processar(pagina: Page, reqs: list[Requerimento], telas: dict) -> dict[str, dict]:
    """Protocolo -> analise, so para requerimentos em exigencia. Nao reanalisa se o texto nao mudou
    (cache por hash em .dados/exigencias.json). Nao grava pacote: use salvar_pacote depois."""
    cache = _ler_cache()
    resultado: dict[str, dict] = {}
    for r in reqs:
        if r.categoria != "exigencia":
            continue
        try:
            texto = ler_texto_exigencia(pagina, r, telas)
        except SessaoExpirada:
            raise
        except Exception as e:
            log.warning("%s: não consegui ler a exigência (%s)", r.protocolo, type(e).__name__)
            continue

        h = hashlib.sha256((texto or "").encode("utf-8")).hexdigest()
        antigo = cache.get(r.protocolo) or {}
        ana_antiga = antigo.get("analise") or {}
        # reaproveita se o texto e igual; se a analise antiga foi so por regras e agora ha IA, refaz
        if antigo.get("hash") == h and ana_antiga and (ana_antiga.get("fonte") == "ia" or not _ia_disponivel()):
            resultado[r.protocolo] = ana_antiga
            continue

        analise = analisar(texto, r)
        resultado[r.protocolo] = analise
        if texto.strip():
            cache[r.protocolo] = {"hash": h, "analise": analise}
    _gravar_cache(cache)
    return resultado

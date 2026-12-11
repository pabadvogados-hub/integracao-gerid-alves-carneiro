"""Comandos:
  python -m gerid pin         guarda o PIN do token A3 no Gerenciador de Credenciais do Windows
  python -m gerid login       testa o login com o certificado A3 (navegador visivel)
  python -m gerid mapear      sessao com a advogada para o robo aprender as telas
  python -m gerid diario      ROTINA DO DIA: le tudo, baixa documentos, gera resumo e atualiza o sistema
  python -m gerid consultar   so le e gera o resumo (sem baixar, sem enviar)
  python -m gerid reenviar    reenvia lotes que o sistema nao recebeu
  python -m gerid demo        roda com dados de exemplo (sem INSS) para ver o resumo
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime

from . import config


def _log() -> None:
    config.garantir_pastas()
    (config.RAIZ / "logs").mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[
        logging.FileHandler(config.RAIZ / "logs" / f"gerid_{datetime.now():%Y-%m}.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout)])


def rodar(baixar_docs: bool, enviar_sistema: bool, headless: bool | None = None) -> int:
    from . import estado, resumo, sincronizar
    from .documentos import baixar
    from .extrator import ler_requerimentos
    from .navegador import SessaoExpirada, abrir

    log = logging.getLogger("gerid")
    telas = config.carregar_telas()
    try:
        with abrir(telas, headless=headless) as (_ctx, pagina):
            reqs = ler_requerimentos(pagina, telas)
            docs: dict[str, list[str]] = {}
            if baixar_docs:
                alvo = [r for r in reqs if r.categoria in ("exigencia", "concedido", "indeferido")]
                for r in alvo:
                    docs[r.protocolo] = [p.name for p in baixar(pagina, r, telas)]
            if getattr(pagina, "bloqueadas", None):
                log.warning("Trava bloqueou %d requisicao(oes) - ver log", len(pagina.bloqueadas))
    except SessaoExpirada as e:
        log.error(str(e))
        aviso = config.PASTA_SAIDA / "SESSAO_EXPIRADA.txt"
        aviso.write_text(f"{datetime.now():%d/%m/%Y %H:%M} - {e}\n", encoding="utf-8")
        return 2

    if not reqs:
        log.error("Nenhum requerimento lido: NAO vou atualizar o sistema com lista vazia. Conferir telas.local.json")
        return 3
    (config.PASTA_SAIDA / "SESSAO_EXPIRADA.txt").unlink(missing_ok=True)
    mudancas = estado.comparar_e_salvar(reqs)
    md, csv = resumo.salvar(reqs, mudancas)
    log.info("Resumo: %s | Planilha: %s", md, csv)
    if enviar_sistema:
        log.info(sincronizar.enviar(sincronizar.montar_lote(reqs, mudancas, docs)))
    return 0


def demo() -> int:
    from datetime import date, timedelta

    from . import resumo
    from .modelos import normalizar
    telas = config.carregar_telas()
    h = date.today()
    f = lambda d: (h - timedelta(days=d)).strftime("%d/%m/%Y")
    brutos = [
        {"protocolo": "100000001", "requerente": "MARIA EXEMPLO", "servico": "Aposentadoria por Idade Rural",
         "status": "Exigência", "ultima_atualizacao": f(27)},
        {"protocolo": "100000002", "requerente": "JOAO EXEMPLO", "servico": "Salário-Maternidade",
         "status": "Pendente de cumprimento de exigência", "prazo": (h + timedelta(days=12)).strftime("%d/%m/%Y")},
        {"protocolo": "100000003", "requerente": "ANA EXEMPLO", "servico": "BPC/LOAS", "status": "Em análise"},
        {"protocolo": "100000004", "requerente": "JOSE EXEMPLO", "servico": "Auxílio por Incapacidade", "status": "Concluída - Indeferida"},
    ]
    reqs = [normalizar(b, telas, config.PRAZO_EXIGENCIA_DIAS) for b in brutos]
    print(resumo.montar(reqs, {"primeira_vez": True}))
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(prog="gerid", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("comando", choices=["pin", "login", "mapear", "diario", "consultar", "reenviar", "demo"])
    ap.add_argument("--sem-docs", action="store_true", help="diario sem baixar documentos")
    ap.add_argument("--ver", action="store_true", help="mostra o navegador")
    a = ap.parse_args()
    if a.comando == "pin":
        from .certificado import salvar_pin
        return salvar_pin() or 0
    if a.comando == "login":
        from .login import main as m
        return m() or 0
    if a.comando == "mapear":
        from .mapear import main as m
        return m() or 0
    if a.comando == "demo":
        return demo()
    _log()
    if a.comando == "reenviar":
        from .sincronizar import reenviar_pendentes
        for msg in reenviar_pendentes():
            logging.getLogger("gerid").info(msg)
        return 0
    headless = False if a.ver else None
    if a.comando == "consultar":
        return rodar(baixar_docs=False, enviar_sistema=False, headless=headless)
    return rodar(baixar_docs=not a.sem_docs, enviar_sistema=True, headless=headless)


if __name__ == "__main__":
    sys.exit(main())

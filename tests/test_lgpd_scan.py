"""Testes do varredor LGPD. Rodar: python -m pytest -q tests/test_lgpd_scan.py

Os valores de exemplo sao montados em tempo de execucao (junta(...)), para que este arquivo
nao contenha literais com cara de dado real e nao dispare o proprio varredor no pre-commit.
"""
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "ferramentas"))

import instalar_hook  # noqa: E402
import varrer_historico  # noqa: E402
import varrer_lgpd as lgpd  # noqa: E402


def junta(*partes):
    return "".join(partes)


VAZIO = lgpd.Permitidos([])
CPF_VALIDO = junta("529.982.247-", "25")  # DV conferido: 25
CPF_VALIDO_SO_DIGITOS = junta("529982247", "25")


def tipos(linha, permitidos=VAZIO):
    return [t for t, _ in lgpd.achados_na_linha(linha, permitidos)]


# ---------------------------------------------------------------- CPF

def test_cpf_formatado_com_dv_valido_e_detectado():
    assert "CPF" in tipos(f"Cliente CPF {CPF_VALIDO}")


def test_cpf_com_dv_invalido_nao_e_detectado():
    # 123.456.789-00 tem DV errado (o certo seria -09), entao e formato sem CPF real.
    assert "CPF" not in tipos("123.456.789-00")


def test_cpf_solto_so_com_contexto_cpf():
    assert "CPF" in tipos(f"cpf: {CPF_VALIDO_SO_DIGITOS}")
    assert "CPF" not in tipos(f"valor {CPF_VALIDO_SO_DIGITOS}")


def test_cpf_todos_digitos_iguais_nao_e_cpf():
    assert not lgpd.cpf_valido(junta("1" * 11))


# ---------------------------------------------------------------- NB

def test_nb_formatado_detectado():
    assert "NB" in tipos(junta("NB ", "123.456.789-", "0"))


def test_nb_solto_so_com_contexto():
    assert "NB" in tipos(junta("NB ", "12345", "67890"))
    assert "NB" not in tipos(junta("12345", "67890"))


# ---------------------------------------------------------------- CNJ

def _cnj(base_sem_dv: str, dv_extra: int = 0) -> str:
    """Monta CNJ calculando o DV (independente da implementacao do varredor)."""
    seq, ano, j, tr, orgao = base_sem_dv[:7], base_sem_dv[7:11], base_sem_dv[11], base_sem_dv[12:14], base_sem_dv[14:18]
    dv = 98 - (int(seq + ano + j + tr + orgao + "00") % 97) + dv_extra
    return f"{seq}-{dv:02d}.{ano}.{j}.{tr}.{orgao}"


def test_cnj_com_dv_valido_detectado():
    numero = _cnj("0000001" + "2024" + "8" + "26" + "0100")
    assert lgpd.cnj_valido(numero)
    assert "CNJ" in tipos(f"Processo {numero}")


def test_cnj_com_dv_errado_nao_detectado():
    numero = _cnj("0000001" + "2024" + "8" + "26" + "0100", dv_extra=1)
    assert not lgpd.cnj_valido(numero)
    assert "CNJ" not in tipos(f"Processo {numero}")


# ---------------------------------------------------------------- e-mail e telefone

def test_email_detectado_e_exemplo_liberado():
    assert "E-MAIL" in tipos(junta("contato: pessoa", "@gmail.com"))
    permitidos = lgpd.Permitidos.carregar()
    assert "E-MAIL" not in tipos(junta("contato: pessoa", "@exemplo.com"), permitidos)


def test_telefone_br_detectado():
    assert "TELEFONE" in tipos(junta("(11) ", "91234-5678"))
    assert "TELEFONE" in tipos(junta("+55 11 ", "91234-5678"))


def test_telefone_ddd_invalido_nao_detectado():
    assert "TELEFONE" not in tipos(junta("(01) ", "91234-5678"))


# ---------------------------------------------------------------- tokens

@pytest.mark.parametrize("linha, tipo", [
    (junta("chave = sk", "-", "a" * 24), "TOKEN sk-"),
    (junta("id AK", "IA", "ABCDEFGHIJKLMNOP"), "TOKEN AWS"),
    (junta("token gh", "p_", "a" * 36), "TOKEN GitHub"),
    (junta("Authorization: Bearer ", "a" * 30), "TOKEN Bearer"),
    (junta("eyJ", "hbGciOiJIUzI1NiJ9", ".", "eyJzdWIiOiIxMjM0In0", ".", "abcdefghijKLMNOP"), "TOKEN JWT"),
    (junta("-----BEGIN ", "RSA ", "PRIVATE KEY-----"), "CHAVE PRIVADA"),
])
def test_tokens_detectados(linha, tipo):
    assert tipo in tipos(linha)


def test_mascara_nao_expoe_valor():
    assert lgpd.mascarar("CPF", CPF_VALIDO) == "***.***.***-**"
    token = junta("sk", "-", "a" * 24)
    mascarado = lgpd.mascarar("TOKEN sk-", token)
    assert mascarado.startswith("sk-a") and "a" * 5 not in mascarado


# ---------------------------------------------------------------- arquivos proibidos

@pytest.mark.parametrize("caminho, proibido", [
    (".env", True),
    ("config/prod.env", True),
    (".env.example", False),
    (".sessao/x.txt", True),
    ("gerid/.dados/gerid.db", True),
    ("saida/.gitkeep", False),
    ("saida/resumo_2026-12-10.md", True),
    ("saida/lote.json", True),
    ("storage_state.json", True),
    ("certs/a1.pfx", True),
    ("telas.local.json", True),
    ("gerid/telas.json", False),
    ("docs/manual.pdf", True),
    ("gerid/exigencias.py", False),
])
def test_arquivos_proibidos(caminho, proibido):
    assert (lgpd.motivo_arquivo_proibido(caminho) is not None) is proibido


# ---------------------------------------------------------------- excecoes

def test_permitidos_valor_exato_digitos_e_regex():
    p = lgpd.Permitidos(["123.456.789-00", "re:@teste\\.org$"])
    assert p.permite("123.456.789-00")
    assert p.permite("12345678900")
    assert p.permite(junta("fulano", "@teste.org"))
    assert not p.permite(CPF_VALIDO)


def test_arquivo_de_excecoes_existe_e_tem_o_fictcio_padrao():
    p = lgpd.Permitidos.carregar()
    assert p.permite("123.456.789-00")


# ---------------------------------------------------------------- varredura de conteudo

def test_varrer_dados_reporta_sem_expor_valor():
    dados = f"linha ok\nCPF {CPF_VALIDO}\n".encode("utf-8")
    achados = lgpd.varrer_dados("gerid/x.py", dados, VAZIO)
    assert len(achados) == 1
    assert achados[0].linha == 2 and achados[0].tipo == "CPF"
    assert CPF_VALIDO not in repr(achados[0])


def test_arquivo_binario_so_checa_o_nome():
    dados = b"\x00\x01" + CPF_VALIDO.encode()
    assert lgpd.varrer_dados("x.bin", dados, VAZIO) == []


# ---------------------------------------------------------------- git (repo temporario)

def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q")
    return tmp_path


def test_staged_com_cpf_bloqueia(repo, monkeypatch):
    (repo / "dados.txt").write_text(f"CPF {CPF_VALIDO}\n", encoding="utf-8")
    _git(repo, "add", "dados.txt")
    monkeypatch.chdir(repo)
    assert lgpd.main(["--staged"]) == 1


def test_staged_limpo_passa(repo, monkeypatch):
    (repo / "codigo.py").write_text("print('ola')\n", encoding="utf-8")
    _git(repo, "add", "codigo.py")
    monkeypatch.chdir(repo)
    assert lgpd.main(["--staged"]) == 0


def test_staged_arquivo_proibido_bloqueia(repo, monkeypatch):
    (repo / ".env").write_text("X=1\n", encoding="utf-8")
    _git(repo, "add", ".env")
    monkeypatch.chdir(repo)
    assert lgpd.main([]) == 1


def test_caminho_de_pasta(tmp_path):
    (tmp_path / "ok.txt").write_text("nada aqui\n", encoding="utf-8")
    (tmp_path / "ruim.txt").write_text(f"{CPF_VALIDO}\n", encoding="utf-8")
    assert lgpd.main([str(tmp_path)]) == 1


def test_historico_detecta_segredo_removido(repo):
    (repo / "config.txt").write_text(f"chave = {junta('sk', '-', 'a' * 24)}\n", encoding="utf-8")
    _git(repo, "add", "config.txt")
    _git(repo, "-c", "user.name=teste", "-c", "user.email=teste@exemplo.com", "commit", "-q", "-m", "teste")
    (repo / "config.txt").unlink()
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=teste", "-c", "user.email=teste@exemplo.com", "commit", "-q", "-m", "remove")
    rel = varrer_historico.analisar(repo, VAZIO)
    assert any(t == "TOKEN sk-" for _, _, t, _ in rel.ocorrencias)
    assert len(rel.commits) == 2


def test_hook_instala_e_remove_sem_mexer_em_outro_hook(repo):
    assert instalar_hook.instalar(repo, sys.executable, lgpd.Path(lgpd.__file__)) == 0
    hook = instalar_hook.caminho_hook(repo)
    assert instalar_hook.MARCA in hook.read_text(encoding="utf-8")
    assert instalar_hook.remover(repo) == 0
    assert not hook.exists()

    hook.write_text("#!/bin/sh\necho outro\n", encoding="utf-8")
    assert instalar_hook.instalar(repo, sys.executable, lgpd.Path(lgpd.__file__)) == 1
    assert instalar_hook.remover(repo) == 1
    assert "outro" in hook.read_text(encoding="utf-8")

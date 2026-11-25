"""O wrapper de fetch não deve registrar falha de rede ao sair da página ou após reinício."""

from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "mooduo/web/static/mooduo.js"
SRC = JS.read_text(encoding="utf-8")


def _bloco_fetch() -> str:
    ini = SRC.find("window.fetch = function")
    fim = SRC.find("})();", ini)
    assert ini > 0 and fim > ini
    return SRC[ini:fim]


def test_flag_de_saida_em_pagehide_e_beforeunload():
    assert 'window.addEventListener("pagehide"' in SRC
    assert 'window.addEventListener("beforeunload"' in SRC
    assert SRC.count("window.__mooduoLeaving = true") >= 2


def test_falha_de_rede_nao_chama_report_se_estiver_saindo_ou_reiniciando():
    bloco = _bloco_fetch()
    assert "skipNetReport()" in bloco
    assert "isNetFail(err)" in bloco
    assert "Failed to fetch" in SRC or "failed to fetch" in SRC
    assert "status: 0" in bloco
    # só registra Failed to fetch depois de checar /health; se o servidor caiu, marca reinício e não reporta
    assert 'origFetch("/health"' in bloco
    assert "window.__mooduoRestartAt" in bloco
    # se já está saindo, não chega a report()
    assert "if (skipNetReport()) return;" in bloco


def test_http_500_continua_sendo_registrado():
    bloco = _bloco_fetch()
    assert "resp.status >= 500" in bloco
    assert "HTTP \" + resp.status" in bloco

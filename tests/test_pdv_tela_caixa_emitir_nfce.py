"""Opção do caixa "Emitir NFC-e ao finalizar a venda": Sim, Não ou Como na empresa (padrão).

Nenhuma NFC-e real: a emissão é trocada por um dublê que só anota a chamada.
"""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_settings.models import set_values
from mooduo.web import app as _app  # noqa: F401,E402  (carrega os roteadores antes; evita import circular)
from mooduo.web import pdv_nfce_web as N  # noqa: E402


def _caixa(env, **extra):
    return env["fin.caixa"].create({"codigo": f"E{uuid.uuid4().hex[:6].upper()}", "nome": "Caixa NFC-e", **extra})


def test_caixa_novo_segue_a_empresa(make_env):
    with make_env("A") as env:
        assert _caixa(env).emitir_nfce == "empresa"


@pytest.mark.parametrize("empresa,caixa,esperado", [
    (True, "empresa", True), (False, "empresa", False),
    (True, "nao", False), (False, "sim", True),
    (True, "sim", True), (False, "nao", False),
])
def test_caixa_vence_a_empresa(make_env, empresa, caixa, esperado):
    with make_env("A") as env:
        set_values(env, {"pdv.emitir_nfce": empresa})
        cx = _caixa(env, emitir_nfce=caixa)
        assert N._ligada(env, cx.id) is esperado
        assert N._ligada(env) is empresa              # sem caixa: só a empresa


def test_emite_sozinha_exige_empresa_habilitada(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal

    with make_env("A") as env:
        cx = _caixa(env, emitir_nfce="sim")
        monkeypatch.setattr(fiscal, "habilitado", lambda env, doc: False)
        assert N.emite_sozinha(env, cx.id) is False
        monkeypatch.setattr(fiscal, "habilitado", lambda env, doc: True)
        assert N.emite_sozinha(env, cx.id) is True
        cx.write({"emitir_nfce": "nao"})
        assert N.emite_sozinha(env, cx.id) is False


def test_valor_invalido_e_recusado(make_env):
    with make_env("A") as env:
        with pytest.raises(Exception):
            _caixa(env, emitir_nfce="talvez")


def test_campo_esta_no_form_do_caixa():
    import pathlib

    xml = (pathlib.Path(__file__).resolve().parents[1]
           / "mooduo/addons/mooduo_pos_base/views/pdv_views.xml").read_text(encoding="utf-8")
    assert '<field name="emitir_nfce"/>' in xml


# ------------------------------------------------------------------ pela tela (rotas web, dados gravados)
from tests.test_pdv_tela_web import cenario, web_admin  # noqa: E402,F401

AJAX = {"X-PDV-Ajax": "1"}


def _vender(web_admin, cenario):  # noqa: F811
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"},
                   headers=AJAX)
    res = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", headers=AJAX,
                         data={"forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00"}).json()
    assert res["ok"], res
    return res["url"]


def _opcao(make_env, cenario, valor):
    from mooduo.orm import Filter  # noqa: F401

    with make_env("A", rollback=False) as env:
        env["fin.caixa"].browse([uuid.UUID(cenario["caixa_id"])]).write({"emitir_nfce": valor})


def test_desligado_no_caixa_fecha_sem_nota_e_o_cupom_mostra_o_botao(web_admin, cenario, make_env, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_fiscal_br import faturamento, servico as fiscal

    chamadas = []
    monkeypatch.setattr(fiscal, "habilitado", lambda env, doc: True)
    monkeypatch.setattr(fiscal, "exigir_habilitado", lambda env, doc: None)
    monkeypatch.setattr(faturamento, "emitir_venda_pdv", lambda *a, **k: chamadas.append(a) or None)
    _opcao(make_env, cenario, "nao")
    tela = web_admin.get(f"/pdv/caixa/{cenario['caixa_id']}")
    assert 'data-nfce="0"' in tela.text                    # a espera diz "Abrindo o cupom…"
    cupom = web_admin.get(_vender(web_admin, cenario))
    assert chamadas == []                                  # nada foi emitido sozinho
    assert 'data-nfce-resultado="nenhuma"' in cupom.text
    assert "data-emitir-nfce" in cupom.text and "o-btn-primary\" type=\"submit\" data-emitir-nfce" in cupom.text


def test_ligado_no_caixa_emite_ao_finalizar(web_admin, cenario, make_env, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_fiscal_br import faturamento, servico as fiscal

    chamadas = []
    monkeypatch.setattr(fiscal, "habilitado", lambda env, doc: True)
    monkeypatch.setattr(fiscal, "exigir_habilitado", lambda env, doc: None)
    monkeypatch.setattr(fiscal, "autorizar_contingencias", lambda env: None)
    monkeypatch.setattr(faturamento, "emitir_venda_pdv", lambda env, vid, **k: chamadas.append(vid) or None)
    _opcao(make_env, cenario, "sim")
    tela = web_admin.get(f"/pdv/caixa/{cenario['caixa_id']}")
    assert 'data-nfce="1"' in tela.text                    # a espera diz "Autorizando a NFC-e…"
    web_admin.get(_vender(web_admin, cenario))
    assert len(chamadas) == 1                              # emitida uma vez, sozinha (dublê, sem SEFAZ)


def test_botao_do_cupom_emite_mesmo_com_o_caixa_desligado(web_admin, cenario, make_env, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_fiscal_br import faturamento, servico as fiscal

    chamadas = []
    monkeypatch.setattr(fiscal, "habilitado", lambda env, doc: True)
    monkeypatch.setattr(fiscal, "exigir_habilitado", lambda env, doc: None)
    monkeypatch.setattr(fiscal, "autorizar_contingencias", lambda env: None)
    monkeypatch.setattr(fiscal, "ambiente_configurado", lambda env: 2)
    monkeypatch.setattr(faturamento, "emitir_venda_pdv", lambda env, vid, **k: chamadas.append(vid) or None)
    _opcao(make_env, cenario, "nao")
    url = _vender(web_admin, cenario)
    web_admin.get(url)
    assert chamadas == []
    venda_id = url.split("/")[3]
    r = web_admin.post(f"/pdv/venda/{venda_id}/emitir-nfce", follow_redirects=False)
    assert r.status_code == 303 and len(chamadas) == 1     # o operador emite quando quiser

"""Tela de espera ao finalizar a venda no PDV: "Autorizando a NFC-e…" até o cupom (com o resultado) abrir.

Sem NFC-e de verdade: a empresa de teste não está habilitada, e a emissão é simulada com atraso para conferir que o
cupom só chega depois da resposta e mostra o resultado.
"""

from __future__ import annotations

import pathlib
import time
import uuid

import pytest

from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401  (fixtures)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
TELA = (RAIZ / "mooduo/web/templates/pdv_caixa.html").read_text(encoding="utf-8")
CUPOM = (RAIZ / "mooduo/web/templates/pdv_cupom.html").read_text(encoding="utf-8")
AJAX = {"X-PDV-Ajax": "1"}


def test_tela_tem_espera_centralizada_e_trava_duplo_envio():
    assert "finalizarComEspera(this)" in TELA
    assert "Autorizando a NFC-e…" in TELA and "Finalizando a venda…" in TELA
    assert "o-emitindo" in TELA                      # mesmo componente da emissão do restaurante
    assert "if (finalizando) return;" in TELA         # segundo clique ignorado
    assert "if (dlg.open) dlg.close();" in TELA       # o diálogo modal não cobre a espera
    assert "if (finalizando) { e.preventDefault()" in TELA  # teclas (F4, Enter) não agem durante a espera


def test_cupom_mostra_espera_no_emitir_e_o_resultado():
    assert 'data-emitindo="Autorizando a NFC-e' in CUPOM
    for estado in ("rejeitada", "autorizada", "contingencia", "pendente"):
        assert f'data-nfce-resultado="{estado}"' in CUPOM


def test_finalizar_ajax_devolve_url_do_cupom_e_segundo_envio_nao_vale(web_admin, cenario):  # noqa: F811
    caixa = cenario["caixa_id"]
    tela = web_admin.get(f"/pdv/caixa/{caixa}")
    assert 'id="form-finalizar" data-nfce="' in tela.text
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"},
                   headers=AJAX)
    dados = {"forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00"}
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", data=dados, headers=AJAX)
    res = r.json()
    assert res["ok"] and res["url"].endswith("/cupom?imprimir=1&emitir=1"), res
    # duplo clique: o segundo envio é recusado e NÃO leva a outro destino (a tela já está indo ao cupom)
    r2 = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", data=dados, headers=AJAX).json()
    assert not r2["ok"] and "Não há venda em andamento" in r2["aviso"] and "url" not in r2


def test_cupom_espera_a_sefaz_e_mostra_autorizada(web_admin, cenario, monkeypatch):  # noqa: F811
    from mooduo.web import pdv_nfce_web

    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"},
                   headers=AJAX)
    res = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", headers=AJAX,
                         data={"forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00"}).json()
    chamadas = []

    def sefaz_lenta(ctx, venda_id, *, automatico, contingencia=False):
        chamadas.append(venda_id)
        time.sleep(0.4)                                  # latência simulada da SEFAZ
        return True, "NFC-e autorizada."

    monkeypatch.setattr(pdv_nfce_web, "emitir_da_venda", sefaz_lenta)
    monkeypatch.setattr(pdv_nfce_web, "dados_fiscais", lambda env, venda: {
        "estado": "autorizada", "doc_id": str(uuid.uuid4()), "numero": 123, "serie": 1, "chave": "0000",
        "protocolo": "1", "homologacao": True, "qr": "", "consulta": ""})
    inicio = time.monotonic()
    cupom = web_admin.get(res["url"])
    assert time.monotonic() - inicio >= 0.4           # o cupom só chega depois da resposta
    assert cupom.status_code == 200 and len(chamadas) == 1
    assert 'data-nfce-resultado="autorizada"' in cupom.text and "NFC-e nº 123 autorizada" in cupom.text


@pytest.mark.parametrize("motivo", ["Rejeição 999: teste"])
def test_cupom_mostra_rejeicao(web_admin, cenario, monkeypatch, motivo):  # noqa: F811
    from mooduo.web import pdv_nfce_web

    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"},
                   headers=AJAX)
    res = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", headers=AJAX,
                         data={"forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00"}).json()
    monkeypatch.setattr(pdv_nfce_web, "emitir_da_venda", lambda *a, **k: (False, "NFC-e não emitida: " + motivo))
    monkeypatch.setattr(pdv_nfce_web, "dados_fiscais", lambda env, venda: {"estado": "rejeitada", "motivo": motivo})
    cupom = web_admin.get(res["url"])
    assert 'data-nfce-resultado="rejeitada"' in cupom.text and motivo in cupom.text


def test_r4_c_cupom_da_contingencia_impressa_rejeitada_pede_corrigir_e_reenviar(web_admin, cenario, monkeypatch):  # noqa: F811
    from mooduo.web import pdv_nfce_web

    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"},
                   headers=AJAX)
    res = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", headers=AJAX,
                         data={"forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00"}).json()
    monkeypatch.setattr(pdv_nfce_web, "emitir_da_venda", lambda *a, **k: (None, ""))
    monkeypatch.setattr(pdv_nfce_web, "dados_fiscais", lambda env, venda: {
        "estado": "rejeitada", "motivo": "Rejeicao 778: teste", "contingencia_impressa": True})
    cupom = web_admin.get(res["url"])
    assert 'data-nfce-resultado="rejeitada"' in cupom.text
    assert "NFC-e rejeitada pela SEFAZ; corrigir e reenviar" in cupom.text and "NFC-e não emitida" not in cupom.text

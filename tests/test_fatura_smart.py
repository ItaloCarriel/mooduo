"""Atalhos e totais pelo ponto de entrada da fatura, com documentos sintéticos."""

import uuid

from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD


XML = "<nfeProc>XML-AUTORIZADO-SINTETICO</nfeProc>"


def _doc(env, tipo, *, mov=None, xml_autorizado=None, xml_assinado=None, situacao="autorizada"):
    return env["fiscal.emitido"].create({
        "documento": tipo, "chave": uuid.uuid4().hex, "ambiente": 2, "serie": 1, "numero": 321,
        "situacao": situacao, "origem_modelo": "fin.movimento" if mov else None,
        "origem_id": str(mov) if mov else None, "xml_autorizado": xml_autorizado, "xml_assinado": xml_assinado,
    }).id


def test_fatura_move_atalhos_para_o_topo_e_respeita_vinculos(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.web.app import app

    monkeypatch.setattr(fiscal, "habilitado", lambda _env, doc: doc == "nfe")
    with make_env("A", rollback=False) as env:
        fat = env["fin.movimento"].create({"tipo": "venda", "ref": "Fatura teste smart"})
        fatura_id = fat.id
        nfe_1 = _doc(env, "nfe", mov=fatura_id, xml_autorizado=XML)
        nfe_2 = _doc(env, "nfe", mov=fatura_id, xml_autorizado=XML)
        nfce = _doc(env, "nfce", xml_assinado="<NFe>ASSINADO</NFe>")
        fat.write({"emitido_id": nfce})
        rejeitada = _doc(env, "nfe", mov=fatura_id, situacao="rejeitada", xml_assinado="<NFe>ASSINADO</NFe>")
        desvinculada = _doc(env, "nfe", xml_autorizado=XML)
    with make_env("B", rollback=False) as env:
        externa = _doc(env, "nfe", mov=fatura_id, xml_autorizado=XML)

    try:
        with TestClient(app) as web:
            web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            resp = web.get(f"/financeiro/movimentos/{fatura_id}")
            assert resp.status_code == 200
            topo, corpo = resp.text.split('<div class="o-content o-form-view">', 1)
            assert 'aria-label="Documentos fiscais da fatura"' in topo
            assert 'data-smart-doc="nfe"' in topo and '<b>3</b><span>NF-e</span>' in topo
            assert 'data-smart-doc="nfce"' in topo and '<b>1</b><span>NFC-e</span>' in topo
            assert 'data-smart-doc="xml"' in topo and '<b>2</b><span>Baixar XML</span>' in topo
            for doc_id in (nfe_1, nfe_2):
                assert f'href="/fiscal/{doc_id}"' in topo
                assert f'href="/fiscal/{doc_id}/xml" download' in topo
                assert f'href="/fiscal/{doc_id}"' not in corpo
            assert f'href="/fiscal/{nfce}"' in topo
            assert f'href="/fiscal/{rejeitada}"' in topo
            assert str(desvinculada) not in topo and str(externa) not in resp.text
            assert f'/fiscal/{nfce}/xml' not in topo and f'/fiscal/{rejeitada}/xml' not in topo
            assert "XML-AUTORIZADO-SINTETICO" not in resp.text
            assert 'o-inner-group o-totais o-totais-compactos' in corpo
            assert "Subtotal" in corpo and "Valor final" in corpo
            baixado = web.get(f"/fiscal/{nfe_1}/xml")
            assert baixado.status_code == 200 and baixado.text == XML
            assert baixado.headers["content-disposition"].startswith("attachment;")
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM fiscal_emitido WHERE id=ANY(%s)", ([nfe_1, nfe_2, nfce, rejeitada, desvinculada],))
            env.conn.execute("DELETE FROM fin_movimento WHERE id=%s", (fatura_id,))
        with make_env("B", rollback=False) as env:
            env.conn.execute("DELETE FROM fiscal_emitido WHERE id=%s", (externa,))


def test_pedido_de_venda_com_totais_compactos_sem_atalhos_fiscais(make_env):
    from mooduo.web.app import app

    with make_env("A", rollback=False) as env:
        pedido = env["venda.pedido"].create({"ref": "Pedido teste totais"})
        rid = pedido.id
    try:
        with TestClient(app) as web:
            web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            resp = web.get(f"/vendas/{rid}")
            assert resp.status_code == 200
            assert 'o-inner-group o-totais o-totais-compactos' in resp.text
            assert 'name="desconto_percentual"' in resp.text
            assert 'aria-label="Documentos fiscais da fatura"' not in resp.text
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM venda_pedido WHERE id=%s", (rid,))

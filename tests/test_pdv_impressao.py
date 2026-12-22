"""Impressão do PDV pela impressora do caixa: texto por tipo, largura do papel, QR Code ESC/POS e o endpoint."""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_pos_base import impressao as IMP
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.web.app import app

from .test_pdv_caixas_web import _empresa_do_admin, _entrar, _limpar
from .test_pdv_fluxo import _forma, _loja, _produto, _venda_com_itens


def _sem_controles(texto: str) -> list[str]:
    return [ln for ln in texto.split("\n") if ln and not any(ord(c) < 32 for c in ln)]


def test_qr_escpos_ida_e_volta_em_cp850():
    dados = "https://www.sefaz.sp.gov.br/nfce/qrcode?p=35261100000000000100650010000000011000000016|2|2|1|ABC"
    cmd = IMP.qr_escpos(dados)
    bruto = cmd.encode("cp850")                                   # o programa local converte assim
    assert b"\x1d(k" in bruto and dados.encode() in bruto
    n = len(dados) + 3
    assert bytes([n % 256, n // 256]) + b"1P0" + dados.encode() in bruto
    assert bruto.endswith(b"\x1d(k\x03\x001Q0\x1ba\x00")
    assert "\r\n" not in cmd


def test_largura_do_papel_e_quebra_de_linha():
    assert IMP.largura("80mm") == 48 and IMP.largura("58mm") == 32 and IMP.largura("a4") == 80
    t = IMP._Texto(32)
    t.par("Um produto com descrição bem comprida demais", "1.234,56")
    t.centro("Texto centralizado que passa da largura da bobina")
    assert all(len(ln) <= 32 for ln in t.texto().split("\n"))


def test_comprovante_sangria_e_fechamento_saem_na_largura_configurada(make_env, monkeypatch):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env, preco="12.50")
        caixa, sessao, _ponto = _loja(env)
        env["pos.caixa_impressora"].create({"caixa_id": caixa.id, "tipo": "comprovante", "impressora": "Elgin i9",
                                            "papel": "58mm", "copias": 2})
        venda = _venda_com_itens(env, caixa, (arroz, 2))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "25.00", "valor_recebido": "30.00"}])
        r = IMP.montar(env, "comprovante", venda.id)
        assert r["configurada"] and r["impressora"] == "Elgin i9" and r["copias"] == 2 and r["papel"] == "58mm"
        assert "Arroz 5kg" in r["texto"] and "25,00" in r["texto"] and "NAO E DOCUMENTO FISCAL" in r["texto"]
        assert all(len(ln) <= 32 for ln in r["texto"].split("\n"))
        # NFC-e sem nota autorizada: sai o comprovante, na bobina do comprovante
        n = IMP.montar(env, "nfce", venda.id)
        assert n["impressora"] == "Elgin i9" and "COMPROVANTE DE VENDA" in n["texto"]

        mov = S.sangria(env, sessao.id, Decimal("10.00"), "Retirada para o cofre", None)
        s = IMP.montar(env, "sangria", mov.id)
        assert not s["configurada"] and "SANGRIA" in s["texto"] and "10,00" in s["texto"] and "cofre" in s["texto"]
        assert all(len(ln) <= 48 for ln in s["texto"].split("\n"))

        rel = IMP.texto_relatorio(env, sessao.id)
        assert "RELATORIO GERENCIAL" in rel and "Vendas (1)" in rel and "25,00" in rel and "Sangrias" in rel
        S.fechar_sessao(env, sessao.id, {dinheiro.id: Decimal("115.00")}, None)
        f = IMP.texto_fechamento(env, sessao.id)
        assert "FECHAMENTO DE CAIXA" in f and "DIFERENCA TOTAL" in f and "Dinheiro" in f


def test_nfce_autorizada_leva_chave_protocolo_e_qr(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _sessao, _ponto = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        chave = "35261100000000000100650010000000011000000016"
        url = "https://www.homologacao.nfce.fazenda.sp.gov.br/qrcode?p=" + chave + "|2|2|1|ABCDEF"
        xml = (f"<nfeProc><NFe><infNFe Id=\"NFe{chave}\"><total><ICMSTot><vTotTrib>1.23</vTotTrib></ICMSTot></total>"
               f"</infNFe><infNFeSupl><qrCode><![CDATA[x]]></qrCode></infNFeSupl></NFe></nfeProc>")
        xml = xml.replace("<qrCode><![CDATA[x]]></qrCode>", f"<qrCode>{url.replace('&', '&amp;')}</qrCode>"
                          "<urlChave>https://www.nfce.fazenda.sp.gov.br/consulta</urlChave>")
        xml += "<protNFe><infProt><nProt>135260000000001</nProt></infProt></protNFe>"
        doc = env["fiscal.emitido"].create({"documento": "nfce", "chave": chave, "ambiente": 2, "serie": 1,
                                            "numero": 1, "situacao": "autorizada", "xml_autorizado": xml,
                                            "origem_modelo": "pos.venda", "origem_id": str(venda.id)})
        env.conn.execute("UPDATE pos_venda SET documento_fiscal_id = %s WHERE id = %s", (doc.id, venda.id))
        texto = IMP.texto_nfce(env, venda.id)
        legivel = "\n".join(_sem_controles(texto))
        assert "DANFE NFC-e" in legivel and "3526 1100" in legivel and "135260000000001" in legivel
        assert "HOMOLOGACAO" in legivel and "1,23" in legivel
        assert url.encode() in texto.encode("cp850")
        html = IMP.pagina_html(env, "nfce", venda.id)
        assert "DANFE NFC-e" in html and "window.print" in html and "\x1d" not in html


def test_endpoint_devolve_texto_e_impressora_e_recusa_tipo_errado(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    ids = []
    try:
        with make_env(chave, rollback=False) as env:
            cx = env["fin.caixa"].create({"codigo": f"W{uuid.uuid4().hex[:5]}", "nome": "Caixa Impressão"})
            ids = [cx.id]
            env["pos.caixa_impressora"].create({"caixa_id": cx.id, "tipo": "abertura", "impressora": "Bematech",
                                                "automatico": False})
            sessao = env["fin.sessao_caixa"].create({"caixa_id": cx.id, "fundo_troco": "50.00"})
            sid = sessao.id
        with TestClient(app) as a:
            _entrar(a)
            r = a.get(f"/pdv/impressao/abertura/{sid}")
            assert r.status_code == 200, r.text
            j = r.json()
            assert j["impressora"] == "Bematech" and j["automatico"] is False and "ABERTURA DE CAIXA" in j["texto"]
            assert "50,00" in j["texto"]
            p = a.get(f"/pdv/impressao/abertura/{sid}/pagina")
            assert p.status_code == 200 and "ABERTURA DE CAIXA" in p.text
            assert a.get(f"/pdv/impressao/xyz/{sid}").status_code == 404
            assert a.get(f"/pdv/impressao/sangria/{uuid.uuid4()}").status_code == 404
    finally:
        _limpar(make_env, chave, ids)


def test_script_do_pdv_existe_e_fala_com_o_programa_local():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "pdv_impressao.js").read_text("utf-8")
    assert "127.0.0.1:9911" in js and "/imprimir" in js and "/pdv/impressao/" in js
    assert "MooduoImpressao" in js and "daUrl" in js


def test_cupom_nfce_traz_bloco_de_tributos_informativos_ibscbs():
    xml = ("<nfeProc><NFe><infNFe><det nItem=\"1\"><prod><xProd>Produto</xProd></prod><imposto>"
           "<IBSCBS><CST>000</CST><cClassTrib>000001</cClassTrib><gIBSCBS><vBC>200.00</vBC>"
           "<gIBSUF><pIBSUF>0.1000</pIBSUF><vIBSUF>0.20</vIBSUF></gIBSUF>"
           "<gIBSMun><pIBSMun>0.0000</pIBSMun><vIBSMun>0.00</vIBSMun></gIBSMun>"
           "<gCBS><pCBS>0.9000</pCBS><vCBS>1.80</vCBS></gCBS></gIBSCBS></IBSCBS></imposto></det>"
           "<total><ICMSTot><vNF>200.00</vNF></ICMSTot><IBSCBSTot><vBCIBSCBS>200.00</vBCIBSCBS>"
           "<gIBS><gIBSUF><vIBSUF>0.20</vIBSUF></gIBSUF><gIBSMun><vIBSMun>0.00</vIBSMun></gIBSMun></gIBS>"
           "<gCBS><vCBS>1.80</vCBS></gCBS></IBSCBSTot></total></infNFe></NFe></nfeProc>")
    assert IMP._tributos_item_xml(IMP._dets_xml(xml)[0]) == ["    IBS/CBS [000001] IBS UF 0,20  CBS 1,80"]
    t = IMP._Texto(48)
    IMP._bloco_tributos_informativos(t, xml)
    texto = t.texto()
    assert "TRIBUTOS MERAMENTE INFORMATIVOS" in texto
    # bobina de 58 mm: os entes quebram entre si, nunca no meio de um valor
    det = IMP._dets_xml(xml)[0]
    assert all(len(linha) <= 32 for linha in IMP._tributos_item_xml(det, 32))
    assert "IBS UF R$" in texto and "0,20" in texto and "CBS R$" in texto and "1,80" in texto
    assert "IBS Municipio" not in texto                       # linha sem valor é omitida (Manual v6.1)
    t2 = IMP._Texto(48)
    IMP._bloco_tributos_informativos(t2, "<nfeProc/>")
    assert t2.texto() == "\n"                                  # sem IBS/CBS no XML, sem bloco

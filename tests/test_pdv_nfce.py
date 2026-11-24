"""NFC-e emitida no PDV varejo: itens com desconto rateado, formas de pagamento e troco saem na nota; a nota liga à venda."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter

from .test_fiscal_faturamento import assinador, lote, preparar, resposta_soap, sefaz  # noqa: F401
from .test_pdv_fluxo import _forma, _loja

EMISSAO = dt.datetime(2026, 11, 24, 10, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def _venda_paga(env, *, desconto_item="0", desconto_total="0", recebido=None, cpf=None):
    """Venda paga em dinheiro com o produto fiscal do teste de faturamento (2 unidades a R$ 50)."""
    _ped, prod = preparar(env)
    env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
    caixa, _sessao, _ponto = _loja(env)
    venda = S.venda_do_caixa(env, caixa.id)
    item = S.incluir_item(env, venda.id, prod.id, D("2"))
    if D(desconto_item) > 0:
        S.desconto_item(env, item.id, "valor", valor=D(desconto_item))
    if D(desconto_total) > 0:
        S.desconto_venda(env, venda.id, "valor", valor=D(desconto_total))
    if cpf:
        S.definir_cliente(env, venda.id, documento=cpf)
    total = S.totais(env, venda.id)["total_liquido"]
    dinheiro = _forma(env, "dinheiro", "Dinheiro")
    pago = D(recebido) if recebido is not None else total
    S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": str(total), "valor_recebido": str(pago)}])
    return env["pos.venda"].browse([venda.id]), total, prod


def test_nota_do_pdv_fecha_com_o_total_da_venda_o_desconto_rateado_e_o_troco(make_env):
    with make_env("A") as env:
        venda, total, _prod = _venda_paga(env, desconto_item="5.00", desconto_total="10.00", recebido="100.00")
        assert total == D("85.00")                                           # 100 - 5 (item) - 10 (total)
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.modelo == 65 and nf.troco == D("15.00")
        assert sum((i.valor_produto - i.desconto for i in nf.itens), D("0")) == total      # nota fecha com a venda
        assert [(p.forma, p.valor) for p in nf.pagamentos] == [("01", D("100.00"))]      # dinheiro: vPag = o que o cliente entregou
        xml = etree.tostring(B_montar(nf)).decode()
        assert "<vTroco>15.00</vTroco>" in xml


def B_montar(nf):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    el, _ = B.montar(nf)
    return el


def test_cpf_do_caixa_vai_para_a_nota_e_venda_aberta_nao_emite(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env, cpf="52998224725")
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.destinatario and nf.destinatario.documento == "52998224725" and nf.destinatario.endereco is None
        aberta = S.venda_do_caixa(env, venda.caixa_id)                      # venda em andamento no mesmo caixa
        with pytest.raises(FT.DadoFiscalAusente, match="venda paga"):
            FT.montar_nota_do_pdv(env, aberta.id, emissao=EMISSAO)


def test_emite_a_nfce_da_venda_e_liga_o_documento(make_env, monkeypatch, assinador):
    soap_falso, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, soap_falso.sessao, 2, None))
    monkeypatch.setattr(FS, "credenciais_nfce", lambda env, uf, amb: (
        "CSC-DE-TESTE", "1", "https://exemplo.sefaz.test/nfce/qrcode", "https://exemplo.sefaz.test/nfce/consulta"))
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfce = true WHERE id=%s", (env.company_id,))
        r = FT.emitir_venda_pdv(env, venda.id, em=dt.date(2026, 11, 19))
        assert r.situacao == "autorizada" and chamadas == ["autorizacao"]
        doc = env["fiscal.emitido"].search(Filter.eq("documento", "nfce"), limit=1)
        assert (doc.origem_modelo, str(doc.origem_id)) == ("pos.venda", str(venda.id)) and doc.modelo == 65
        assert env["pos.venda"].browse([venda.id]).documento_fiscal_id == doc.id


def test_cupom_mostra_o_que_a_nfce_tem(make_env):
    import mooduo.web.app  # noqa: F401  (carrega o app antes das telas)
    from mooduo.web.pdv_nfce_web import dados_fiscais

    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        assert dados_fiscais(env, venda)["estado"] == "nenhuma"
        xml = ('<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFeSupl><qrCode>https://x.test/q?p=1&amp;2</qrCode>'
               '<urlChave>www.sefaz.test/consulta</urlChave></infNFeSupl></NFe><protNFe><infProt><nProt>911260000000001</nProt>'
               '</infProt></protNFe></nfeProc>')
        doc = env["fiscal.emitido"].create({"documento": "nfce", "chave": "1" * 44, "ambiente": 2, "serie": 1, "numero": 7,
                                            "situacao": "autorizada", "xml_autorizado": xml, "origem_modelo": "pos.venda",
                                            "origem_id": str(venda.id)})
        env["pos.venda"].browse([venda.id]).write({"documento_fiscal_id": doc.id})
        d = dados_fiscais(env, env["pos.venda"].browse([venda.id]))
        assert d["estado"] == "autorizada" and d["numero"] == 7 and d["protocolo"] == "911260000000001"
        assert d["homologacao"] and d["qr"].startswith("data:image/png;base64,") and d["consulta"] == "www.sefaz.test/consulta"
        assert d["chave"].replace(" ", "") == "1" * 44

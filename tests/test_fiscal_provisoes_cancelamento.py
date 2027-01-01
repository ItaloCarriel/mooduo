"""Lote fiscal B: provisões dos tributos da nota (IBS/CBS incluídos) e completude do cancelamento NF-e/NFC-e.

Provisão é da NOTA autorizada em produção (não da fatura): regime normal provisiona ICMS, PIS, COFINS, IBS e CBS
pelos valores do XML, IPI/ICMS-ST como título do cliente contra o a recolher; Simples Nacional só DAS (mais DIFAL
e ST, fora do DAS). Data contábil = competência do documento; vínculo = ``emitido_id``; cancelamento estorna na
data local oficial. Cancelamento: prazo legal consultável (NF-e 24 h, NFC-e 30 min) sem bloquear o extemporâneo,
rejeição registrada e explicada, e a fatura acha a nota também pelo vínculo direto (NFC-e do PDV).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace

import httpx
import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_fiscal_br import cancelamento as C
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal, ErroRejeicao
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap
from mooduo.orm import Filter
from tests.test_fiscal_eventos import assinador  # noqa: F401  (assinador de teste, SEFAZ simulada)
from tests.test_lancamentos_auto import _auto, _por_conta, _regime

NS = "http://www.portalfiscal.inf.br/nfe"
CHAVE = "11261112345678000195550010000000071123456783"
COMPETENCIA = dt.date(2026, 11, 30)

# Item com IBS/CBS próprios (999/888) para provar que a provisão lê o TOTAL (IBSCBSTot), não soma os itens.
XML = f"""<nfeProc xmlns="{NS}"><NFe><infNFe><ide><tpNF>1</tpNF><finNFe>1</finNFe>
<dhEmi>2026-11-30T10:00:00-04:00</dhEmi></ide>
<det><imposto><IBSCBS><gIBSCBS><vIBS>999.00</vIBS><gCBS><vCBS>888.00</vCBS></gCBS></gIBSCBS></IBSCBS></imposto></det>
<total><ICMSTot><vBC>1000.00</vBC><vICMS>180.00</vICMS><vICMSUFDest>20.00</vICMSUFDest><vBCST>1000.00</vBCST>
<vST>50.00</vST><vFCPST>0.00</vFCPST><vProd>1000.00</vProd><vDesc>0.00</vDesc><vIPI>30.00</vIPI>
<vPIS>16.50</vPIS><vCOFINS>76.00</vCOFINS><vNF>1080.00</vNF></ICMSTot>
<IBSCBSTot><vBCIBSCBS>1000.00</vBCIBSCBS><gIBS><gIBSUF><vIBSUF>1.00</vIBSUF></gIBSUF>
<gIBSMun><vIBSMun>0.00</vIBSMun></gIBSMun><vIBS>1.00</vIBS></gIBS>
<gCBS><vCBS>9.00</vCBS></gCBS></IBSCBSTot></total></infNFe></NFe>
<protNFe><infProt><dhRecbto>2026-11-30T10:01:00-04:00</dhRecbto><nProt>111260000000001</nProt></infProt></protNFe>
</nfeProc>"""


def _nota(env, chave=CHAVE, **extra):
    vals = {"company_id": env.company_id, "documento": "nfe", "chave": chave, "modelo": 55, "ambiente": 1,
            "serie": 1, "numero": 7, "situacao": "autorizada", "protocolo": "111260000000001",
            "xml_autorizado": XML, "data_documento": COMPETENCIA}
    vals.update(extra)
    return env["fiscal.emitido"].create(vals)


def test_valores_do_xml_le_ibs_cbs_do_total():
    v = L.valores_do_xml(XML, "nfe")
    assert v["ibs"] == D("1.00") and v["cbs"] == D("9.00")          # IBSCBSTot, não os 999/888 do item
    assert v["icms"] == D("180.00") and v["ipi"] == D("30.00") and v["st"] == D("50.00")


def test_provisao_regime_normal_todos_os_tributos_na_competencia_e_ligada_a_nota(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        em = _nota(env)
        [mov] = _auto(env, "impostos_venda", em.chave)
        saldo = _por_conta(env, mov)
        assert saldo["3.2.03.001.004"] == D("180.00") and saldo["2.1.01.005.001"] == D("-180.00")    # ICMS
        assert saldo["3.2.03.001.002"] == D("16.50") and saldo["2.1.01.005.006"] == D("-16.50")      # PIS do XML
        assert saldo["3.2.03.001.003"] == D("76.00") and saldo["2.1.01.005.008"] == D("-76.00")      # COFINS
        assert saldo["3.2.03.001.008"] == D("1.00") and saldo["2.1.01.005.018"] == D("-1.00")        # IBS
        assert saldo["3.2.03.001.009"] == D("9.00") and saldo["2.1.01.005.019"] == D("-9.00")        # CBS
        assert saldo["5.1.03.002.002"] == D("20.00") and saldo["2.1.01.005.004"] == D("-20.00")      # DIFAL
        assert mov.data == COMPETENCIA and mov.emitido_id == em.id                                   # competência + vínculo
        [st_ipi] = _auto(env, "st_ipi_venda", em.chave)
        saldo2 = _por_conta(env, st_ipi)
        assert saldo2["2.1.01.005.003"] == D("-50.00") and saldo2["2.1.01.005.015"] == D("-30.00")   # ST e IPI a recolher
        assert sum(saldo2.values()) == 0 and st_ipi.data == COMPETENCIA and st_ipi.emitido_id == em.id
        em.write({"motivo": "reprocessado"})                                                         # idempotente
        assert len(_auto(env, "impostos_venda", em.chave)) == 1 and len(_auto(env, "st_ipi_venda", em.chave)) == 1
        # cancelamento com data oficial: estorna os dois lançamentos, na data local do cancelamento
        instante = dt.datetime(2026, 12, 1, 3, 10, tzinfo=dt.timezone.utc)
        em.write({"situacao": "cancelada", "data_cancelamento": instante, "data_cancelamento_origem": "retorno"})
        doc = env["fiscal.emitido"].browse([em.id])
        for original in (mov, st_ipi):
            assert env["fin.movimento"].browse([original.id]).estornado
            [rev] = list(env["fin.movimento"].search(Filter.eq("estorno_de", original.id), limit=5))
            assert rev.data == C.data_local(env, doc) and rev.emitido_id == em.id
        em.write({"motivo": "cancelada de novo"})                                                    # estorno uma vez só
        assert env["fin.movimento"].search_count(Filter.eq("estorno_de", mov.id)) == 1


@pytest.mark.parametrize(("competencia", "teste"), [
    (dt.date(2027, 1, 1), True),
    (dt.date(2027, 2, 28), True),
    (dt.date(2027, 3, 1), False),
])
def test_provisao_na_virada_da_rtc(make_env, competencia, teste):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        xml = XML.replace(COMPETENCIA.isoformat(), competencia.isoformat())
        em = _nota(env, data_documento=competencia, xml_autorizado=xml)
        [mov] = _auto(env, "impostos_venda", em.chave)
        saldo = _por_conta(env, mov)
        assert mov.data == competencia and mov.emitido_id == em.id
        assert saldo["2.1.01.005.001"] == D("-180.00")  # ICMS não é excluído por esta regra
        if teste:
            assert saldo["2.1.01.005.006"] == D("-16.50")  # PIS permanece
            assert saldo["2.1.01.005.008"] == D("-76.00")  # COFINS permanece
            assert not ({"3.2.03.001.008", "2.1.01.005.018", "3.2.03.001.009", "2.1.01.005.019"} & set(saldo))
        else:
            assert saldo["2.1.01.005.018"] == D("-1.00")
            assert saldo["2.1.01.005.019"] == D("-9.00")
        assert em.xml_autorizado == xml  # destaque documental preservado
        em.write({"motivo": "reprocessado em outra data"})
        assert len(_auto(env, "impostos_venda", em.chave)) == 1


def test_provisao_simples_so_das_difal_e_st_sem_ibs_cbs_separados(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "simples")
        em = _nota(env)
        [mov] = _auto(env, "impostos_venda", em.chave)
        assert set(_por_conta(env, mov)) == {"5.1.03.002.002", "2.1.01.005.004"}                     # só DIFAL
        [das] = _auto(env, "das_venda", em.chave)
        assert set(_por_conta(env, das)) == {"3.2.03.001.007", "2.1.01.005.017"}                     # DAS, sem IBS/CBS/ICMS/PIS
        assert das.data == COMPETENCIA and das.emitido_id == em.id
        [st_ipi] = _auto(env, "st_ipi_venda", em.chave)
        saldo = _por_conta(env, st_ipi)
        assert saldo["2.1.01.005.003"] == D("-50.00") and "2.1.01.005.015" not in saldo              # ST fora do DAS; IPI no DAS


def test_regras_ibs_cbs_semeadas_com_contas(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        for codigo, debito, credito in (("ibs_venda", "3.2.03.001.008", "2.1.01.005.018"),
                                        ("cbs_venda", "3.2.03.001.009", "2.1.01.005.019")):
            d, c = R.contas_da_regra(env, codigo)
            assert (d.codigo, c.codigo) == (debito, credito)


# --------------------------------------------------------------------------- cancelamento: prazo
def _doc_prazo(documento, dh_emi, dh_recbto):
    xml = (f"<nfeProc><NFe><infNFe><ide><dhEmi>{dh_emi}</dhEmi></ide></infNFe></NFe>"
           f"<protNFe><infProt><dhRecbto>{dh_recbto}</dhRecbto></infProt></protNFe></nfeProc>")
    return SimpleNamespace(documento=documento, xml_autorizado=xml, company_id=None)


def test_prazo_cancelamento_nfe_24h_nfce_30min_am_da_emissao(make_env):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET uf = 'RO' WHERE id = %s", (env.company_id,))
        nfe = _doc_prazo("nfe", "2026-11-30T10:00:00-04:00", "2026-11-30T10:05:00-04:00")
        assert C.prazo_limite(env, nfe) == dt.datetime(2026, 12, 1, 10, 5, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
        assert C.dentro_do_prazo(env, nfe, dt.datetime(2026, 12, 1, 14, 0, tzinfo=dt.timezone.utc)) is True
        assert C.dentro_do_prazo(env, nfe, dt.datetime(2026, 12, 1, 15, 0, tzinfo=dt.timezone.utc)) is False
        nfce = _doc_prazo("nfce", "2026-11-30T10:00:00-04:00", "2026-11-30T10:20:00-04:00")
        assert C.prazo_limite(env, nfce) == dt.datetime(2026, 11, 30, 10, 50,
                                                        tzinfo=dt.timezone(dt.timedelta(hours=-4)))   # RO: da autorização
        env.conn.execute("UPDATE core_company SET uf = 'AM' WHERE id = %s", (env.company_id,))
        assert C.prazo_limite(env, nfce) == dt.datetime(2026, 11, 30, 10, 30,
                                                        tzinfo=dt.timezone(dt.timedelta(hours=-4)))   # AM: da emissão
        assert C.prazo_limite(env, _doc_prazo("cte", "2026-11-30T10:00:00-04:00", "2026-11-30T10:05:00-04:00")) is None


# --------------------------------------------------------------------------- cancelamento: rejeição e guardas
@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")


def _sefaz_rejeita(monkeypatch, assinador, cstat=501):  # noqa: F811
    corpo = (f'<retEnvEvento xmlns="{NS}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb><verAplic>x</verAplic>'
             f'<cOrgao>11</cOrgao><cStat>128</cStat><xMotivo>Lote de Evento Processado</xMotivo>'
             f'<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>x</verAplic><cOrgao>11</cOrgao>'
             f'<cStat>{cstat}</cStat><xMotivo>Rejeicao: Prazo de cancelamento superior ao previsto na Legislacao</xMotivo>'
             f'<chNFe>{CHAVE}</chNFe><tpEvento>110111</tpEvento><xEvento>Cancelamento</xEvento><nSeqEvento>1</nSeqEvento>'
             f'</infEvento></retEvento></retEnvEvento>')

    def h(req):
        return httpx.Response(200, text='<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
                                        f'<r>{corpo}</r></s:Body></s:Envelope>')

    sessao = httpx.Client(transport=httpx.MockTransport(h))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    monkeypatch.setattr(FS, "ClienteSoap", lambda s: ClienteSoap(s, dormir=lambda x: None))


def test_cancelamento_rejeitado_fora_do_prazo_registra_e_explica(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz_rejeita(monkeypatch, assinador)
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET uf = 'RO' WHERE id = %s", (env.company_id,))
        doc = _nota(env, ambiente=2)                                  # autorizada em 30/11: prazo de 24 h vencido
        with pytest.raises(ErroRejeicao) as exc:
            FS.cancelar_documento(env, doc, "Cancelamento por erro de digitacao na nota")
        assert "prazo de cancelamento (24 h da autorização)" in str(exc.value)
        assert "devolução" in str(exc.value) and "continua autorizada" in str(exc.value)
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "autorizada"          # nada baixado
        tent = env["fiscal.tentativa"].search(Filter.and_(Filter.eq("chave", CHAVE),
                                                          Filter.eq("etapa", "cancelamento")), limit=5)
        assert [t.cstat for t in tent] == [501]                                          # rastro da recusa
        ev = env["fiscal.evento"].search(Filter.and_(Filter.eq("chave", CHAVE),
                                                     Filter.eq("tp_evento", "110111")), limit=5)
        assert [e.cstat for e in ev] == [501]


def test_cancelamento_de_cte_nao_vai_pelo_caminho_da_nfe(make_env):
    with make_env("A") as env:
        doc = _nota(env, documento="cte", modelo=57)
        with pytest.raises(ErroFiscal, match="não é feito por este caminho"):
            FS.cancelar_documento(env, doc, "Cancelamento por erro de digitacao no conhecimento")


def test_fatura_acha_nota_pelo_vinculo_e_exige_justificativa(make_env, monkeypatch):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        import uuid

        doc = _nota(env, origem_modelo="pos.venda", origem_id=str(uuid.uuid4()))          # NFC-e/NF-e do PDV
        fatura = env["fin.movimento"].create({"tipo": "venda", "estado": "lancado", "data": COMPETENCIA,
                                              "emitido_id": doc.id})
        with pytest.raises(F.FaturaErro, match="15 a 255 caracteres"):
            F._cancelar_notas_fiscais(env, fatura, "curto")
        chamadas = []
        monkeypatch.setattr(FS, "cancelar_documento",
                            lambda env_, doc_, texto, **kw: chamadas.append((doc_.id, texto)))
        F._cancelar_notas_fiscais(env, fatura, "Cancelamento por erro de digitacao na venda")
        assert chamadas == [(doc.id, "Cancelamento por erro de digitacao na venda")]
        lancamento = env["fin.movimento"].create({"tipo": "lancamento", "estado": "lancado", "data": COMPETENCIA,
                                                  "emitido_id": doc.id})
        F._cancelar_notas_fiscais(env, lancamento, "Cancelamento por erro de digitacao na venda")
        assert len(chamadas) == 1                                                         # lançamento não cancela nota

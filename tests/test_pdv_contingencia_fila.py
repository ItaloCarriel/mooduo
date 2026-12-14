"""PDV E5/E6 (plano do PDV .exe, parecer do Fiscal): contingência offline da NFC-e e fila de transmissão.

Cobre: QR offline do manual v5.0 (hex minúsculo, sem CPF); dhEmi/dhCont no fuso fiscal da empresa; venda recuperada
(offline, reenviada depois) sai com a hora atual e a data original no infCpl, nunca dhEmi retroativo (rejeição 704,
orientação do Fiscal), enquanto a tpEmis 9 gerada no momento da venda mantém a data da venda até a autorização; falha
da NFC-e visível (sem ``except: pass``); relógio do caixa fora de 5 min fica ressalvado; alerta de 12 h e vencimento de 24 h; reinício no meio da fila não duplica; 539
para a nota; cancelamento de contingência vai para a fila; DANFE em contingência com as 2 linhas em 2 lugares e a
via do estabelecimento; ``infRespTec`` da configuração. Nada vai para a SEFAZ: tudo é simulado.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import uuid
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import httpx
import pytest
from lxml import etree

from mooduo import clock
from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import fila as FILA
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import events
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap, PoliticaRetentativa
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter
from mooduo.web import app as _app  # noqa: F401 — carrega as rotas antes de pdv_nfce_web (import circular)

from .test_fiscal_faturamento import assinador, lote, preparar, resposta_soap  # noqa: F401
from .test_fiscal_nfe import prot
from .test_pdv_fluxo import _forma, _loja
from .test_pdv_nfce import NS_NFE, nao_consta

EM = dt.date(2026, 11, 19)          # pacote de leiaute dos testes (PL_010h)
MANAUS = ZoneInfo("America/Manaus")


# ------------------------------------------------------------------ SEFAZ simulada
class Sefaz:
    """Simulador: responde consulta (217 ou autorizada) e autorização, e pode falhar a rede ou devolver um cStat."""

    def __init__(self):
        self.chamadas: list[tuple[str, str]] = []
        self.autorizadas: set[str] = set()
        self.fora = False
        self.perder_resposta = False          # autoriza e "perde" a resposta (timeout depois de processar)
        self.cstat_lote: dict[str, int] = {}  # chave -> cStat do protocolo (539, 108...)
        self.paralisada: int | None = None    # 108/109 para toda nota normal (tpEmis 1)
        self.consulta_fora = False            # só a consulta sem rede
        self.envio_normal_cai: str | None = None   # "depois": a SEFAZ autoriza a normal e a resposta se perde;
        #                                           "antes": a normal não chega à SEFAZ
        self.eventos: list[tuple[str, str, str]] = []      # (tpEvento, chave, chNFeRef) aceitos
        self.inutilizacoes: list[tuple[int, int, int]] = []  # (série, nNFIni, nNFFin) homologadas
        self.evento_cstat: int | None = None               # recusa o evento com este cStat
        self.inutilizacao_cstat: int | None = None
        self.consulta_cstat: int | None = None             # R4-a: consulta responde este cStat, sem protNFe

    def handler(self, req):
        arvore = etree.fromstring(req.content)
        if arvore.xpath("//*[local-name()='consSitNFe']"):
            chave = arvore.xpath("string(//*[local-name()='chNFe'])")
            self.chamadas.append(("consulta", chave))
            if self.fora or self.consulta_fora:
                raise httpx.ConnectError("sem rede")
            if self.consulta_cstat:
                return resposta_soap(
                    f'<retConsSitNFe xmlns="{NS_NFE}" versao="4.00"><tpAmb>2</tpAmb><verAplic>SVRS</verAplic>'
                    f'<cStat>{self.consulta_cstat}</cStat><xMotivo>Retorno sem protocolo</xMotivo><cUF>11</cUF>'
                    f'<dhRecbto>2026-11-19T10:00:05-04:00</dhRecbto><chNFe>{chave}</chNFe></retConsSitNFe>')
            if chave in self.autorizadas:
                return resposta_soap(
                    f'<retConsSitNFe xmlns="{NS_NFE}" versao="4.00"><tpAmb>2</tpAmb><verAplic>SVRS</verAplic>'
                    f'<cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo><cUF>11</cUF>'
                    f'<dhRecbto>2026-11-19T10:00:05-04:00</dhRecbto><chNFe>{chave}</chNFe>{prot(chave)}'
                    f'</retConsSitNFe>')
            return resposta_soap(nao_consta(chave))
        if arvore.xpath("//*[local-name()='envEvento']"):
            chave = arvore.xpath("string(//*[local-name()='chNFe'])")
            self.chamadas.append(("evento", chave))
            if self.fora:
                raise httpx.ConnectError("sem rede")
            cstat = self.evento_cstat or 135
            if cstat == 135:
                self.eventos.append((arvore.xpath("string(//*[local-name()='tpEvento'])"), chave,
                                     arvore.xpath("string(//*[local-name()='chNFeRef'])")))
            return resposta_soap(
                f'<retEnvEvento xmlns="{NS_NFE}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb><verAplic>x</verAplic>'
                f'<cOrgao>13</cOrgao><cStat>128</cStat><xMotivo>Lote de Evento Processado</xMotivo>'
                f'<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>x</verAplic><cOrgao>13</cOrgao>'
                f'<cStat>{cstat}</cStat><xMotivo>Evento</xMotivo><nProt>913260000000009</nProt></infEvento>'
                f'</retEvento></retEnvEvento>')
        if arvore.xpath("//*[local-name()='inutNFe']"):
            self.chamadas.append(("inutilizacao", ""))
            if self.fora:
                raise httpx.ConnectError("sem rede")
            cstat = self.inutilizacao_cstat or 102
            if cstat == 102:
                self.inutilizacoes.append((int(arvore.xpath("string(//*[local-name()='serie'])")),
                                           int(arvore.xpath("string(//*[local-name()='nNFIni'])")),
                                           int(arvore.xpath("string(//*[local-name()='nNFFin'])"))))
            return resposta_soap(
                f'<retInutNFe xmlns="{NS_NFE}" versao="4.00"><infInut><tpAmb>2</tpAmb><verAplic>x</verAplic>'
                f'<cStat>{cstat}</cStat><xMotivo>Inutilizacao</xMotivo><cUF>13</cUF></infInut></retInutNFe>')
        chave = arvore.xpath("string(//*[local-name()='infNFe']/@Id)")[3:]
        self.chamadas.append(("autorizacao", chave))
        if self.envio_normal_cai == "antes" and chave[34] == "1":
            raise httpx.ConnectError("não chegou à SEFAZ")
        if self.fora:
            raise httpx.ConnectError("sem rede")
        cstat = self.cstat_lote.get(chave) or (self.paralisada if chave[34] == "1" else None)
        if cstat in (108, 109):
            return resposta_soap(
                f'<retEnviNFe xmlns="{NS_NFE}" versao="4.00"><tpAmb>2</tpAmb><verAplic>SVRS</verAplic>'
                f'<cStat>{cstat}</cStat><xMotivo>Servico Paralisado Momentaneamente</xMotivo><cUF>11</cUF>'
                f'<dhRecbto>2026-11-19T10:00:05-04:00</dhRecbto></retEnviNFe>')
        if not cstat and chave not in self.autorizadas and any(
                a[6:34] == chave[6:34] for a in self.autorizadas):
            cstat = 539                       # R2-1: mesma série/nº (mesmo CNPJ e modelo) já autorizada com outra chave
        if cstat:
            return resposta_soap(lote(chave, cstat, "Rejeicao: Duplicidade de NF-e com diferenca na Chave de Acesso"))
        self.autorizadas.add(chave)
        if self.envio_normal_cai == "depois" and chave[34] == "1":
            raise httpx.ReadTimeout("resposta perdida")
        if self.perder_resposta:
            raise httpx.ReadTimeout("resposta perdida")
        return resposta_soap(lote(chave))

    def enviadas(self):
        return [c for s, c in self.chamadas if s == "autorizacao"]


@pytest.fixture()
def sefaz_sim(monkeypatch, assinador):  # noqa: F811
    sim = Sefaz()
    soap = ClienteSoap(httpx.Client(transport=httpx.MockTransport(sim.handler)), PoliticaRetentativa(tentativas=1),
                       dormir=lambda _s: None)
    monkeypatch.setattr(FS, "ClienteSoap", lambda sessao, *a, **k: soap)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, soap.sessao, 2, None))
    monkeypatch.setattr(FS, "credenciais_nfce", lambda env, uf, amb: (
        "CSC-DE-TESTE", "1", "https://exemplo.sefaz.test/nfce/qrcode", "https://exemplo.sefaz.test/nfce/consulta"))
    original = FT.emitir_venda_pdv
    monkeypatch.setattr(FT, "emitir_venda_pdv", lambda *a, **k: original(*a, **{"em": EM, **k}))
    yield sim
    FS._OFFLINE_ATE.clear()


def _habilitar(env):
    env.conn.execute("UPDATE core_company SET fiscal_emite_nfce = true WHERE id=%s", (env.company_id,))


def _venda_paga(env, prod, caixa, qtd="1"):
    venda = S.venda_do_caixa(env, caixa.id)
    S.incluir_item(env, venda.id, prod.id, D(qtd))
    total = S.totais(env, venda.id)["total_liquido"]
    dinheiro = _forma(env, "dinheiro", "Dinheiro")
    S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": str(total), "valor_recebido": str(total)}])
    return env["pos.venda"].browse([venda.id])


def _em_contingencia(env, prod, caixa, sim, n=1):
    """``n`` vendas emitidas com a SEFAZ fora: NFC-e em contingência na fila."""
    env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
    sim.fora = True
    docs = []
    for _ in range(n):
        venda = _venda_paga(env, prod, caixa)
        r = FT.emitir_venda_pdv(env, venda.id)
        assert r.situacao == "contingencia"
        docs.append(env["fiscal.emitido"].search(Filter.eq("chave", r.chave), limit=1))
    sim.fora = False
    sim.chamadas.clear()                 # só conta o que a fila transmitir daqui em diante
    FS._OFFLINE_ATE.clear()
    return docs


def _item(env, chave):
    return env["fiscal.fila_nfce"].search(Filter.eq("chave", chave), limit=1)


def _tag(xml: str, nome: str) -> str:
    return etree.fromstring(xml.encode()).xpath(f"string(//*[local-name()='{nome}'])")


# ------------------------------------------------------------------ E5: QR offline (Manual DANFE NFC-e v5.0 §4.4.2)
def test_qr_offline_confere_com_o_exemplo_do_manual_hex_minusculo_e_sem_cpf():
    url = events.qrcode_nfce("28170800156225000131650110000151349562040824", 1, "1",
                             "SEU-CODIGO-CSC-CONTRIBUINTE-36-CARACTERES", "https://qr.test", offline=True,
                             dh_emi="2017-08-02T10:00:00-03:00", v_nf="60.90", dig_val="yzGYhUx1/XYYzksWB+fPR3Qc50c=",
                             cpf_dest="12345678909")
    p = url.split("?p=", 1)[1].split("|")
    assert p[:6] == ["28170800156225000131650110000151349562040824", "2", "1", "02", "60.90",
                     "797a4759685578312f5859597a6b7357422b6650523351633530633d"]
    assert p[6] == "1" and "12345678909" not in url
    assert p[7] == "4615A93BB0D7C4E780F8D30EE77EDD5BA55C7D66"          # hash do manual


# ------------------------------------------------------------------ E5: fuso fiscal da empresa (Docker em UTC)
@pytest.mark.parametrize("fuso,offset", [("America/Manaus", "-04:00"), ("America/Rio_Branco", "-05:00"),
                                         ("America/Belem", "-03:00")])
def test_dhemi_e_dhcont_saem_no_fuso_da_empresa_mesmo_com_o_processo_em_utc(monkeypatch, fuso, offset):
    from .test_fiscal_nfe import nota

    monkeypatch.setenv("TZ", "UTC")
    venda_utc = dt.datetime(2026, 11, 19, 14, 30, tzinfo=dt.timezone.utc)
    nf = nota(emissao=venda_utc, modelo=65, tp_emis=9, contingencia_em=venda_utc - dt.timedelta(minutes=20),
              contingencia_motivo="Sem acesso a internet para autorizacao da NFC-e", fuso=ZoneInfo(fuso))
    nfe, _ = B.montar(nf)
    xml = etree.tostring(nfe, encoding="unicode")
    dh_emi, dh_cont = _tag(xml, "dhEmi"), _tag(xml, "dhCont")
    assert dh_emi.endswith(offset) and dh_cont.endswith(offset)
    assert dt.datetime.fromisoformat(dh_emi) == venda_utc                      # o mesmo instante, só o offset muda
    assert dt.datetime.fromisoformat(dh_cont) == venda_utc - dt.timedelta(minutes=20)


def test_xjust_curta_e_recusada():
    from .test_fiscal_nfe import nota

    nf = nota(modelo=65, tp_emis=9, contingencia_em=dt.datetime(2026, 11, 19, 10, tzinfo=MANAUS),
              contingencia_motivo="sem rede")
    with pytest.raises(ValueError, match="15 a 256"):
        B.montar(nf)


# ------------------------------------------------------------------ E5: venda recuperada x contingência no momento da venda
# Orientação do Fiscal Mooduo: venda recuperada (offline, reenviada depois, sem NFC-e gerada no momento da venda)
# NUNCA sai com dhEmi retroativo (rejeição 704): NFC-e normal com a hora atual e a data original no infCpl. A data
# da venda só vale para a contingência tpEmis 9 gerada de fato no momento da venda.
AGORA_EMISSAO = dt.datetime(2026, 11, 19, 12, tzinfo=MANAUS)   # "agora" da emissão nos testes (em=EM fixa 12:00)


def _ctx_do_teste(monkeypatch, env):
    """``emitir_da_venda`` abre a própria transação; no teste ela usa o env do teste (nada é gravado de verdade)."""
    from mooduo.web import pdv_nfce_web

    monkeypatch.setattr(pdv_nfce_web, "env_of", lambda ctx: contextlib.nullcontext(env))
    return {"user": {"id": env.user_id}, "company_id": env.company_id, "company_ids": [env.company_id]}


def _venda_offline(caixa, sessao, prod, forma, *, criado_em, relogio=None, offline_desde=None, total="50.00"):
    return {"uuid": str(uuid.uuid4()), "caixa_id": str(caixa.id), "sessao_id": str(sessao.id),
            "criado_em": criado_em.isoformat(), "relogio_caixa": (relogio or clock.now()).isoformat(),
            "offline_desde": offline_desde.isoformat() if offline_desde else None,
            "itens": [{"produto_id": str(prod.id), "quantidade": "1", "preco_unitario": total}],
            "pagamentos": [{"forma_id": str(forma.id), "valor": total, "valor_recebido": total}]}


def _sincronizada(env, monkeypatch, sim, *, sefaz_fora: bool, fechar_sessao: bool = False):
    from mooduo.web.pdv_web import _nfce_da_venda_offline

    _habilitar(env)
    _ped, prod = preparar(env)
    env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
    caixa, sessao, _p = _loja(env)
    env.conn.execute("UPDATE fin_sessao_caixa SET aberta_em = now() - interval '4 hours' WHERE id=%s", (sessao.id,))
    if fechar_sessao:
        env.conn.execute("UPDATE fin_sessao_caixa SET estado='fechada', fechada_em = now() - interval '1 hour' "
                         "WHERE id=%s", (sessao.id,))
    dinheiro = _forma(env, "dinheiro", "Dinheiro")
    vendida = clock.now().replace(microsecond=0) - dt.timedelta(hours=2, minutes=13)
    dados = _venda_offline(caixa, sessao, prod, dinheiro, criado_em=vendida,
                           offline_desde=vendida - dt.timedelta(minutes=7))
    sim.fora = sefaz_fora
    r = S.sincronizar_venda(env, dados)
    res = _nfce_da_venda_offline(_ctx_do_teste(monkeypatch, env), r, dados)
    venda = env["pos.venda"].browse([uuid.UUID(r["venda_id"])])
    doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id]) if venda.documento_fiscal_id else None
    return vendida, r, res, venda, doc


def _info_cpl_tem_a_data_da_venda(env, xml, vendida):
    inf = _tag(xml, "infCpl")
    assert f"Venda realizada em {vendida.astimezone(MANAUS):%d/%m/%Y %H:%M}" in inf
    assert "por falha de conexao do caixa" in inf


def test_venda_recuperada_sai_nfce_normal_com_hora_atual_e_data_original_no_infcpl(make_env, monkeypatch, sefaz_sim):
    with make_env("A") as env:
        vendida, r, res, venda, doc = _sincronizada(env, monkeypatch, sefaz_sim, sefaz_fora=False, fechar_sessao=True)
        assert r["recuperada"] and res["ok"] is True and res["mensagem"] == "NFC-e autorizada."
        assert venda.paga_em == vendida and venda.vendida_em == vendida      # o caixa/relatório guardam a hora real
        assert doc.situacao == "autorizada" and doc.tp_emis == 1 and doc.chave[34] == "1"
        xml = doc.xml_autorizado or doc.xml_assinado
        dh_emi = dt.datetime.fromisoformat(_tag(xml, "dhEmi"))
        assert dh_emi == AGORA_EMISSAO and dh_emi != vendida                  # nunca retroativo (rejeição 704)
        assert _tag(xml, "tpEmis") == "1" and "dhCont" not in xml and "xJust" not in xml
        _info_cpl_tem_a_data_da_venda(env, xml, vendida)
        assert not _item(env, doc.chave)                                      # autorizada: não entra na fila


def test_venda_recuperada_com_sefaz_fora_fica_pendente_e_nunca_sai_tpemis_9(make_env, monkeypatch, sefaz_sim):
    """B1 (Fiscal, revisão do PR #205): o servidor nunca gera tpEmis 9 para a venda recuperada. Sem SEFAZ, a venda
    fica pendente de documento fiscal; quando a SEFAZ volta, sai NFC-e normal (tpEmis 1) com a hora da emissão."""
    with make_env("A") as env:
        vendida, _r, res, venda, doc = _sincronizada(env, monkeypatch, sefaz_sim, sefaz_fora=True)
        assert res["ok"] is False and "Pendente de documento fiscal" in res["mensagem"]
        assert not doc or doc.situacao != "contingencia"
        assert not env["fiscal.emitido"].search(Filter.eq("tp_emis", 9))
        assert not env["fiscal.fila_nfce"].search(Filter.eq("estado", "contingencia"))
        venda = env["pos.venda"].browse([venda.id])
        assert venda.estado == "paga" and "Pendente de documento fiscal" in (venda.pendencia_fiscal or "")
        # a SEFAZ volta e a nota é emitida (botão do cupom): NFC-e normal com a hora da emissão
        sefaz_sim.fora = False
        FS._fechar_janela(env.company_id)
        from mooduo.web import pdv_nfce_web

        ok, msg = pdv_nfce_web.emitir_da_venda(_ctx_do_teste(monkeypatch, env), venda.id, automatico=False)
        assert ok is True and msg == "NFC-e autorizada."
        venda = env["pos.venda"].browse([venda.id])
        doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id])
        assert doc.situacao == "autorizada" and doc.tp_emis == 1 and doc.chave[34] == "1"
        xml = doc.xml_autorizado
        assert dt.datetime.fromisoformat(_tag(xml, "dhEmi")) == AGORA_EMISSAO
        inf = _tag(xml, "infCpl")
        assert f"Venda realizada em {vendida.astimezone(MANAUS):%d/%m/%Y %H:%M}" in inf
        assert "NFC-e emitida em 19/11/2026 12:00 por falha de conexao do caixa" in inf
        assert not (venda.pendencia_fiscal or "")


def test_venda_recuperada_nao_usa_a_janela_de_contingencia_de_180_s(make_env, monkeypatch, sefaz_sim):
    with make_env("A") as env:
        FS._abrir_janela(env.company_id)                  # outra nota falhou há pouco
        try:
            _v, _r, res, _venda, doc = _sincronizada(env, monkeypatch, sefaz_sim, sefaz_fora=False)
        finally:
            FS._fechar_janela(env.company_id)
        assert res["ok"] is True and doc.tp_emis == 1 and doc.situacao == "autorizada"


def test_contingencia_gerada_no_momento_da_venda_mantem_a_data_da_venda_ate_a_autorizacao(make_env, sefaz_sim):
    """O outro caso: o servidor vendeu com a SEFAZ fora e gerou a tpEmis 9 NA HORA. Essa data é a da venda e
    vale até a autorização, mesmo transmitida horas depois (a SEFAZ aceita até o prazo da contingência)."""
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        dh_emi = _tag(doc.xml_assinado, "dhEmi")
        assert dt.datetime.fromisoformat(dh_emi) == AGORA_EMISSAO and doc.tp_emis == 9
        assert "Venda realizada em" not in (_tag(doc.xml_assinado, "infCpl") or "")
        feitos = FS.autorizar_contingencias(env, em=EM)
        assert [f.chave for f in feitos] == [doc.chave]                       # a mesma chave, sem reemitir
        autorizado = env["fiscal.emitido"].browse([doc.id])
        assert autorizado.situacao == "autorizada" and _tag(autorizado.xml_autorizado, "dhEmi") == dh_emi
        assert _tag(autorizado.xml_autorizado, "tpEmis") == "9"


def test_falha_da_nfce_da_venda_offline_fica_visivel_e_nao_e_engolida(make_env, monkeypatch, sefaz_sim):
    from mooduo.web import pdv_nfce_web
    from mooduo.web.pdv_web import _nfce_da_venda_offline

    def quebra(*_a, **_k):
        raise RuntimeError("certificado ilegível")

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
        caixa, sessao, _p = _loja(env)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        dados = _venda_offline(caixa, sessao, prod, dinheiro, criado_em=clock.now() - dt.timedelta(minutes=3))
        r = S.sincronizar_venda(env, dados)
        ctx = _ctx_do_teste(monkeypatch, env)
        monkeypatch.setattr(FT, "emitir_venda_pdv", quebra)
        res = _nfce_da_venda_offline(ctx, r, dados)
        assert res["ok"] is False and "certificado ilegível" in res["mensagem"]
        venda = env["pos.venda"].browse([uuid.UUID(r["venda_id"])])
        assert "certificado ilegível" in (venda.pendencia_fiscal or "")
        d = pdv_nfce_web.dados_fiscais(env, venda)                 # o cupom mostra a pendência
        assert d["estado"] == "pendente_documento" and "certificado ilegível" in d["motivo"]   # R3-c


def test_relogio_do_caixa_adiantado_6_min_nao_vira_hora_da_venda_e_fica_ressalvado(make_env, monkeypatch, sefaz_sim):
    from mooduo.web.pdv_web import _nfce_da_venda_offline

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
        caixa, sessao, _p = _loja(env)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        adiantado = (clock.now() + dt.timedelta(minutes=6)).replace(microsecond=0)
        dados = _venda_offline(caixa, sessao, prod, dinheiro, criado_em=adiantado, relogio=adiantado)
        r = S.sincronizar_venda(env, dados)
        assert "adiantado" in r["aviso_relogio"] and r["vendida_em"] is None
        res = _nfce_da_venda_offline(_ctx_do_teste(monkeypatch, env), r, dados)
        assert res["ok"] is True and "adiantado" in res["mensagem"]       # a nota sai (hora atual) com o aviso
        venda = env["pos.venda"].browse([uuid.UUID(r["venda_id"])])
        assert venda.paga_em != adiantado and "Hora da venda não confirmada" in venda.aviso_sincronizacao
        doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id])
        assert dt.datetime.fromisoformat(_tag(doc.xml_autorizado, "dhEmi")) == AGORA_EMISSAO
        assert "relogio divergente" in _tag(doc.xml_autorizado, "infCpl")


def test_relogio_dentro_de_5_min_passa():
    agora = dt.datetime(2026, 12, 7, 15, tzinfo=dt.timezone.utc)
    assert S.conferir_relogio(agora - dt.timedelta(minutes=1), agora + dt.timedelta(minutes=4), None, agora) is None
    assert "atrasado" in S.conferir_relogio(agora, agora - dt.timedelta(minutes=6), None, agora)


# ------------------------------------------------------------------ E6: fila — prazos
def test_alerta_de_12_h_e_vencimento_de_24_h(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        d1, d2 = _em_contingencia(env, prod, caixa, sefaz_sim, n=2)
        i1, i2 = _item(env, d1.chave), _item(env, d2.chave)
        agora = max(i1.dh_emi, i2.dh_emi)
        assert FILA.alerta(env, agora=agora + dt.timedelta(hours=1))["nivel"] == "info"
        a = FILA.alerta(env, agora=i1.dh_emi + dt.timedelta(hours=12, minutes=1))
        assert a["nivel"] == "alerta" and a["em_alerta"] == 2 and "12 h" in a["texto"]
        assert _item(env, d1.chave).alertado_em                          # registrado na primeira vez
        v = FILA.alerta(env, agora=i1.dh_emi + dt.timedelta(hours=24, minutes=1))
        assert v["nivel"] == "vencida" and v["vencidas"] == 2 and "24 h" in v["texto"]
        assert v["prazo_em"] == min(i1.dh_emi, i2.dh_emi) + dt.timedelta(hours=24)


def test_painel_do_caixa_mostra_o_alerta_da_fila(make_env, sefaz_sim):
    from mooduo.web import pdv_web
    from mooduo.web.app import templates

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        env.conn.execute("UPDATE fiscal_fila_nfce SET dh_emi = now() - interval '13 hours' WHERE chave=%s", (doc.chave,))
        ctx = {"user": {"id": env.user_id}, "company_id": env.company_id, "company_ids": [env.company_id]}
        dados = pdv_web._dados_caixa(env, ctx, str(caixa.id))
        assert dados["alerta_fila"]["nivel"] == "alerta"
        html = templates.get_template("pdv_caixa_painel.html").render({"d": dados, "request": None})
        assert 'data-alerta-fila="alerta"' in html and "mais de 12 h" in html


# ------------------------------------------------------------------ E6: fila — transmissão idempotente
def test_reinicio_no_meio_da_fila_nao_duplica_nem_perde_nota(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        sefaz_sim.perder_resposta = True              # a SEFAZ autoriza, mas o servidor cai antes de gravar
        assert FS.autorizar_contingencias(env, em=EM) == []
        item = _item(env, doc.chave)
        assert item.estado == "contingencia" and item.tentativas == 1 and item.proxima_tentativa_em
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "contingencia"
        sefaz_sim.perder_resposta = False
        env.conn.execute("UPDATE fiscal_fila_nfce SET proxima_tentativa_em = NULL WHERE id=%s", (item.id,))
        feitos = FS.autorizar_contingencias(env, em=EM)        # depois do "reinício": consulta e adota
        assert len(feitos) == 1 and feitos[0].adotado_da_consulta
        assert sefaz_sim.enviadas() == [doc.chave]              # enviada uma vez só
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "autorizada"
        assert _item(env, doc.chave).estado == "autorizada"


def test_539_para_a_nota_e_nao_trava_as_outras_na_ordem_da_serie(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        d1, d2 = _em_contingencia(env, prod, caixa, sefaz_sim, n=2)
        assert d1.numero < d2.numero
        sefaz_sim.cstat_lote[d1.chave] = 539
        feitos = FS.autorizar_contingencias(env, em=EM)
        assert [f.chave for f in feitos] == [d2.chave]
        assert sefaz_sim.enviadas() == [d1.chave, d2.chave]                 # número crescente
        i1 = _item(env, d1.chave)
        assert i1.estado == "ocorrencia" and i1.ultimo_cstat == 539
        FS.autorizar_contingencias(env, em=EM)                               # parada: não reenvia sozinha
        assert sefaz_sim.enviadas().count(d1.chave) == 1


def test_sefaz_paralisada_108_mantem_em_contingencia_com_espera(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        sefaz_sim.cstat_lote[doc.chave] = 108
        assert FS.autorizar_contingencias(env, em=EM) == []
        item = _item(env, doc.chave)
        assert item.estado == "contingencia" and item.ultimo_cstat == 108 and item.proxima_tentativa_em
        antes = len(sefaz_sim.enviadas())
        FS._OFFLINE_ATE.clear()
        assert item.proxima_tentativa_em > clock.now()
        assert FS.autorizar_contingencias(env, em=EM) == []                  # ainda na espera: não reenvia a nota
        assert len(sefaz_sim.enviadas()) == antes


def test_sefaz_paralisada_na_venda_tenta_a_contingencia_antes_da_pendencia(make_env, sefaz_sim):
    """Plano rev 2.10: a pendência de documento fiscal só vale quando nem a contingência offline é possível."""
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
        caixa, _s, _p = _loja(env)
        sefaz_sim.paralisada = 108
        venda = _venda_paga(env, prod, caixa)
        r = FT.emitir_venda_pdv(env, venda.id)
        assert r.situacao == "contingencia" and r.chave[34] == "9"
        venda = env["pos.venda"].browse([venda.id])
        assert not (venda.pendencia_fiscal or "")
        doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id])
        assert doc.tp_emis == 9 and _item(env, doc.chave).estado == "contingencia"
        FS._fechar_janela(env.company_id)


def test_sem_certificado_nem_contingencia_e_possivel_e_a_venda_fica_pendente(make_env, monkeypatch, sefaz_sim):
    from mooduo.web import pdv_nfce_web
    from mooduo.addons.mooduo_dfe.sefaz.certificado import ErroCertificado

    def sem_a1(env, doc):
        raise ErroCertificado("certificado A1 vencido")

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
        caixa, _s, _p = _loja(env)
        venda = _venda_paga(env, prod, caixa)
        monkeypatch.setattr(FS, "contexto_emissao", sem_a1)
        ok, msg = pdv_nfce_web.emitir_da_venda(_ctx_do_teste(monkeypatch, env), venda.id, automatico=True)
        assert ok is False and "vencido" in msg
        venda = env["pos.venda"].browse([venda.id])
        assert venda.estado == "paga" and "vencido" in venda.pendencia_fiscal            # a venda não é bloqueada
        assert pdv_nfce_web.dados_fiscais(env, venda)["motivo"].startswith("Pendente de documento fiscal")
        assert sefaz_sim.chamadas == []


# ------------------------------------------------------------------ E5: cancelamento de contingência entra na fila
def test_cancelar_contingencia_nao_baixa_local_transmite_e_cancela_depois(make_env, monkeypatch, sefaz_sim):
    from .test_pdv_fluxo import _liberar

    enviados = []

    def falso_cancelar(*_a, **kw):
        enviados.append(kw)
        return 135, "Evento registrado e vinculado a NF-e", "135260000000001", b"<evt/>"

    monkeypatch.setattr(events, "cancelar", falso_cancelar)
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        venda = env["pos.venda"].search(Filter.eq("documento_fiscal_id", doc.id), limit=1)
        _liberar(monkeypatch)
        sefaz_sim.fora = True
        S.cancelar(env, venda.id, "Cliente desistiu logo depois de pagar.")
        doc = env["fiscal.emitido"].browse([doc.id])
        assert doc.situacao == "contingencia"                                 # não é baixada localmente
        item = _item(env, doc.chave)
        assert item.cancelamento_estado == "pendente" and item.cancelar_justificativa
        assert env["pos.venda"].browse([venda.id]).estado == "cancelada"
        sefaz_sim.fora = False
        FS._OFFLINE_ATE.clear()
        FS.autorizar_contingencias(env, em=EM)
        assert sefaz_sim.enviadas() == [doc.chave]                            # transmitida...
        assert enviados and enviados[0]["chave"] == doc.chave                 # ...e cancelada em seguida
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "cancelada"
        assert _item(env, doc.chave).cancelamento_estado == "feito"


def test_cancelamento_fora_da_janela_vai_para_a_conciliacao(make_env, monkeypatch, sefaz_sim):
    monkeypatch.setattr(events, "cancelar", lambda *a, **k: pytest.fail("não pode cancelar fora da janela"))
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        env.conn.execute("UPDATE core_company SET uf='AM' WHERE id=%s", (env.company_id,))   # AM: 30 min da emissão
        FILA.pedir_cancelamento(env, doc, "Venda desfeita pelo cliente no balcão.")
        item = _item(env, doc.chave)
        FILA.processar(env, em=EM, agora=item.dh_emi + dt.timedelta(minutes=45))
        item = _item(env, doc.chave)
        assert item.estado == "autorizada" and item.cancelamento_estado == "conciliacao"
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "autorizada"


# ------------------------------------------------------------------ E5: rejeição depois que o cliente saiu
def test_contingencia_rejeitada_volta_com_o_mesmo_numero_chave_e_dhemi(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        venda = env["pos.venda"].search(Filter.eq("documento_fiscal_id", doc.id), limit=1)
        dh_emi = _tag(doc.xml_assinado, "dhEmi")
        sefaz_sim.cstat_lote[doc.chave] = 778               # rejeição de negócio qualquer
        FS.autorizar_contingencias(env, em=EM)
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "rejeitada"
        assert _item(env, doc.chave).estado == "rejeitada"
        sefaz_sim.cstat_lote.pop(doc.chave)
        sefaz_sim.fora = True
        r = FT.emitir_venda_pdv(env, venda.id)              # corrigir e transmitir de novo
        assert r.chave == doc.chave and r.situacao == "contingencia"
        novo = env["fiscal.emitido"].browse([doc.id])
        assert novo.numero == doc.numero and _tag(novo.xml_assinado, "dhEmi") == dh_emi
        assert _item(env, doc.chave).estado == "contingencia"


# ------------------------------------------------------------------ E5: DANFE em contingência
def test_danfe_de_contingencia_tem_as_2_linhas_em_2_lugares_e_a_via_do_estabelecimento(make_env, sefaz_sim):
    from mooduo.addons.mooduo_pos_base import impressao as IMP

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        venda = env["pos.venda"].search(Filter.eq("documento_fiscal_id", doc.id), limit=1)
        texto = IMP.texto_nfce(env, venda.id)
        consumidor, estabelecimento = texto.split(IMP.CORTE_PARCIAL)
        for via, rotulo in ((consumidor, "Via Consumidor"), (estabelecimento, "Via Estabelecimento")):
            assert via.count("EMITIDA EM CONTINGENCIA") == 2 and via.count("Pendente de autorizacao") == 2
            assert rotulo in via and "Protocolo de autorizacao" not in via


# ------------------------------------------------------------------ E5: infRespTec
def test_responsavel_tecnico_da_configuracao_vai_no_xml(make_env, sefaz_sim):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        assert FS.responsavel_tecnico(env) is None                       # sem configuração: não vai (como antes)
        set_values(env, {"fiscal.resp_tec_cnpj": "11.222.333/0001-81", "fiscal.resp_tec_contato": "Suporte Mooduo",
                         "fiscal.resp_tec_email": "fiscal@mooduo.test", "fiscal.resp_tec_fone": "(92) 3000-0000"})
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        rt = etree.fromstring(doc.xml_assinado.encode()).xpath("//*[local-name()='infRespTec']")[0]
        assert rt.xpath("string(*[local-name()='CNPJ'])") == "11222333000181"
        assert rt.xpath("string(*[local-name()='fone'])") == "9230000000"


# ------------------------------------------------------------------ rev 2.8 do plano: quem cancela e quem aprova
def test_operador_cancela_a_propria_venda_da_sessao_aberta_e_nao_a_dos_outros(make_env, monkeypatch):
    from .test_pdv_fluxo import _produto

    with make_env("A") as env:
        prod = _produto(env)
        caixa, _s, _p = _loja(env)
        minha = _venda_paga(env, prod, caixa)
        outra = _venda_paga(env, prod, caixa)
        operador = env.conn.execute("SELECT id FROM core_user ORDER BY id LIMIT 1").fetchone()[0]
        minha.write({"usuario_id": operador})
        monkeypatch.setattr(env, "user_id", operador)
        monkeypatch.setattr(S, "_pode", lambda env, perm: False)            # operador sem pode_cancelar
        with pytest.raises(ValueError, match="não pode cancelar"):
            S.cancelar(env, outra.id, "Cliente desistiu logo depois de pagar.")
        S.cancelar(env, minha.id, "Cliente desistiu logo depois de pagar.")
        assert env["pos.venda"].browse([minha.id]).estado == "cancelada"
        monkeypatch.setattr(S, "_pode", lambda env, perm: perm == "pode_cancelar")   # o gerente cancela qualquer uma
        S.cancelar(env, outra.id, "Cliente desistiu logo depois de pagar.")
        assert env["pos.venda"].browse([outra.id]).estado == "cancelada"


def test_aprovacao_da_venda_recuperada_e_do_gerente(make_env, monkeypatch):
    with make_env("A") as env:
        assert S.e_gerente_da_loja(env) is True                             # administrador do sistema
        monkeypatch.setattr(S, "_pode", lambda env, perm: True)             # pode cancelar não basta
        monkeypatch.setattr(S, "e_gerente_da_loja", lambda env: False)
        with pytest.raises(ValueError, match="gerente"):
            S.conciliar_venda_recuperada(env, uuid.uuid4(), "Conferido com o gerente da loja.")


# ------------------------------------------------------------------ B2: normal interrompida antes da contingência
def _docs_da_venda(env, venda):
    return list(env["fiscal.emitido"].search(Filter.and_(Filter.eq("origem_modelo", "pos.venda"),
                                                         Filter.eq("origem_id", str(venda.id))), order="criado_em"))


def _venda_online_interrompida(env, prod, caixa, sim, *, queda: str, consulta_responde: bool):
    """Venda online cuja NFC-e normal (tpEmis 1) foi enviada e ficou sem retorno."""
    env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
    venda = _venda_paga(env, prod, caixa)
    sim.envio_normal_cai = queda
    sim.consulta_fora = not consulta_responde
    r = FT.emitir_venda_pdv(env, venda.id)
    sim.envio_normal_cai = None
    return venda, r


def _normal(env, venda):
    return [d for d in _docs_da_venda(env, venda) if (d.tp_emis or 1) == 1]


def test_b2_normal_autorizada_com_resposta_perdida_e_adotada_pela_consulta_sem_contingencia(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="depois", consulta_responde=True)
        assert r.situacao == "autorizada" and r.chave[34] == "1" and r.adotado_da_consulta
        assert [d.situacao for d in _docs_da_venda(env, venda)] == ["autorizada"]
        assert not env["fiscal.emitido"].search(Filter.eq("tp_emis", 9))
        assert ("consulta", r.chave) in sefaz_sim.chamadas


def _numero(chave: str) -> int:
    return int(chave[25:34])


def test_r3_d_consulta_diz_nao_consta_gera_contingencia_com_numero_novo_e_liga_a_normal(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="antes", consulta_responde=True)
        assert r.situacao == "contingencia" and r.chave[34] == "9"
        normal = _normal(env, venda)
        assert len(normal) == 1 and normal[0].situacao == "assinada"
        assert _numero(r.chave) == _numero(normal[0].chave) + 1 and r.chave[22:25] == normal[0].chave[22:25]
        item = _item(env, r.chave)
        assert item.normal_emitido_id == normal[0].id and item.normal_conferencia == "pendente"


def test_r3_d_sem_rede_para_consultar_gera_contingencia_com_numero_novo_e_marca_a_normal_retorno_desconhecido(
        make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="antes", consulta_responde=False)
        assert r.situacao == "contingencia"
        normal = _normal(env, venda)
        assert len(normal) == 1 and normal[0].situacao == "retorno_desconhecido"
        assert _numero(r.chave) == _numero(normal[0].chave) + 1            # AS 19/16 cl. 11ª §2º I
        item = _item(env, r.chave)
        assert item.normal_emitido_id == normal[0].id and item.normal_conferencia == "pendente"


def _voltar_a_rede(env, sim):
    sim.fora = False
    sim.consulta_fora = False
    FS._fechar_janela(env.company_id)
    env.conn.execute("UPDATE fiscal_fila_nfce SET proxima_tentativa_em = NULL")


AGORA = dt.datetime(2026, 11, 19, 12, 30, tzinfo=MANAUS)     # a normal do teste foi autorizada às 10:00 de 19/11


def test_r3_d_normal_autorizada_com_resposta_perdida_a_contingencia_sai_com_n_mais_1_e_a_normal_recebe_o_110112(
        make_env, sefaz_sim):
    """O caso do Fiscal (rodadas 2 e 3): a normal foi autorizada e a resposta se perdeu. A contingência NÃO reusa o
    número (nada de 539): sai com N+1, é autorizada, e a normal é cancelada por substituição (110112)."""
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="depois", consulta_responde=False)
        normal = _normal(env, venda)[0]
        assert normal.situacao == "retorno_desconhecido" and _numero(r.chave) == _numero(normal.chave) + 1
        _voltar_a_rede(env, sefaz_sim)
        sefaz_sim.chamadas.clear()
        FILA.processar(env, em=EM, agora=AGORA)
        assert r.chave in sefaz_sim.enviadas()                              # a contingência impressa é transmitida
        item = _item(env, r.chave)
        assert item.estado == "autorizada" and item.ultimo_cstat != 539 and item.normal_conferencia == "so_contingencia"
        assert sefaz_sim.eventos == [("110112", normal.chave, r.chave)]     # normal cancelada em favor da contingência
        assert _normal(env, venda)[0].situacao == "cancelada"
        assert env["fiscal.emitido"].browse([item.emitido_id]).situacao == "autorizada"
        assert sefaz_sim.inutilizacoes == []


def test_r3_d_normal_inexistente_na_sefaz_tem_o_numero_inutilizado(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="antes", consulta_responde=False)
        normal = _normal(env, venda)[0]
        _voltar_a_rede(env, sefaz_sim)
        FILA.processar(env, em=EM, agora=AGORA)
        item = _item(env, r.chave)
        assert item.estado == "autorizada" and item.normal_conferencia == "so_contingencia"
        assert sefaz_sim.inutilizacoes == [(int(normal.serie), int(normal.numero), int(normal.numero))]
        assert sefaz_sim.eventos == []
        assert _normal(env, venda)[0].situacao == "inutilizada"


def test_r3_d_contingencia_ainda_na_fila_a_normal_nao_e_cancelada_nem_inutilizada(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="depois", consulta_responde=False)
        _voltar_a_rede(env, sefaz_sim)
        sefaz_sim.cstat_lote[r.chave] = 108                 # a contingência ainda não consegue ser transmitida
        FILA.processar(env, em=EM, agora=AGORA)
        item = _item(env, r.chave)
        assert item.estado == "contingencia" and item.normal_conferencia == "pendente"
        assert sefaz_sim.eventos == [] and sefaz_sim.inutilizacoes == []
        assert _normal(env, venda)[0].situacao == "autorizada"


def test_r3_d_normal_autorizada_ha_mais_de_168_h_vai_para_a_conciliacao_sem_evento(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="depois", consulta_responde=False)
        _voltar_a_rede(env, sefaz_sim)
        FILA.processar(env, em=EM, agora=AGORA + dt.timedelta(hours=170))
        item = _item(env, r.chave)
        assert item.normal_conferencia == "conciliacao" and "168 h" in item.ultimo_erro
        assert sefaz_sim.eventos == [] and _normal(env, venda)[0].situacao == "autorizada"


def test_r3_d_evento_recusado_pela_sefaz_vai_para_a_conciliacao(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="depois", consulta_responde=False)
        _voltar_a_rede(env, sefaz_sim)
        sefaz_sim.evento_cstat = 494
        FILA.processar(env, em=EM, agora=AGORA)
        item = _item(env, r.chave)
        assert item.normal_conferencia == "conciliacao" and "110112" in item.ultimo_erro and "494" in item.ultimo_erro
        assert _normal(env, venda)[0].situacao == "autorizada"


def test_r3_d_inutilizacao_fora_do_prazo_vai_para_a_conciliacao(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="antes", consulta_responde=False)
        _voltar_a_rede(env, sefaz_sim)
        FILA.processar(env, em=EM, agora=dt.datetime(2026, 12, 11, 9, 0, tzinfo=MANAUS))   # depois do dia 10
        item = _item(env, r.chave)
        assert item.normal_conferencia == "conciliacao" and "dia 10" in item.ultimo_erro
        assert sefaz_sim.inutilizacoes == []
        assert _normal(env, venda)[0].situacao == "retorno_desconhecido"   # R4-e: só o rótulo de conciliação


def test_r3_d_so_a_normal_autorizada_e_contingencia_rejeitada_nao_cancela_a_normal(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="depois", consulta_responde=False)
        _voltar_a_rede(env, sefaz_sim)
        sefaz_sim.cstat_lote[r.chave] = 778                 # rejeição de negócio da contingência
        FILA.processar(env, em=EM, agora=AGORA)
        item = _item(env, r.chave)
        assert item.estado == "rejeitada" and item.normal_conferencia == "so_normal"
        assert sefaz_sim.eventos == [] and _normal(env, venda)[0].situacao == "autorizada"


def test_r3_d_sem_rede_nada_e_cancelado_nem_inutilizado_e_a_contingencia_nao_sai(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="depois", consulta_responde=False)
        _voltar_a_rede(env, sefaz_sim)
        sefaz_sim.consulta_fora = True                      # a autorização responderia, a consulta não
        sefaz_sim.chamadas.clear()
        assert FILA.processar(env, em=EM, agora=AGORA) == []
        assert sefaz_sim.enviadas() == [] and sefaz_sim.eventos == [] and sefaz_sim.inutilizacoes == []
        item = _item(env, r.chave)
        assert item.estado == "contingencia" and item.normal_conferencia == "pendente"
        assert item.proxima_tentativa_em is not None
        assert _normal(env, venda)[0].situacao == "retorno_desconhecido"


# ------------------------------------------------------------------ N1: página do navegador com as duas vias
def test_n1_pagina_do_navegador_tem_titulo_danfe_emitente_e_quebra_entre_as_vias(make_env, sefaz_sim):
    from mooduo.addons.mooduo_pos_base import impressao as IMP

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        venda = env["pos.venda"].search(Filter.eq("documento_fiscal_id", doc.id), limit=1)
        html = IMP.pagina_html(env, "nfce", venda.id)
        assert "<title>DANFE NFC-e</title>" in html
        assert "CNPJ" in html and "DANFE NFC-e - Documento Auxiliar" in html
        assert html.count('class="quebra"') == 1 and "page-break-after" in html
        assert "Via Consumidor" in html and "Via Estabelecimento" in html
        assert IMP.CORTE_PARCIAL not in html


def test_n1_cupom_do_navegador_usa_a_pagina_de_impressao_do_servidor():
    from pathlib import Path

    html = Path("mooduo/web/templates/pdv_cupom.html").read_text(encoding="utf-8")
    assert "if (tipoCupom !== 'nfce') { opcoes.navegador" in html


# ------------------------------------------------------------------ NT 2026.005 (#197): pacote da transmissão na fila
def _espiao_validacao(monkeypatch, *, recusar: str | None = None):
    """Registra (pacote, em) de cada validação local antes da transmissão; opcionalmente recusa um pacote."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroSchema

    vistos = []
    original = V.validar_envio

    def espiao(e, *, modelo=55, em=None, pacote=None):
        vistos.append((pacote or matriz.pacote_vigente("nfce" if int(modelo) == 65 else "nfe", em).id, em))
        if recusar and vistos[-1][0] == recusar:
            raise ErroSchema("XML recusado (dublê)", [(7, "campo obrigatório ausente")])
        return original(e, modelo=modelo, em=em, pacote=pacote)

    monkeypatch.setattr(V, "validar_envio", espiao)
    return vistos


def _transmissao_em(monkeypatch, instante_utc: dt.datetime):
    """"Agora" da matriz num instante fixo; a empresa em Manaus e o processo (servidor) em UTC."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz

    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.setattr(clock, "fuso", lambda env=None: MANAUS if env is not None else dt.timezone.utc)
    monkeypatch.setattr(matriz, "agora", lambda fuso=None: instante_utc.astimezone(fuso or dt.timezone.utc))


def test_nt2026005_fila_passa_o_momento_da_transmissao_no_fuso_da_empresa(make_env, monkeypatch, sefaz_sim):
    """03:30 UTC de 14/12 = 23:30 de 13/12 em Manaus: a contingência da fila valida no PL_010h (fuso da empresa),
    não no PL_010i que o fuso do servidor (UTC) escolheria."""
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        vistos = _espiao_validacao(monkeypatch)
        _transmissao_em(monkeypatch, dt.datetime(2026, 12, 14, 3, 30, tzinfo=dt.timezone.utc))
        feitos = FS.autorizar_contingencias(env)                                # sem ``em``: a fila calcula
        assert [f.chave for f in feitos] == [doc.chave]
        assert [p for p, _em in vistos] == ["PL_010h", "PL_010i"]             # vigente (fuso da empresa) + janela
        (_p, em) = vistos[0]
        assert isinstance(em, dt.datetime) and em.utcoffset() == dt.timedelta(hours=-4)
        assert (em.date(), em.hour, em.minute) == (dt.date(2026, 12, 13), 23, 30)


def test_nt2026005_contingencia_recusada_pelo_pacote_da_transmissao_fica_pendente_sem_mexer_no_dhemi(
        make_env, monkeypatch, sefaz_sim):
    """Contingência transmitida depois da virada: se o pacote vigente na transmissão recusar, nada vai à SEFAZ, a nota
    e o item da fila continuam em contingencia com o erro no motivo, e dhEmi e XML ficam como foram assinados."""
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        xml, dh_emi = doc.xml_assinado, _tag(doc.xml_assinado, "dhEmi")
        vistos = _espiao_validacao(monkeypatch, recusar="PL_010i")
        _transmissao_em(monkeypatch, dt.datetime(2026, 12, 15, 13, 0, tzinfo=dt.timezone.utc))   # 15/12 09:00 Manaus
        assert FS.autorizar_contingencias(env) == []
        assert [p for p, _em in vistos] == ["PL_010i"]                          # pacote da transmissão, não o do dhEmi
        # a contingência não foi enviada (nada foi à rede); sobram só as consultas prévias da chave
        assert sefaz_sim.enviadas() == [] and {t for t, _c in sefaz_sim.chamadas} <= {"consulta"}
        doc = env["fiscal.emitido"].browse([doc.id])
        item = _item(env, doc.chave)
        assert doc.situacao == "contingencia" and item.estado == "contingencia"
        for texto in (doc.motivo or "", item.ultimo_erro or ""):
            assert "Pendente: o XML assinado não passou no pacote PL_010i" in texto
            assert "15/12/2026 09:00" in texto
        assert doc.xml_assinado == xml and _tag(doc.xml_assinado, "dhEmi") == dh_emi
        assert item.proxima_tentativa_em                                       # espera antes de revalidar


def test_janela_virada_estrita_volta_para_contingencia_e_tenta_depois_da_janela(make_env, monkeypatch, sefaz_sim):
    """Fiscal (#205, depois do #232): o ErroJanelaVirada é passageiro. Na janela de uma virada estrita a contingência
    não é rejeitada: a nota e o item voltam para contingencia, com o erro no motivo, e a próxima tentativa fica para
    depois do fim da janela (02:00 de 14/12 em Manaus + 1 min). dhEmi e XML não mudam."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroSchema

    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroJanelaVirada   # #232

    assert issubclass(ErroJanelaVirada, ErroSchema) and ErroJanelaVirada.codigo == "janela_virada"

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        xml, dh_emi = doc.xml_assinado, _tag(doc.xml_assinado, "dhEmi")

        def recusa_na_janela(*a, **k):
            raise ErroJanelaVirada("Janela de virada PL_010h/PL_010i: Virada estrita: não foi transmitido.",
                                   [(7, "elemento inesperado")])

        monkeypatch.setattr(T, "autorizar_xml", recusa_na_janela)
        instante = dt.datetime(2026, 12, 14, 4, 30, tzinfo=dt.timezone.utc)   # 14/12 00:30 Manaus
        _transmissao_em(monkeypatch, instante)
        monkeypatch.setattr(clock, "now", lambda: instante)
        assert FS.autorizar_contingencias(env) == []
        assert sefaz_sim.enviadas() == []
        doc = env["fiscal.emitido"].browse([doc.id])
        item = _item(env, doc.chave)
        assert doc.situacao == "contingencia" and item.estado == "contingencia"
        assert "Virada estrita" in (item.ultimo_erro or "")
        assert item.proxima_tentativa_em == dt.datetime(2026, 12, 14, 2, 1, tzinfo=MANAUS)
        assert doc.xml_assinado == xml and _tag(doc.xml_assinado, "dhEmi") == dh_emi


def test_fim_da_janela_de_virada_considera_o_fuso_da_empresa_e_o_de_brasilia():
    acre = ZoneInfo("America/Rio_Branco")
    # 21:30 de 13/12 no Acre = 23:30 BRT: dentro da janela pelo horário de Brasília; fim 02:00 BRT = 00:00 no Acre
    assert FILA._fim_da_janela_de_virada(dt.datetime(2026, 12, 13, 21, 30, tzinfo=acre)) == \
        dt.datetime(2026, 12, 14, 0, 1, tzinfo=acre)
    assert FILA._fim_da_janela_de_virada(dt.datetime(2026, 12, 15, 12, 0, tzinfo=MANAUS)) is None
    assert FILA._fim_da_janela_de_virada(dt.date(2026, 12, 14)) is None


def test_n4_venda_cancelada_nao_emite_nem_retransmite_nfce(make_env, sefaz_sim):
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        env["core.produto"].browse([prod.id]).write({"preco_base": D("50")})
        venda = _venda_paga(env, prod, caixa)
        venda.write({"estado": "cancelada", "justificativa": "Cliente desistiu logo depois de pagar."})
        with pytest.raises(ErroFiscal, match="cancelada"):
            FT.emitir_venda_pdv(env, venda.id)
        assert sefaz_sim.enviadas() == [] and not _docs_da_venda(env, venda)

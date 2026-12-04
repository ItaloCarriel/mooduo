"""NFS-e Nacional, etapa 3 do plano da barbearia: balcão emite só DEPOIS da baixa no caixa, falha da nota não desfaz o
pagamento, emissão automática opcional (desligada por padrão, liga e desliga só nos serviços ``barbearia_*``) e a
conferência "Pronto para emitir?" sem rede. Nenhuma nota real é emitida: o ADN não é chamado em nenhum teste."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import prontidao as P
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroRejeicao
from mooduo.addons.mooduo_service import balcao as BL
from mooduo.addons.mooduo_service import servico as SV
from mooduo.orm import Filter
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)
from tests.test_salao_comissao import salao  # noqa: F401
from tests.test_salao_pagamento import _caixa_aberto, _comanda, _forma, _recepcao


@pytest.fixture(autouse=True)
def _sem_rede(monkeypatch):
    monkeypatch.setattr(FS, "contexto_emissao", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sem rede")))


def _automatica(env, os_):
    env["svc.tipo"].browse([os_.tipo_id]).write({"emite_nfse_automatica": True})


# --------------------------------------------------------------------------- balcão: nota depois da baixa
def test_balcao_emite_so_depois_da_baixa_no_caixa(salao, monkeypatch):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    _automatica(env, os_)
    _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")
    visto = {}

    def emitir(env_, mid, **kw):
        parcelas = list(env_["fin.parcela"].search(Filter.eq("movimento_id", mid)))
        visto["baixadas"] = bool(parcelas) and all(p.situacao != "aberta" for p in parcelas)
        visto["caixa"] = env_["fin.movimento_caixa"].search_count(Filter.eq("tipo", "recebimento"))
        visto["producao"] = kw.get("permitir_producao")
        return type("R", (), {"situacao": "autorizada"})()

    monkeypatch.setattr(FT, "emitir_fatura", emitir)
    st = BL.receber_no_balcao(env, os_.id, [(pix.id, "100.00")], U, "n1")
    assert visto == {"baixadas": True, "caixa": 1, "producao": False}
    assert st["nfse"] == "NFS-e autorizada" and st["saldo"] == D("0.00")


def test_rejeicao_da_nota_nao_desfaz_o_pagamento(salao, monkeypatch):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    _automatica(env, os_)
    _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")

    def rejeita(env_, mid, **kw):
        raise ErroRejeicao("E0312", "Tomador invalido")

    monkeypatch.setattr(FT, "emitir_fatura", rejeita)
    st = BL.receber_no_balcao(env, os_.id, [(pix.id, "100.00")], U, "n2")
    assert "não emitida (E0312)" in st["nfse"] and st["saldo"] == D("0.00")
    os_ = env["svc.ordem"].browse([os_.id])
    assert os_.estado == "fechada"
    ev = [e.descricao for e in env["svc.evento"].search(Filter.and_(Filter.eq("ordem_id", os_.id), Filter.eq("tipo", "nfse")))]
    assert ev and "E0312" in ev[-1]


def test_erro_de_banco_na_nota_desfaz_so_a_nota(salao, monkeypatch):  # noqa: F811
    """Savepoint: um erro de banco no meio da emissão não deixa a transação do pagamento quebrada."""
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    _automatica(env, os_)
    _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")

    def quebra(env_, mid, **kw):
        env_.conn.execute("SELECT 1/0")

    monkeypatch.setattr(FT, "emitir_fatura", quebra)
    st = BL.receber_no_balcao(env, os_.id, [(pix.id, "100.00")], U, "n3")
    assert "não emitida" in st["nfse"]
    os_ = env["svc.ordem"].browse([os_.id])
    parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", os_.movimento_id)))
    assert os_.estado == "fechada" and parcelas and all(p.situacao != "aberta" for p in parcelas)


def test_sem_automatica_o_balcao_nao_tenta_a_nota(salao, monkeypatch):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")
    monkeypatch.setattr(FT, "emitir_fatura", lambda *a, **k: (_ for _ in ()).throw(AssertionError("não devia emitir")))
    st = BL.receber_no_balcao(env, os_.id, [(pix.id, "100.00")], U, "n4")
    assert st["nfse"] is None and st["saldo"] == D("0.00")


def test_receber_sem_emitir_nfse(salao, monkeypatch):  # noqa: F811
    env = salao
    os_ = _comanda(env)
    _automatica(env, os_)
    monkeypatch.setattr(FT, "emitir_fatura", lambda *a, **k: (_ for _ in ()).throw(AssertionError("não devia emitir")))
    SV.receber(env, os_, emitir_nfse=False)
    assert env["svc.ordem"].browse([os_.id]).estado == "fechada"


# --------------------------------------------------------------------------- automática: opcional e desligada
def test_servicos_da_barbearia_nascem_sem_nfse_automatica_e_ligam_so_eles(make_env):
    from mooduo.addons.mooduo_barbearia import models as _m  # noqa: F401
    from mooduo.addons.mooduo_barbearia import servicos as SB
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": "barbearia"})
        SB.garantir_servicos(env)
        outro = env["svc.tipo"].create({"nome": "Conserto", "codigo": "conserto_x"})
        tipos = P.servicos_barbearia(env)
        assert tipos and all(not t.emite_nfse_automatica for t in tipos)       # nasce desligada
        assert all(t.codigo.startswith("barbearia_") for t in tipos)
        assert P.ligar_automatica(env, True) == len(tipos)
        assert all(t.emite_nfse_automatica for t in P.servicos_barbearia(env))
        assert not env["svc.tipo"].browse([outro.id]).emite_nfse_automatica   # outros serviços não mudam
        assert P.ligar_automatica(env, False) == len(tipos)                    # e desliga de novo
        assert all(not t.emite_nfse_automatica for t in P.servicos_barbearia(env))


# --------------------------------------------------------------------------- conferência (sem rede)
def _itens(env, monkeypatch, **cfg):
    base = {"fiscal.ambiente": "homologacao", "fiscal.nfse_serie": 1, "fiscal.nfse_ctribnac": "060101",
            "fiscal.nfse_aliquota_iss": None, "fiscal.nfse_reg_ap_trib_sn": ""}
    base.update(cfg)
    monkeypatch.setattr(P, "_cfg", lambda env_: dict(base))
    monkeypatch.setattr(FS, "ambiente_configurado", lambda env_: 1 if base["fiscal.ambiente"] == "producao" else 2)
    return {i.chave: i for i in P.prontidao_nfse(env)}


def test_conferencia_aponta_o_que_falta(make_env, monkeypatch):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfse=false, regime_tributario='simples_excesso', "
                         "inscricao_municipal=NULL WHERE id=%s", (env.company_id,))
        it = _itens(env, monkeypatch, **{"fiscal.nfse_ctribnac": "0601", "fiscal.nfse_aliquota_iss": "2,5"})
        assert it["habilitacao"].estado == P.FALTA
        assert it["regime"].estado == P.FALTA and "2 ou 3" in it["regime"].detalhe
        assert it["ctribnac"].estado == P.FALTA
        assert it["aliquota"].estado == P.AVISO
        assert it["inscricao_municipal"].estado == P.AVISO
        assert it["ambiente"].estado == P.OK and "Homologação" in it["ambiente"].detalhe
        assert it["certificado"].estado in (P.FALTA, P.OK, P.AVISO)
        assert not P.pronto(list(it.values()))


def test_conferencia_ok_com_excesso_informado_e_producao_avisa(make_env, monkeypatch):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfse=true, regime_tributario='simples_excesso' WHERE id=%s",
                         (env.company_id,))
        it = _itens(env, monkeypatch, **{"fiscal.nfse_reg_ap_trib_sn": "2", "fiscal.ambiente": "producao"})
        assert it["habilitacao"].estado == P.OK and it["regime"].estado == P.OK
        assert it["aliquota"].estado == P.OK and it["ctribnac"].estado == P.OK and it["serie"].estado == P.OK
        assert it["ambiente"].estado == P.AVISO and "PRODUÇÃO" in it["ambiente"].detalhe
        assert it["automatica"].estado == P.OK


def test_conferencia_mei_sem_aliquota(make_env, monkeypatch):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET regime_tributario='mei' WHERE id=%s", (env.company_id,))
        it = _itens(env, monkeypatch, **{"fiscal.nfse_aliquota_iss": "5"})
        assert it["aliquota"].estado == P.OK and "MEI" in it["aliquota"].detalhe


# --------------------------------------------------------------------------- web
def test_pagina_de_conferencia_e_botao_de_ligar(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    html = web_qa.get("/fiscal/nfse/conferencia").text
    assert "Pronto para emitir" in html or "Ainda falta ajustar" in html
    assert "sem conectar no Portal Nacional" in html and 'data-item="certificado"' in html
    # recepção (sem gerente) não liga
    r = web_qa.post("/fiscal/nfse/conferencia/automatica", data={"ligar": "1"}, follow_redirects=False)
    assert r.status_code == 303 and "Só o gerente" in web_qa.get(r.headers["location"]).text
    _admin().execute("UPDATE core_user SET is_admin = true WHERE id = %s", (web_qa.empresa.user_id,))
    with env_commit(cid) as env:
        t = env["svc.tipo"].create({"nome": "Corte QA", "codigo": "barbearia_corte_qa"})
        o = env["svc.tipo"].create({"nome": "Outro QA", "codigo": "oficina_qa"})
    r = web_qa.post("/fiscal/nfse/conferencia/automatica", data={"ligar": "1"}, follow_redirects=False)
    assert "ligada em 1 serviço" in web_qa.get(r.headers["location"]).text
    with env_commit(cid) as env:
        assert env["svc.tipo"].browse([t.id]).emite_nfse_automatica
        assert not env["svc.tipo"].browse([o.id]).emite_nfse_automatica
    r = web_qa.post("/fiscal/nfse/conferencia/automatica", data={"ligar": "0"}, follow_redirects=False)
    assert "desligada em 1 serviço" in web_qa.get(r.headers["location"]).text
    with env_commit(cid) as env:
        assert not env["svc.tipo"].browse([t.id]).emite_nfse_automatica

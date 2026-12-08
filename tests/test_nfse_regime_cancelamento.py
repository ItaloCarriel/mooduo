"""NFS-e Nacional, etapa 1 do plano da barbearia: regime na DPS (MEI, Simples, excesso de sublimite, normal) validado
no XSD oficial, pAliq do MEI, adoção pelo Id da DPS só quando valor e tomador batem, cancelamento pela chave de acesso
(evento 101101), estorno que pede o cancelamento da NFS-e antes e empresa do documento (não a ativa na sessão).

Tudo com o ADN simulado: nenhuma nota real é emitida nem cancelada."""

from __future__ import annotations

import json
from decimal import Decimal as D

import httpx
import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as TN
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroFiscal, ErroRejeicao
from mooduo.orm import Filter

from .test_fiscal_faturamento import CFG_NFSE, _fatura_com_servico
from .test_fiscal_nfse import ADN_ASSINADOR, CHAVE, HOJE, adn, assinador, dps, nfse_de, sucesso  # noqa: F401

NS = B.NS


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfse_nacional"):
        pytest.skip("XSD oficiais da NFS-e Nacional não instalados")


@pytest.fixture(autouse=True)
def _chave_do_fisco(assinador):  # noqa: F811
    ADN_ASSINADOR[:] = [assinador]


def _x(el, nome):
    return el.xpath(f"string(//*[local-name()='{nome}'])")


def _tem(el, nome):
    return bool(el.xpath(f"//*[local-name()='{nome}']"))


# --------------------------------------------------------------------------- regime -> (opSimpNac, regApTribSN)
@pytest.mark.parametrize("regime,cfg,esperado", [
    ("mei", None, (2, None)),
    ("mei", "3", (2, None)),                      # configuração do excesso não vale para o MEI
    ("simples", None, (3, 1)),
    ("simples_excesso", "2", (3, 2)),
    ("simples_excesso", "3", (3, 3)),
    ("normal", None, (1, None)),
    ("presumido", None, (1, None)),
    ("real", None, (1, None)),
    ("normal", "2", (1, None)),
])
def test_mapa_de_regime(regime, cfg, esperado):
    assert FT.regime_da_dps(regime, cfg) == esperado


@pytest.mark.parametrize("cfg", [None, "", "1", "4", "x"])
def test_excesso_de_sublimite_sem_regime_de_apuracao_nao_emite(cfg):
    with pytest.raises(FT.DadoFiscalAusente, match="excesso de sublimite"):
        FT.regime_da_dps("simples_excesso", cfg)


@pytest.mark.parametrize("regime,cfg", [("mei", None), ("simples", None), ("simples_excesso", "2"),
                                        ("simples_excesso", "3"), ("normal", None)])
def test_dps_de_cada_regime_valida_no_xsd_oficial(assinador, regime, cfg):  # noqa: F811
    op, reg = FT.regime_da_dps(regime, cfg)
    aliq = None if op == 2 else D("2.5")
    el, _ = B.montar(dps(op_simp_nac=op, reg_ap_trib_sn=reg, aliquota_issqn=aliq))
    T.assinar_dps(el, assinador, em=HOJE)
    assert xsd.validar(el, "nfse_nacional", "dps", em=HOJE).id == "SNNFSe_1.01"
    assert _x(el, "opSimpNac") == str(op)
    assert _tem(el, "regApTribSN") == (reg is not None)                  # E0162: nunca com opSimpNac 1 ou 2
    if reg is not None:
        assert _x(el, "regApTribSN") == str(reg)
    assert _tem(el, "pAliq") == (op != 2)                                # E0600: MEI nunca informa pAliq


# --------------------------------------------------------------------------- adoção pelo Id da DPS
def _adn_com_nota_existente(assinador, dps_existente):  # noqa: F811
    el, _ = B.montar(dps_existente)
    T.assinar_dps(el, assinador, em=HOJE)
    xml_nota = nfse_de(etree.tostring(el), CHAVE)

    def comp(req):
        if req.url.path.endswith(f"/nfse/{CHAVE}"):
            return httpx.Response(200, json={"chaveAcesso": CHAVE, "nfseXmlGZipB64": T.compactar(xml_nota)})
        if "/dps/" in req.url.path:
            return httpx.Response(200, json={"idDps": "x", "chaveAcesso": CHAVE})
        raise AssertionError("não pode enviar outra nota")

    return adn(comp)


def test_adota_quando_valor_e_tomador_batem(assinador):  # noqa: F811
    rest, chamadas = _adn_com_nota_existente(assinador, dps())
    r = T.emitir(dps(), assinador, rest, TN.RepositorioMemoria(), em=HOJE)
    assert r.adotado_da_consulta and r.chave_acesso == CHAVE and all(m == "GET" for m, _ in chamadas)


def test_nao_adota_nota_de_outro_valor(assinador):  # noqa: F811
    outra = dps(servico=B.Servico("010101", "Servico de teste", D("55"), "1100205"))
    rest, chamadas = _adn_com_nota_existente(assinador, outra)
    repo = TN.RepositorioMemoria()
    with pytest.raises(T.NfseDivergente, match="valor do serviço é 55.00"):
        T.emitir(dps(), assinador, rest, repo, em=HOJE)
    assert all(m == "GET" for m, _ in chamadas)
    doc = list(repo.docs.values())[0]
    assert doc["situacao"] == "rejeitada" and "não foi adotada" in doc["motivo"]
    assert repo.tentativas[-1]["etapa"] == "consulta" and "Portal Nacional" in repo.tentativas[-1]["motivo"]


def test_nao_adota_nota_de_outro_tomador(assinador):  # noqa: F811
    outro = B.Pessoa("11222333000181", "OUTRO CLIENTE", "1100205", "76800000", "RUA C", "1", "CENTRO")
    rest, _ = _adn_com_nota_existente(assinador, dps(tomador=outro))
    with pytest.raises(T.NfseDivergente, match="tomador é 11222333000181"):
        T.emitir(dps(), assinador, rest, TN.RepositorioMemoria(), em=HOJE)


def test_nao_adota_nota_sem_tomador_quando_a_fatura_tem(assinador):  # noqa: F811
    rest, _ = _adn_com_nota_existente(assinador, dps(tomador=None))
    with pytest.raises(T.NfseDivergente, match="tomador é não identificado"):
        T.emitir(dps(), assinador, rest, TN.RepositorioMemoria(), em=HOJE)


# --------------------------------------------------------------------------- DPS pela fatura (banco)
def _cfg(monkeypatch, **extra):
    vals = {**CFG_NFSE, "fiscal.nfse_aliquota_iss": "2,5", **extra}
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: dict(vals))


def _regime(env, regime):
    env.conn.execute("UPDATE core_company SET regime_tributario=%s WHERE id=%s", (regime, env.company_id))


def test_dps_da_fatura_mei_sai_com_opsimpnac_2_sem_regaptribsn_e_sem_paliq(make_env, monkeypatch):
    _cfg(monkeypatch, **{"fiscal.nfse_reg_ap_trib_sn": "3"})
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _regime(env, "mei")
        d = FT.montar_dps_da_fatura(env, fat.id)
        assert (d.op_simp_nac, d.reg_ap_trib_sn, d.aliquota_issqn) == (2, None, None)


def test_dps_da_fatura_simples_com_excesso_pede_o_regime_de_apuracao(make_env, monkeypatch):
    _cfg(monkeypatch)
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _regime(env, "simples_excesso")
        with pytest.raises(FT.DadoFiscalAusente, match="Configurações › Fiscal › NFS-e Nacional"):
            FT.montar_dps_da_fatura(env, fat.id)
        _cfg(monkeypatch, **{"fiscal.nfse_reg_ap_trib_sn": "2"})
        d = FT.montar_dps_da_fatura(env, fat.id)
        assert (d.op_simp_nac, d.reg_ap_trib_sn, d.aliquota_issqn) == (3, 2, D("2.5"))


def test_dps_da_fatura_normal_e_simples(make_env, monkeypatch):
    _cfg(monkeypatch)
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _regime(env, "normal")
        d = FT.montar_dps_da_fatura(env, fat.id)
        assert (d.op_simp_nac, d.reg_ap_trib_sn, d.aliquota_issqn) == (1, None, D("2.5"))
        _regime(env, "simples")
        d = FT.montar_dps_da_fatura(env, fat.id)
        assert (d.op_simp_nac, d.reg_ap_trib_sn) == (3, 1)


def test_dps_sem_aliquota_configurada_nao_envia_paliq(make_env, monkeypatch):
    _cfg(monkeypatch, **{"fiscal.nfse_aliquota_iss": None})
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _regime(env, "normal")
        assert FT.montar_dps_da_fatura(env, fat.id).aliquota_issqn is None


def test_numero_e_prestador_sao_da_empresa_da_fatura_nao_da_ativa(make_env, monkeypatch, companies):
    _cfg(monkeypatch)
    with make_env("A", allowed="AB") as env:                             # sessão com a empresa A ativa
        env_b = env.with_company(companies["B"])
        ped, fat = _fatura_com_servico(env_b)                             # a fatura é da empresa B (CNPJ 12345678000195)
        cnpj_a = env.conn.execute("SELECT cnpj FROM core_company WHERE id=%s", (companies["A"],)).fetchone()[0]
        assert cnpj_a != "12345678000195"
        env["fiscal.emitido"].create({"documento": "nfse_nacional", "chave": "DPS" + "9" * 42, "ambiente": 2,
                                      "serie": 1, "numero": 40, "situacao": "autorizada"})   # número 40 já usado na A
        d = FT.montar_dps_da_fatura(env, fat.id)
        assert d.prestador.documento == "12345678000195" and d.numero == 1
        assert FT.env_do_documento(env, fat.id).company_id == companies["B"]


# --------------------------------------------------------------------------- cancelamento (evento 101101)
def _nfse_autorizada(env, fat, *, ambiente=2, chave_acesso=CHAVE):
    return env["fiscal.emitido"].create({
        "documento": "nfse_nacional", "chave": "DPS" + "1" * 42, "chave_acesso": chave_acesso, "ambiente": ambiente,
        "serie": 1, "numero": 1, "situacao": "autorizada", "origem_modelo": "fin.movimento", "origem_id": str(fat.id)})


def _adn_cancelamento(chamadas, *, rejeita=False):
    def h(req):
        chamadas.append((req.method, req.url.path))
        if rejeita:
            return httpx.Response(400, json={"erros": [{"codigo": "E0822", "descricao": "Prazo de cancelamento expirado"}]})
        ped = T.descompactar(json.loads(req.content)["pedidoRegistroEventoXmlGZipB64"])
        assert b"101101" in ped and CHAVE.encode() in ped
        return httpx.Response(201, json={"eventoXmlGZipB64": T.compactar(ped)})

    return httpx.Client(transport=httpx.MockTransport(h))


def test_cancela_nfse_pela_chave_de_acesso_sem_protocolo(make_env, monkeypatch, assinador):  # noqa: F811
    chamadas = []
    sessao = _adn_cancelamento(chamadas)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    _cfg(monkeypatch)
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        doc = _nfse_autorizada(env, fat)
        assert not doc.protocolo
        with pytest.raises(ErroFiscal, match="motivo do cancelamento"):
            FS.cancelar_documento(env, doc, "Servico lancado em duplicidade")
        with pytest.raises(ErroFiscal, match="entre 15 e 255"):
            FS.cancelar_documento(env, doc, "curto", cod_motivo="1")
        assert chamadas == []
        assert FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="1") == "101101"
        assert chamadas == [("POST", f"/API/SefinNacional/nfse/{CHAVE}/eventos")]
        doc = env["fiscal.emitido"].browse([doc.id])
        assert doc.situacao == "cancelada" and "Erro na emissão" in doc.motivo
        ev = env["fiscal.evento"].search(Filter.eq("chave", doc.chave), limit=1)
        assert ev.tp_evento == "101101" and ev.documento == "nfse_nacional"


def test_cancelamento_rejeitado_mostra_codigo_e_nao_marca_cancelada(make_env, monkeypatch, assinador):  # noqa: F811
    chamadas = []
    sessao = _adn_cancelamento(chamadas, rejeita=True)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        doc = _nfse_autorizada(env, fat)
        with pytest.raises(ErroRejeicao) as e:
            FS.cancelar_documento(env, doc, "Servico nao foi prestado ao cliente", cod_motivo="2")
        assert e.value.cstat == "E0822"
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "autorizada"
        t = env["fiscal.tentativa"].search(Filter.eq("chave", doc.chave), limit=1)
        assert t.etapa == "cancelamento" and "E0822" in t.motivo


def test_cancelamento_em_producao_exige_confirmacao(make_env, monkeypatch, assinador):  # noqa: F811
    chamadas = []
    sessao = _adn_cancelamento(chamadas)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 1, None))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        doc = _nfse_autorizada(env, fat, ambiente=1)
        with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
            FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="1")
        assert chamadas == []


def test_nfse_sem_chave_de_acesso_explica(make_env, monkeypatch, assinador):  # noqa: F811
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: (_ for _ in ()).throw(AssertionError("sem rede")))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        doc = _nfse_autorizada(env, fat, chave_acesso=None)
        with pytest.raises(ErroFiscal, match="sem a chave de acesso"):
            FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="1")


# --------------------------------------------------------------------------- estorno com NFS-e autorizada
def test_estorno_com_nfse_autorizada_pede_cancelamento_antes_sem_erro_de_protocolo(make_env, monkeypatch, assinador):  # noqa: F811
    from mooduo.addons.mooduo_fatura import servico as F

    chamadas = []
    sessao = _adn_cancelamento(chamadas)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        fat = F.lancar(env, fat)
        doc = _nfse_autorizada(env, fat)
        with pytest.raises(F.FaturaErro) as e:
            F.estornar_movimento(env, fat)
        assert "Cancele a NFS-e antes de estornar" in str(e.value) and "protocolo" not in str(e.value)
        assert chamadas == [] and not env["fin.movimento"].browse([fat.id]).estornado
        FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="1")
        F.estornar_movimento(env, fat)
        assert env["fin.movimento"].browse([fat.id]).estornado

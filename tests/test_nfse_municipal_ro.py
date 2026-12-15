"""NFS-e municipal de Vilhena/RO (WebISS, ABRASF 2.02) e de Porto Velho/RO (API municipal, DPS nacional 1.01), ao lado
da NFS-e Nacional, que segue como padrão.

Pedido do responsável (04/12/2026): o webservice municipal desses dois municípios também para o Simples. Tudo aqui
roda contra serviço SIMULADO (httpx.MockTransport): nenhuma prefeitura é chamada e nenhuma nota é emitida."""

from __future__ import annotations

import datetime as dt
import json
import logging
from decimal import Decimal as D

import httpx
import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import nfse_municipal as NM
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as TN
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_municipal import PORTO_VELHO, VILHENA, abrasf, porto_velho, webiss
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroFiscal, ErroRejeicao, ErroSchema
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import NS_SOAP12
from mooduo.orm import Filter

from .test_fiscal_faturamento import CFG_NFSE, _fatura_com_servico
from .test_fiscal_nfse import ADN_ASSINADOR, CHAVE, HOJE, assinador, nfse_de  # noqa: F401

NSA = abrasf.NS
FUSO = dt.timezone(dt.timedelta(hours=-4))
TOKEN = "tk-simulado-NAO-E-SEGREDO-7f3a9c"          # valor de teste; o real só existe no .env


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfse_abrasf") or xsd.faltando("nfse_nacional"):
        pytest.skip("XSD oficiais (ABRASF 2.02 / NFS-e Nacional) não instalados")


@pytest.fixture(autouse=True)
def _chave_do_fisco(assinador):  # noqa: F811
    ADN_ASSINADOR[:] = [assinador]


def dps(municipio=VILHENA, **kw) -> B.DPS:
    p = B.Pessoa("12345678000195", "EMPRESA TESTE LTDA", municipio, "76980000", "RUA TESTE", "100", "CENTRO", im="12345")
    t = B.Pessoa("98765432000198", "CLIENTE LTDA", municipio, "76980000", "RUA B", "5", "CENTRO", email="c@x.com.br")
    args = dict(prestador=p, servico=B.Servico("060101", "Corte de cabelo", D("80"), municipio), numero=7, tomador=t,
                emissao=dt.datetime(2026, 12, 4, 10, 0, tzinfo=FUSO))
    args.update(kw)
    return B.DPS(**args)


COMP = abrasf.Complemento(item_lista_servico="06.01")


def _x(el, nome):
    return el.xpath(f"string(//*[local-name()='{nome}'])")


# --------------------------------------------------------------------------- escolha do canal
def test_canal_padrao_e_o_nacional():
    assert NM.validar_canal(None, VILHENA) == "nacional"
    assert NM.validar_canal("", PORTO_VELHO) == "nacional"
    assert NM.validar_canal("nacional", "3550308") == "nacional"


@pytest.mark.parametrize("municipio", [VILHENA, PORTO_VELHO])
def test_municipal_so_em_vilhena_e_porto_velho(municipio):
    assert NM.validar_canal("municipal", municipio) == "municipal"


@pytest.mark.parametrize("municipio", ["1100015", "1100122", "3550308", "", None])
def test_municipio_fora_dos_dois_nao_pode_escolher_municipal(municipio):
    with pytest.raises(NM.CanalInvalido, match="Vilhena/RO .* Porto Velho/RO"):
        NM.validar_canal("municipal", municipio)


def _empresa(env, municipio, regime):
    env.conn.execute("UPDATE core_company SET municipio_ibge=%s, regime_tributario=%s, inscricao_municipal='12345' "
                     "WHERE id=%s", (municipio, regime, env.company_id))


def _canal(monkeypatch, canal, **extra):
    vals = {"fiscal.nfse_canal": canal, "fiscal.nfse_item_lista_servico": "", "fiscal.nfse_cod_tributacao_municipio": "",
            **extra}
    monkeypatch.setattr(NM, "get_values", lambda env, chaves: {k: vals.get(k) for k in chaves})


@pytest.mark.parametrize("municipio", [VILHENA, PORTO_VELHO])
@pytest.mark.parametrize("regime", ["simples", "mei", "simples_excesso", "presumido"])
def test_simples_e_mei_tambem_podem_escolher_municipal(make_env, monkeypatch, municipio, regime):
    _canal(monkeypatch, "municipal")
    with make_env("A") as env:
        _empresa(env, municipio, regime)
        assert NM.canal_da_empresa(env) == "municipal"


def test_sem_configuracao_a_empresa_fica_no_nacional(make_env, monkeypatch):
    _canal(monkeypatch, None)
    with make_env("A") as env:
        _empresa(env, VILHENA, "simples")
        assert NM.canal_da_empresa(env) == "nacional"


# --------------------------------------------------------------------------- Vilhena: XML ABRASF 2.02
@pytest.mark.parametrize("op,esperado", [(1, "2"), (2, "1"), (3, "1")])
def test_gerar_nfse_de_vilhena_valida_no_xsd_abrasf_202(assinador, op, esperado):  # noqa: F811
    aliq = None if op == 2 else D("2.5")
    el, ident = abrasf.montar_gerar_nfse(dps(op_simp_nac=op, aliquota_issqn=aliq), COMP)
    abrasf.assinar_rps(el, ident, assinador)
    assert xsd.validar(el, "nfse_abrasf", "gerar").id == "ABRASF_2.02"
    assert assinatura.verificar(el) == []
    assert _x(el, "OptanteSimplesNacional") == esperado                  # tsSimNao: 1 sim, 2 não
    assert _x(el, "ItemListaServico") == "06.01" and _x(el, "ValorServicos") == "80.00"
    assert _x(el, "Aliquota") == ("" if aliq is None else "2.5")
    sig = el.find(f"{{{NSA}}}Rps/{{http://www.w3.org/2000/09/xmldsig#}}Signature")
    assert sig is not None                                               # a Signature fica dentro de Rps
    assert sig.find(".//{http://www.w3.org/2000/09/xmldsig#}SignatureMethod").get("Algorithm").endswith("rsa-sha1")
    assert not el.xpath("//*[contains(local-name(), 'IBS') or contains(local-name(), 'CBS')]")


def test_xsd_abrasf_recusa_rps_invalido(assinador):  # noqa: F811
    el, ident = abrasf.montar_gerar_nfse(dps(), abrasf.Complemento(item_lista_servico="06.01.99"))   # máximo 5
    with pytest.raises(ErroSchema) as e:
        xsd.validar(el, "nfse_abrasf", "gerar")
    assert any("ItemListaServico" in m for _, m in e.value.erros)


def test_item_da_lista_sai_do_ctribnac():
    assert abrasf.item_lista_de_ctribnac("060101") == "06.01"
    assert abrasf.item_lista_de_ctribnac("140601") == "14.06"


def test_cancelamento_consulta_e_cabecalho_validam_no_xsd(assinador):  # noqa: F811
    el, ident = abrasf.montar_cancelamento(numero_nfse="123", prestador="12345678000195", inscricao_municipal="12345",
                                           municipio=VILHENA, codigo="1")
    abrasf.assinar_cancelamento(el, ident, assinador)
    xsd.validar(el, "nfse_abrasf", "cancelar")
    assert assinatura.verificar(el) == [] and _x(el, "CodigoCancelamento") == "1"
    xsd.validar(abrasf.montar_consulta_rps(numero=7, serie=1, prestador="12345678000195", inscricao_municipal="12345"),
                "nfse_abrasf", "consulta_rps")
    xsd.validar(abrasf.cabecalho(), "nfse_abrasf", "cabecalho")


@pytest.mark.parametrize("codigo", ["3", "5", "9", ""])
def test_cancelamento_abrasf_so_com_codigo_do_contribuinte(codigo):
    with pytest.raises(ErroConfiguracao, match="1 .* 2 .* 4"):
        abrasf.montar_cancelamento(numero_nfse="1", prestador="12345678000195", inscricao_municipal="",
                                   municipio=VILHENA, codigo=codigo)


# --------------------------------------------------------------------------- Vilhena: WebISS simulado
def _comp_nfse(numero="2026000123", verif="AB12CD34") -> str:
    r = etree.Element(f"{{{NSA}}}GerarNfseResposta", nsmap={None: NSA})
    ln = etree.SubElement(r, f"{{{NSA}}}ListaNfse")
    c = etree.SubElement(ln, f"{{{NSA}}}CompNfse")
    n = etree.SubElement(c, f"{{{NSA}}}Nfse", versao="2.02")
    inf = etree.SubElement(n, f"{{{NSA}}}InfNfse")
    etree.SubElement(inf, f"{{{NSA}}}Numero").text = numero
    etree.SubElement(inf, f"{{{NSA}}}CodigoVerificacao").text = verif
    return etree.tostring(r, encoding="unicode")


def _lista_msg(codigo="E160", msg="Inscrição municipal do prestador não encontrada") -> str:
    r = etree.Element(f"{{{NSA}}}GerarNfseResposta", nsmap={None: NSA})
    lm = etree.SubElement(r, f"{{{NSA}}}ListaMensagemRetorno")
    m = etree.SubElement(lm, f"{{{NSA}}}MensagemRetorno")
    etree.SubElement(m, f"{{{NSA}}}Codigo").text = codigo
    etree.SubElement(m, f"{{{NSA}}}Mensagem").text = msg
    return etree.tostring(r, encoding="unicode")


def _resposta_soap(operacao: str, output: str) -> httpx.Response:
    env = etree.Element(f"{{{NS_SOAP12}}}Envelope", nsmap={"soap": NS_SOAP12})
    body = etree.SubElement(env, f"{{{NS_SOAP12}}}Body")
    resp = etree.SubElement(body, f"{{http://nfse.abrasf.org.br}}{operacao}Response", nsmap={None: "http://nfse.abrasf.org.br"})
    etree.SubElement(resp, "outputXML").text = output
    return httpx.Response(200, content=etree.tostring(env), headers={"Content-Type": "application/soap+xml"})


def webiss_simulado(responder):
    """WebISS dublê: confere o envelope (operação, soapAction, cabeçalho 2.02, dados no XSD) e responde."""
    chamadas = []

    def h(req: httpx.Request):
        env = etree.fromstring(req.content)
        pedido = env.find(f"{{{NS_SOAP12}}}Body")[0]
        operacao = etree.QName(pedido).localname.removesuffix("Request")
        assert etree.QName(pedido).namespace == "http://nfse.abrasf.org.br"
        assert f'action="http://nfse.abrasf.org.br/{operacao}"' in req.headers["content-type"]
        cab = etree.fromstring(pedido.findtext("nfseCabecMsg").encode())
        assert cab.findtext(f"{{{NSA}}}versaoDados") == "2.02"
        dados = etree.fromstring(pedido.findtext("nfseDadosMsg").encode())
        papel = {"GerarNfse": "gerar", "CancelarNfse": "cancelar", "ConsultarNfsePorRps": "consulta_rps"}[operacao]
        xsd.validar(dados, "nfse_abrasf", papel)
        if operacao != "ConsultarNfsePorRps":
            assert assinatura.verificar(dados) == []
        chamadas.append((req.url.host, operacao, dados))
        return _resposta_soap(operacao, responder(operacao, dados))

    return webiss.ClienteWebiss(httpx.Client(transport=httpx.MockTransport(h)), "https://webiss.simulado/ws/nfse.asmx"), chamadas


def test_emite_em_vilhena_pelo_webiss_simulado(assinador):  # noqa: F811
    cli, chamadas = webiss_simulado(lambda op, dados: _comp_nfse())
    repo = TN.RepositorioMemoria()
    r = webiss.emitir(dps(op_simp_nac=3, reg_ap_trib_sn=1), COMP, assinador, cli, repo, ambiente=2)
    assert (r.situacao, r.numero_nfse, r.codigo_verificacao) == ("autorizada", "2026000123", "AB12CD34")
    assert [op for _, op, _ in chamadas] == ["GerarNfse"]
    doc = repo.docs[r.id_rps]
    assert doc["situacao"] == "autorizada" and doc["chave_acesso"] == "2026000123" and doc["protocolo"] == "AB12CD34"
    assert _x(chamadas[0][2], "OptanteSimplesNacional") == "1"


def test_rejeicao_do_webiss_vira_erro_com_codigo(assinador):  # noqa: F811
    cli, chamadas = webiss_simulado(lambda op, dados: _lista_msg())
    repo = TN.RepositorioMemoria()
    with pytest.raises(ErroRejeicao) as e:
        webiss.emitir(dps(), COMP, assinador, cli, repo, ambiente=2)
    assert e.value.cstat == "E160" and "Inscrição municipal" in e.value.motivo
    assert list(repo.docs.values())[0]["situacao"] == "rejeitada"


def test_nova_tentativa_consulta_o_rps_antes_de_gerar_de_novo(assinador):  # noqa: F811
    def resp(op, dados):
        if op == "ConsultarNfsePorRps":
            r = etree.fromstring(_comp_nfse("2026000999").encode())
            out = etree.Element(f"{{{NSA}}}ConsultarNfseRpsResposta", nsmap={None: NSA})
            out.append(r.find(f".//{{{NSA}}}CompNfse"))
            return etree.tostring(out, encoding="unicode")
        raise AssertionError("não pode gerar outra NFS-e para o mesmo RPS")

    cli, chamadas = webiss_simulado(resp)
    repo = TN.RepositorioMemoria()
    el, ident = abrasf.montar_gerar_nfse(dps(), COMP)
    repo.gravar(ident, situacao="rejeitada", ambiente=2)                  # tentativa anterior sem resposta conclusiva
    r = webiss.emitir(dps(), COMP, assinador, cli, repo, ambiente=2)
    assert r.adotado_da_consulta and r.numero_nfse == "2026000999"
    assert [op for _, op, _ in chamadas] == ["ConsultarNfsePorRps"]


def test_xsd_invalido_nao_chega_ao_webiss(assinador):  # noqa: F811
    cli, chamadas = webiss_simulado(lambda op, dados: _comp_nfse())
    with pytest.raises(ErroSchema):
        webiss.emitir(dps(), abrasf.Complemento(item_lista_servico="123456"), assinador, cli, TN.RepositorioMemoria(),
                      ambiente=2)
    assert chamadas == []


def test_producao_nao_e_chamada(assinador):  # noqa: F811
    cli, chamadas = webiss_simulado(lambda op, dados: _comp_nfse())
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        webiss.emitir(dps(ambiente=1), COMP, assinador, cli, TN.RepositorioMemoria(), ambiente=1)
    pv, pchamadas = porto_velho_simulado(lambda req: httpx.Response(500))
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        porto_velho.emitir(dps(PORTO_VELHO, ambiente=1), assinador, pv, TN.RepositorioMemoria(), em=HOJE)
    assert chamadas == [] and pchamadas == []
    for mun in (VILHENA, PORTO_VELHO):                                   # URL de produção ainda não conferida
        with pytest.raises(ErroConfiguracao, match="produção bloqueada"):
            NM.destino(mun, 1)
    assert NM.destino(VILHENA, 2) == "https://homologacao.webiss.com.br/ws/nfse.asmx"
    assert NM.destino(PORTO_VELHO, 2).endswith("/producao/api/nacional/homologacao")


def test_cancela_em_vilhena_pelo_webiss_simulado(assinador):  # noqa: F811
    def resp(op, dados):
        r = etree.Element(f"{{{NSA}}}CancelarNfseResposta", nsmap={None: NSA})
        etree.SubElement(r, f"{{{NSA}}}RetCancelamento")
        return etree.tostring(r, encoding="unicode")

    cli, chamadas = webiss_simulado(resp)
    with pytest.raises(ErroConfiguracao, match="irrevers"):
        webiss.cancelar(assinador, cli, numero_nfse="123", prestador="12345678000195", inscricao_municipal="12345",
                        municipio=VILHENA, codigo="2", ambiente=2)
    webiss.cancelar(assinador, cli, numero_nfse="123", prestador="12345678000195", inscricao_municipal="12345",
                    municipio=VILHENA, codigo="2", ambiente=2, confirmado=True)
    assert [op for _, op, _ in chamadas] == ["CancelarNfse"] and _x(chamadas[0][2], "Numero") == "123"


# --------------------------------------------------------------------------- Porto Velho: DPS nacional no endpoint municipal
def porto_velho_simulado(comportamento, *, cabecalho="X-Token-Simulado"):
    chamadas = []

    def h(req):
        chamadas.append((req.method, req.url.path, req.headers.get(cabecalho)))
        return comportamento(req)

    cli = porto_velho.ClientePortoVelho(httpx.Client(transport=httpx.MockTransport(h)),
                                        "https://pv.simulado/producao/api/nacional/homologacao", token=TOKEN,
                                        cabecalho_token=cabecalho, dormir=lambda s: None)
    return cli, chamadas


def _pv_sucesso(req):
    xml = T.descompactar(json.loads(req.content)["dpsXmlGZipB64"])
    el = etree.fromstring(xml)
    xsd.validar(el, "nfse_nacional", "dps", em=HOJE)                      # a DPS municipal é a nacional 1.01
    assert assinatura.verificar(el) == []
    return httpx.Response(201, json={"chaveAcesso": CHAVE, "nfseXmlGZipB64": T.compactar(nfse_de(xml, CHAVE))})


def test_dps_de_porto_velho_valida_no_xsd_nacional_e_vai_ao_endpoint_municipal(assinador, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    cli, chamadas = porto_velho_simulado(_pv_sucesso)
    repo = TN.RepositorioMemoria()
    r = porto_velho.emitir(dps(PORTO_VELHO, op_simp_nac=3, reg_ap_trib_sn=1, aliquota_issqn=D("2")), assinador, cli, repo,
                           em=HOJE)
    assert r.situacao == "autorizada" and r.chave_acesso == CHAVE and r.id_dps.startswith("DPS1100205")
    assert chamadas == [("POST", "/producao/api/nacional/homologacao/nfse", TOKEN)]
    assert TOKEN not in caplog.text and TOKEN not in repr(cli)
    assert TOKEN not in json.dumps(repo.docs, default=str) and TOKEN not in json.dumps(repo.tentativas, default=str)


def test_token_nao_aparece_em_log_nem_em_erro(assinador, caplog, monkeypatch):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    cli, _ = porto_velho_simulado(lambda req: httpx.Response(401, json={"erros": [{"codigo": "401", "descricao": "Token inválido"}]}))
    repo = TN.RepositorioMemoria()
    with pytest.raises(ErroRejeicao) as e:
        porto_velho.emitir(dps(PORTO_VELHO), assinador, cli, repo, em=HOJE)
    assert TOKEN not in str(e.value) and TOKEN not in e.value.detalhe and TOKEN not in caplog.text
    monkeypatch.delenv(porto_velho.VAR_TOKEN, raising=False)
    monkeypatch.delenv(f"{porto_velho.VAR_TOKEN}_12345678000195", raising=False)
    with pytest.raises(ErroConfiguracao, match="Gerar Token") as e2:
        porto_velho.token_do_ambiente("12345678000195")
    monkeypatch.setenv(f"{porto_velho.VAR_TOKEN}_12345678000195", TOKEN)
    assert porto_velho.token_do_ambiente("12345678000195") == TOKEN and TOKEN not in str(e2.value)


def test_envio_real_a_porto_velho_fica_bloqueado_sem_o_manual_do_token():
    with pytest.raises(ErroConfiguracao, match="falta o manual oficial"):
        porto_velho.cliente_real(httpx.Client(), 2, "12345678000195")
    with pytest.raises(ErroConfiguracao):
        porto_velho.ClientePortoVelho(httpx.Client(), "https://x", token=TOKEN, cabecalho_token="")


def test_cancela_em_porto_velho_simulado(assinador):  # noqa: F811
    def comp(req):
        ped = T.descompactar(json.loads(req.content)["pedidoRegistroEventoXmlGZipB64"])
        assert b"101101" in ped
        return httpx.Response(201, json={"eventoXmlGZipB64": T.compactar(ped)})

    cli, chamadas = porto_velho_simulado(comp)
    porto_velho.cancelar(assinador, cli, ambiente=2, cnpj="12345678000195", chave=CHAVE, cod_motivo="1",
                         motivo="Servico lancado em duplicidade", confirmado=True, em=HOJE)
    assert chamadas == [("POST", f"/producao/api/nacional/homologacao/nfse/{CHAVE}/eventos", TOKEN)]


# --------------------------------------------------------------------------- fluxo da fatura (banco)
def _ctx_simulado(monkeypatch, assinador, *, webiss_resp=None, pv_comp=None):  # noqa: F811
    nada = httpx.Client(transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(AssertionError("rede real"))))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, nada, 2, None))
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: {**CFG_NFSE, "fiscal.nfse_ctribnac": "060101",
                                                              "fiscal.nfse_aliquota_iss": "2,5"})
    chamadas = {}
    if webiss_resp:
        cli, chamadas["webiss"] = webiss_simulado(webiss_resp)
        monkeypatch.setattr(NM, "cliente_webiss", lambda ctx, amb: cli)
    if pv_comp:
        cli_pv, chamadas["pv"] = porto_velho_simulado(pv_comp)
        monkeypatch.setattr(NM, "cliente_porto_velho", lambda ctx, amb, cnpj: cli_pv)
    return chamadas


def test_fatura_do_simples_em_vilhena_sai_pelo_webiss(make_env, monkeypatch, assinador):  # noqa: F811
    _canal(monkeypatch, "municipal")
    chamadas = _ctx_simulado(monkeypatch, assinador, webiss_resp=lambda op, dados: _comp_nfse())
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _empresa(env, VILHENA, "simples")
        r = FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=dt.date(2026, 12, 4))
        assert r.situacao == "autorizada" and r.numero_nfse == "2026000123"
        doc = env["fiscal.emitido"].search(Filter.eq("origem_id", str(fat.id)), limit=1)
        assert (doc.documento, doc.situacao, doc.chave_acesso) == ("nfse_municipal", "autorizada", "2026000123")
        assert str(doc.data_documento) == "2026-12-04"
        dados = chamadas["webiss"][0][2]
        assert _x(dados, "OptanteSimplesNacional") == "1" and _x(dados, "Aliquota") == "2.5"
        with pytest.raises(ErroFiscal, match="NFS-e municipal .* autorizada"):            # não emite duas
            FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=dt.date(2026, 12, 4))
        _canal(monkeypatch, "nacional")                                   # nem pelo nacional depois do municipal
        with pytest.raises(ErroFiscal, match="NFS-e municipal .* autorizada"):
            FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=dt.date(2026, 12, 4))


def test_fatura_do_simples_em_porto_velho_sai_pelo_endpoint_municipal(make_env, monkeypatch, assinador):  # noqa: F811
    _canal(monkeypatch, "municipal")
    chamadas = _ctx_simulado(monkeypatch, assinador, pv_comp=_pv_sucesso)
    with make_env("A") as env:
        env["fiscal.emitido"].create({"documento": "nfse_nacional", "chave": "DPS" + "8" * 42, "ambiente": 2,
                                      "serie": 1, "numero": 5, "situacao": "cancelada"})   # série dividida com a nacional
        ped, fat = _fatura_com_servico(env)
        _empresa(env, PORTO_VELHO, "simples")
        r = FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=HOJE)
        assert r.situacao == "autorizada" and r.chave_acesso == CHAVE
        doc = env["fiscal.emitido"].search(Filter.and_(Filter.eq("origem_id", str(fat.id)),
                                                       Filter.eq("documento", "nfse_municipal")), limit=1)
        assert doc.situacao == "autorizada" and doc.numero == 6
        assert [p for _, p, _ in chamadas["pv"]] == ["/producao/api/nacional/homologacao/nfse"]


def test_porto_velho_real_bloqueado_na_fatura(make_env, monkeypatch, assinador):  # noqa: F811
    _canal(monkeypatch, "municipal")
    _ctx_simulado(monkeypatch, assinador)                                 # sem cliente simulado: vai à fábrica real
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _empresa(env, PORTO_VELHO, "simples")
        with pytest.raises(ErroConfiguracao, match="falta o manual oficial"):
            FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=HOJE)


def test_municipal_fora_de_vilhena_e_porto_velho_recusa_na_fatura(make_env, monkeypatch, assinador):  # noqa: F811
    _canal(monkeypatch, "municipal")
    _ctx_simulado(monkeypatch, assinador)
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _empresa(env, "1100122", "simples")                               # Ji-Paraná
        with pytest.raises(NM.CanalInvalido, match="só está disponível"):
            FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=HOJE)


def test_quem_esta_no_nacional_nao_passa_pelo_municipal(make_env, monkeypatch, assinador):  # noqa: F811
    from .test_fiscal_nfse import sucesso

    _canal(monkeypatch, "nacional")
    chamadas = []
    sessao = httpx.Client(transport=httpx.MockTransport(lambda req: (chamadas.append(req.url.path), sucesso(req))[1]))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: dict(CFG_NFSE))
    monkeypatch.setattr(NM, "emitir_fatura", lambda *a, **k: (_ for _ in ()).throw(AssertionError("desviou")))
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfse = true WHERE id=%s", (env.company_id,))
        ped, fat = _fatura_com_servico(env)
        _empresa(env, VILHENA, "simples")
        r = FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=HOJE)
        assert r.situacao == "autorizada" and chamadas[-1].endswith("/nfse")


def test_cancela_nfse_municipal_de_vilhena_e_estorno_pede_cancelamento(make_env, monkeypatch, assinador):  # noqa: F811
    from mooduo.addons.mooduo_fatura import servico as F

    def resp(op, dados):
        if op == "GerarNfse":
            return _comp_nfse()
        r = etree.Element(f"{{{NSA}}}CancelarNfseResposta", nsmap={None: NSA})
        etree.SubElement(r, f"{{{NSA}}}RetCancelamento")
        return etree.tostring(r, encoding="unicode")

    _canal(monkeypatch, "municipal")
    chamadas = _ctx_simulado(monkeypatch, assinador, webiss_resp=resp)
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        _empresa(env, VILHENA, "simples")
        fat = F.lancar(env, fat)
        FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=dt.date(2026, 12, 4))
        doc = env["fiscal.emitido"].search(Filter.and_(Filter.eq("origem_id", str(fat.id)),
                                                       Filter.eq("documento", "nfse_municipal")), limit=1)
        with pytest.raises(F.FaturaErro, match="Cancele a NFS-e antes de estornar"):
            F.estornar_movimento(env, fat)
        with pytest.raises(ErroFiscal, match="1 Erro na emissão, 2 Serviço não prestado ou 4"):
            FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="9")
        assert FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="4") == "abrasf_cancelamento"
        assert [op for _, op, _ in chamadas["webiss"]] == ["GerarNfse", "CancelarNfse"]
        doc = env["fiscal.emitido"].browse([doc.id])
        assert doc.situacao == "cancelada" and "Duplicidade" in doc.motivo
        F.estornar_movimento(env, fat)
        assert env["fin.movimento"].browse([fat.id]).estornado

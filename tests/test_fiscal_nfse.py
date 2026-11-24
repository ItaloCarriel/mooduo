"""Emissor fiscal, fase 3: NFS-e Nacional — DPS validada no XSD oficial 1.01, assinatura, GZip+Base64, API REST
simulada (ADN/Sefin), idempotência por Id da DPS, rejeição e cancelamento (evento 101101).

O ADN aqui é um dublê: prova o nosso lado do protocolo, não a aceitação real (só a produção restrita prova)."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as TN
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, roteamento, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroSchema
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteRest

NS = B.NS
HOJE = dt.date(2026, 11, 19)
FUSO = dt.timezone(dt.timedelta(hours=-4))


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfse_nacional"):
        pytest.skip("XSD oficiais da NFS-e Nacional não instalados")


@pytest.fixture(scope="module")
def assinador():
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA TESTE:12345678000195")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=30)).sign(chave, hashes.SHA256()))
    return assinatura.AssinadorA1(chave, cert)


ADN_ASSINADOR: list = []        # chave do "fisco" do dublê (preenchida pela fixture)


@pytest.fixture(autouse=True)
def _chave_do_fisco(assinador):
    ADN_ASSINADOR[:] = [assinador]


def dps(**kw) -> B.DPS:
    p = B.Pessoa("12345678000195", "EMPRESA TESTE LTDA", "1100205", "76800000", "RUA TESTE", "100", "CENTRO")
    t = B.Pessoa("98765432000110", "CLIENTE LTDA", "1100205", "76800000", "RUA B", "5", "CENTRO")
    args = dict(prestador=p, servico=B.Servico("010101", "Servico de teste", D("100"), "1100205"), numero=1, tomador=t,
                emissao=dt.datetime(2026, 11, 19, 10, 0, tzinfo=FUSO))
    args.update(kw)
    return B.DPS(**args)


# --------------------------------------------------------------------------- DPS
def test_id_da_dps_tem_45_posicoes():
    i = B.id_dps("1100205", "12345678000195", 1, 1)
    assert i == "DPS110020521234567800019500001000000000000001" and len(i) == 45


def test_dps_assinada_valida_no_xsd_oficial(assinador):
    el, ident = B.montar(dps())
    T.assinar_dps(el, assinador, em=HOJE)
    assert xsd.validar(el, "nfse_nacional", "dps", em=HOJE).id == "SNNFSe_1.01"
    assert assinatura.verificar(el) == []
    assert el.xpath("string(//*[local-name()='vServ'])") == "100.00" and el.get("versao") == "1.01"


def test_xsd_recusa_dps_invalida(assinador):
    d = dps()
    d.servico.codigo_tributacao_nacional = "1"           # precisa de 6 dígitos
    el, _ = B.montar(d)
    with pytest.raises(ErroSchema) as e:
        xsd.validar(el, "nfse_nacional", "dps", em=HOJE)
    assert any("cTribNac" in m for _, m in e.value.erros)


def test_gzip_base64_ida_e_volta():
    xml = b"<DPS>acentuacao: \xc3\xa7\xc3\xa3o</DPS>"
    assert T.descompactar(T.compactar(xml)) == xml


# --------------------------------------------------------------------------- API REST simulada
def nfse_de(dps_assinada: bytes, chave: str) -> bytes:
    """NFS-e que o ADN devolveria (dublê): o XML da DPS embutido em infNFSe."""
    el = etree.fromstring(dps_assinada)
    nf = etree.Element(f"{{{NS}}}NFSe", nsmap={None: NS}, versao="1.01")
    inf = etree.SubElement(nf, f"{{{NS}}}infNFSe", Id=f"NFS{chave}")

    def e(pai, n, v=None):
        x = etree.SubElement(pai, f"{{{NS}}}{n}")
        if v is not None:
            x.text = str(v)
        return x

    e(inf, "xLocEmi", "Porto Velho"); e(inf, "xLocPrestacao", "Porto Velho"); e(inf, "nNFSe", "1")
    e(inf, "xTribNac", "Servico de teste"); e(inf, "verAplic", "ADN-teste"); e(inf, "ambGer", "2")
    e(inf, "tpEmis", "1"); e(inf, "cStat", "100"); e(inf, "dhProc", "2026-11-19T10:00:05-04:00"); e(inf, "nDFSe", "1")
    em = e(inf, "emit"); e(em, "CNPJ", "12345678000195"); e(em, "xNome", "EMPRESA TESTE LTDA")
    en = e(em, "enderNac"); e(en, "xLgr", "RUA TESTE"); e(en, "nro", "100"); e(en, "xBairro", "CENTRO")
    e(en, "cMun", "1100205"); e(en, "UF", "RO"); e(en, "CEP", "76800000")
    v = e(inf, "valores"); e(v, "vLiq", "100.00")
    inf.append(el)
    assinatura.assinar(nf, id_referencia=f"NFS{chave}", assinador=ADN_ASSINADOR[0], algoritmo="sha256")   # o fisco assina
    return etree.tostring(nf)


def adn(comportamento):
    chamadas = []

    def h(req):
        chamadas.append((req.method, req.url.path))
        return comportamento(req)

    rest = ClienteRest(httpx.Client(transport=httpx.MockTransport(h)), "https://adn.test/API/SefinNacional",
                       dormir=lambda s: None)
    return rest, chamadas


CHAVE = "1" * 50


def sucesso(req):
    if req.method == "GET" and "/dps/" in req.url.path:
        return httpx.Response(404, json={"erro": "nao encontrada"})
    corpo = json.loads(req.content)
    xml = T.descompactar(corpo["dpsXmlGZipB64"])
    return httpx.Response(201, json={"tipoAmbiente": 2, "versaoAplicativo": "x", "dataHoraProcessamento": "2026-11-19T10:00:05",
                                     "idDps": etree.fromstring(xml).find(f"{{{NS}}}infDPS").get("Id"),
                                     "chaveAcesso": CHAVE, "nfseXmlGZipB64": T.compactar(nfse_de(xml, CHAVE))})


def test_emite_nfse_e_guarda_o_xml(assinador):
    rest, chamadas = adn(sucesso)
    repo = TN.RepositorioMemoria()
    r = T.emitir(dps(), assinador, rest, repo, em=HOJE)
    assert r.situacao == "autorizada" and r.chave_acesso == CHAVE and chamadas[-1] == ("POST", "/API/SefinNacional/nfse")
    guardado = repo.docs[r.id_dps]
    assert guardado["situacao"] == "autorizada" and guardado["chave_acesso"] == CHAVE and guardado["xml_autorizado"]


def test_idempotente_por_id_da_dps(assinador):
    rest, chamadas = adn(sucesso)
    repo = TN.RepositorioMemoria()
    T.emitir(dps(), assinador, rest, repo, em=HOJE)
    r2 = T.emitir(dps(), assinador, rest, repo, em=HOJE)
    assert r2.adotado_da_consulta and [m for m, _ in chamadas].count("POST") == 1


def test_adota_nfse_ja_emitida_pelo_id_da_dps(assinador):
    def comp(req):
        if req.url.path.endswith(f"/nfse/{CHAVE}"):
            return httpx.Response(200, json={"chaveAcesso": CHAVE, "nfseXmlGZipB64": T.compactar(
                nfse_de(T.descompactar(T.compactar(etree.tostring(_dps_assinada(assinador)))), CHAVE))})
        if "/dps/" in req.url.path:
            return httpx.Response(200, json={"idDps": "x", "chaveAcesso": CHAVE})
        raise AssertionError("não deveria enviar de novo")

    rest, chamadas = adn(comp)
    r = T.emitir(dps(), assinador, rest, TN.RepositorioMemoria(), em=HOJE)
    assert r.adotado_da_consulta and all(m == "GET" for m, _ in chamadas)


def _dps_assinada(assinador):
    el, _ = B.montar(dps())
    T.assinar_dps(el, assinador, em=HOJE)
    return el


def test_rejeicao_do_adn_vira_erro_com_codigo(assinador):
    def comp(req):
        if req.method == "GET":
            return httpx.Response(404, json={})
        return httpx.Response(400, json={"tipoAmbiente": 2, "versaoAplicativo": "x", "dataHoraProcessamento": "x",
                                         "erros": [{"codigo": "E0312", "descricao": "Prestador nao habilitado",
                                                    "complemento": "x"}]})

    rest, chamadas = adn(comp)
    repo = TN.RepositorioMemoria()
    with pytest.raises(ErroRejeicao) as e:
        T.emitir(dps(), assinador, rest, repo, em=HOJE)
    assert e.value.cstat == "E0312" and "Prestador" in e.value.motivo
    assert list(repo.docs.values())[0]["situacao"] == "rejeitada"


def test_schema_invalido_nao_chega_a_rede(assinador):
    rest, chamadas = adn(sucesso)
    d = dps()
    d.servico.codigo_tributacao_nacional = "1"
    with pytest.raises(ErroSchema):
        T.emitir(d, assinador, rest, TN.RepositorioMemoria(), em=HOJE)
    assert chamadas == []


def test_producao_bloqueada_sem_confirmacao_e_sem_url_conferida(assinador):
    rest, chamadas = adn(sucesso)
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        T.emitir(dps(ambiente=1), assinador, rest, TN.RepositorioMemoria(), em=HOJE)
    # a URL de produção foi conferida na tabela oficial do Portal (23/11/2026); a emissão segue travada por permitir_producao
    assert roteamento.base_rest("nfse_nacional", 1).url == "https://sefin.nfse.gov.br/SefinNacional"
    assert roteamento.base_rest("nfse_nacional", 2).url.endswith("/API/SefinNacional") and chamadas == []


# --------------------------------------------------------------------------- cancelamento
def test_cancelamento_valida_no_xsd_e_envia(assinador):
    def comp(req):
        corpo = json.loads(req.content)
        ped = T.descompactar(corpo["pedidoRegistroEventoXmlGZipB64"])
        assert b"101101" in ped
        return httpx.Response(201, json={"eventoXmlGZipB64": T.compactar(ped)})

    rest, chamadas = adn(comp)
    out = T.cancelar(assinador, rest, ambiente=2, cnpj="12345678000195", chave=CHAVE, cod_motivo="1",
                     motivo="Cancelamento por erro de emissao", confirmado=True, em=HOJE)
    assert assinatura.verificar(etree.fromstring(out)) == []
    assert chamadas == [("POST", f"/API/SefinNacional/nfse/{CHAVE}/eventos")]


def test_cancelamento_exige_confirmacao_e_motivo(assinador):
    rest, chamadas = adn(sucesso)
    with pytest.raises(ErroConfiguracao, match="irrevers"):
        T.cancelar(assinador, rest, ambiente=2, cnpj="12345678000195", chave=CHAVE, cod_motivo="1",
                   motivo="x" * 20, em=HOJE)
    with pytest.raises(ValueError, match="15 a 255"):
        T.cancelar(assinador, rest, ambiente=2, cnpj="12345678000195", chave=CHAVE, cod_motivo="1", motivo="curto",
                   confirmado=True, em=HOJE)
    assert chamadas == []


def test_403_do_servidor_fica_registrado_como_tentativa(assinador):
    """O SEFIN de testes recusa com 403 antes de olhar a nota: o histórico mostra a tentativa e o erro sobe."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroTransporte

    rest, chamadas = adn(lambda req: httpx.Response(403, text="403 - Forbidden: Access is denied."))
    repo = TN.RepositorioMemoria()
    with pytest.raises(ErroTransporte):
        T.emitir(dps(), assinador, rest, repo, em=HOJE)
    assert [m for m, _ in chamadas] == ["GET"]                                  # nem chegou ao POST /nfse
    assert len(repo.tentativas) == 1 and repo.tentativas[0]["etapa"] == "consulta"
    assert "403" in repo.tentativas[0]["motivo"]

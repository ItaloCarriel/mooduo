"""Pares exclusivamente fictícios e chaves efêmeras; nunca emissão ou rede."""
from copy import deepcopy
from datetime import timedelta
import hashlib
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from lxml import etree

from mooduo.addons.mooduo_entrada import promocoes_brinde_atestado as A
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliar_atestado as V
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as F
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import NS_SOAP12
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_retorno import _caso


@pytest.fixture
def par(assinador, monkeypatch):
    args, contexto, auth_env, auth = _caso(assinador, empresa_uuid=True)
    uso, xml, intencao, ta = args
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    monkeypatch.setenv(A._ENV_CHAVE, pub.hex())
    e = intencao["emissao"]
    tc = {**ta, "id": uuid4(), "operacao": "consulta", "lote": None, "evento": "retorno_desconhecido",
          "criado_em": e+timedelta(seconds=4),
          **T._envelope(intencao, xml, operacao="consulta", lote=None, agora=contexto["agora"])}
    soap = "{" + NS_SOAP12 + "}"
    consulta = etree.Element(soap + "Envelope")
    wrapper = etree.SubElement(etree.SubElement(consulta, soap+"Body"),
                               "{" + F.WSDL+F.SERVICOS["consulta"]+"}nfeResultMsg")
    ret = deepcopy(auth)
    ret.tag = C.NFE+"retConsSitNFe"
    ret.find(C.NFE+"cStat").text = "100"
    ret.find(C.NFE+"dhRecbto").text = (e+timedelta(seconds=4)).isoformat()
    ch = etree.Element(C.NFE+"chNFe")
    ch.text = intencao["chave"]
    ret.insert(ret.index(ret.find(C.NFE+"protNFe")), ch)
    wrapper.append(ret)

    def captura(t, corpo, recebido):
        x = {k: t[k] for k in ("company_id", "uso_id", "operacao", "xml_sha256",
                                "requisicao_sha256", "destino_sha256")}
        x.update(id=uuid4(), tentativa_id=t["id"], criado_em=t["criado_em"],
                 certificado_sha256=intencao["certificado_sha256"])
        a = {k: x[k] for k in (*A._IDS[1:], *A._HASHES, "operacao")}
        a.update(execucao_id=x["id"], execucao_criada_em=x["criado_em"], recebido_em=recebido,
                 origem="worker_mtls_v1", chave_atestado_sha256=hashlib.sha256(pub).hexdigest(),
                 estado_transporte="resposta", status_http=200, resposta=corpo,
                 resposta_sha256=hashlib.sha256(corpo).hexdigest())
        a["assinatura"] = key.sign(A._payload(a))
        return t, x, a

    registros = {"autorizacao": captura(ta, etree.tostring(auth_env), e+timedelta(seconds=3)),
                 "consulta": captura(tc, etree.tostring(consulta), e+timedelta(seconds=5))}
    return uso, xml, intencao, registros, contexto, key, ret, consulta


def _conferir(par):
    return V._conferir_par(*par[:5])


def _alterar(par, op, **dados):
    a = par[3][op][2]
    a.update(dados)
    if "resposta" in dados:
        a["resposta_sha256"] = hashlib.sha256(a["resposta"]).hexdigest() if a["resposta"] is not None else None
    a["assinatura"] = par[5].sign(A._payload(a))


def test_par_coerente_nao_autoriza(par):
    r = _conferir(par)
    assert r["estado"] == "par_coerente_pendente_adocao"
    assert r["atestado_duplo_verificado"]
    assert not r["evidencia_autorizacao"] and not r["permite_consumir"]
    assert len(r["protocolo_sha256"]) == 64
    assert par[2]["chave"] not in repr(r)
    assert par[0]["estado"] == "reservado"


def test_uma_captura_nao_basta(par):
    par[3].pop("consulta")
    r = _conferir(par)
    assert r["estado"] == "aguardando_capturas"
    assert not r["atestado_duplo_verificado"] and not r["permite_consumir"]


@pytest.mark.parametrize("campo", ["nProt", "verAplic", "xMotivo"])
def test_protocolo_distinto_mesmo_com_duas_assinaturas(par, campo):
    prot = par[6].find(f"{C.NFE}protNFe/{C.NFE}infProt/{C.NFE}{campo}")
    prot.text = "111260000000002" if campo == "nProt" else "OUTRO RETORNO"
    _alterar(par, "consulta", resposta=etree.tostring(par[7]))
    r = _conferir(par)
    assert r["estado"] == "protocolos_divergentes" and not r["permite_consumir"]


def test_consulta_nao_localizada_e_http_503(par):
    ret = par[6]
    ret.remove(ret.find(C.NFE+"protNFe"))
    ret.find(C.NFE+"cStat").text = "217"
    _alterar(par, "consulta", resposta=etree.tostring(par[7]))
    assert _conferir(par)["estado"] == "retornos_requerem_revisao"
    _alterar(par, "consulta", status_http=503)
    assert _conferir(par)["capturas"]["consulta"]["estado"] == "retorno_desconhecido"


def test_aceite_de_assinatura_nao_substitui_compromisso(par):
    par[3]["consulta"][1]["destino_sha256"] = "f"*64
    with pytest.raises(ValueError, match="Execução"):
        _conferir(par)


def test_captura_adulterada_e_replay(par):
    a = par[3]["consulta"][2]
    a["assinatura"] = par[3]["autorizacao"][2]["assinatura"]
    with pytest.raises(ValueError, match="Assinatura"):
        _conferir(par)


def test_consulta_antes_da_captura_autorizadora(par):
    _alterar(par, "autorizacao", recebido_em=par[4]["agora"])
    with pytest.raises(ValueError, match="posterior"):
        _conferir(par)


def test_consulta_com_digest_divergente(par):
    par[6].find(f"{C.NFE}protNFe/{C.NFE}infProt/{C.NFE}digVal").text = "AAAA"
    _alterar(par, "consulta", resposta=etree.tostring(par[7]))
    assert _conferir(par)["estado"] == "retornos_requerem_revisao"


def test_evento_ou_resposta_incoerente_nunca_adota(par):
    # Mesmo com assinatura do transporte, conteúdo não conclusivo bloqueia.
    etree.SubElement(par[6], C.NFE+"procEventoNFe")
    _alterar(par, "consulta", resposta=etree.tostring(par[7]))
    r = _conferir(par)
    assert r["estado"] == "retornos_requerem_revisao"
    assert not r["permite_consumir"]


def test_protocolo_anterior_ao_compromisso(par):
    e = par[2]["emissao"]
    # Mesmo protocolo nas duas capturas; horário anterior à execução.
    for op in ("autorizacao", "consulta"):
        raiz = etree.fromstring(par[3][op][2]["resposta"])
        raiz.find(f".//{C.NFE}protNFe/{C.NFE}infProt/{C.NFE}dhRecbto").text = e.isoformat()
        _alterar(par, op, resposta=etree.tostring(raiz))
    r = _conferir(par)
    assert r["estado"] == "protocolos_divergentes"
    assert not r["permite_consumir"]


def test_preparar_proc_exato_nunca_adota(par):
    from mooduo.addons.mooduo_entrada import promocoes_brinde_adocao as D

    dados = D._montar_candidato(*par[:5])
    assert dados == D._montar_candidato(*par[:5])
    assert dados["proc_sha256"] == hashlib.sha256(dados["xml_proc"]).hexdigest()
    proc = C._xml(dados["xml_proc"], "nfeProc")
    assert C._arvore(C._um(proc, "NFe")) == C._arvore(C._xml(par[1], "NFe"))
    assert len(dados["protocolo"]) == 15 and dados["cstat"] == 100
    assert dados["xml_sha256"] == hashlib.sha256(par[1]).hexdigest()
    assert par[0]["estado"] == "reservado"


def test_adocao_nao_aceita_par_inconclusivo(par):
    from mooduo.addons.mooduo_entrada import promocoes_brinde_adocao as D

    _alterar(par, "consulta", status_http=503)
    with pytest.raises(ValueError, match="inconclusivo"):
        D._montar_candidato(*par[:5])


def test_adocao_nao_aceita_assinatura_adulterada(par):
    from mooduo.addons.mooduo_entrada import promocoes_brinde_adocao as D

    par[3]["consulta"][2]["assinatura"] = b"x"*64
    with pytest.raises(ValueError, match="Assinatura"):
        D._montar_candidato(*par[:5])

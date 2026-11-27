"""mooduo_dfe: busca de DF-e na SEFAZ (HTTP simulado), NSU, duplicados, quarentena, bloqueio 656,
isolamento entre empresas, certificado A1 e manifestação assinada."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import base64
import contextlib
import datetime as dt
import gzip

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree

from mooduo.addons.mooduo_dfe import servico as S
from mooduo.addons.mooduo_dfe.sefaz import distribuicao, manifestacao, resposta
from mooduo.addons.mooduo_dfe.sefaz.certificado import Certificado, ErroCertificado
from mooduo.orm import Filter

NS = "http://www.portalfiscal.inf.br/nfe"
CNPJ_EMIT = "12345678000195"


def chave(n: int) -> str:
    return f"{n:044d}"


def proc_nfe(n: int, valor="150.50") -> bytes:
    return (f'<nfeProc xmlns="{NS}" versao="4.00"><NFe><infNFe Id="NFe{chave(n)}" versao="4.00"><ide><serie>1</serie>'
            f'<nNF>{n}</nNF><dhEmi>2026-09-14T10:00:00-04:00</dhEmi></ide><emit><CNPJ>{CNPJ_EMIT}</CNPJ>'
            f'<xNome>FORNECEDOR LTDA</xNome></emit><total><ICMSTot><vNF>{valor}</vNF></ICMSTot></total></infNFe></NFe>'
            f'</nfeProc>').encode()


def res_nfe(n: int, valor="99.90") -> bytes:
    return (f'<resNFe xmlns="{NS}" versao="1.01"><chNFe>{chave(n)}</chNFe><CNPJ>{CNPJ_EMIT}</CNPJ>'
            f'<xNome>FORNECEDOR LTDA</xNome><vNF>{valor}</vNF><dhEmi>2026-09-14T11:00:00-04:00</dhEmi>'
            f'<cSitNFe>1</cSitNFe></resNFe>').encode()


def doc_zip(nsu: int, schema: str, xml: bytes) -> tuple:
    return nsu, schema, xml


def soap(cstat=138, motivo="Documento(s) localizado(s)", ult=0, mx=0, docs=(), raw_docs=()) -> bytes:
    zips = "".join(
        f'<docZip NSU="{n:015d}" schema="{s}">{base64.b64encode(gzip.compress(x)).decode()}</docZip>'
        for n, s, x in docs)
    zips += "".join(f'<docZip NSU="{n:015d}" schema="{s}">{t}</docZip>' for n, s, t in raw_docs)
    lote = f"<loteDistDFeInt>{zips}</loteDistDFeInt>" if zips else ""
    return (f'<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope">'
            f'<soap:Body><nfeDistDFeInteresseResponse><nfeDistDFeInteresseResult><retDistDFeInt xmlns="{NS}" versao="1.01">'
            f'<tpAmb>1</tpAmb><cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo><ultNSU>{ult:015d}</ultNSU>'
            f'<maxNSU>{mx:015d}</maxNSU>{lote}</retDistDFeInt></nfeDistDFeInteresseResult></nfeDistDFeInteresseResponse>'
            f'</soap:Body></soap:Envelope>').encode()


class Sefaz:
    """Servidor simulado: devolve as respostas na ordem e guarda os pedidos."""

    def __init__(self, *respostas, status=200):
        self.respostas = list(respostas)
        self.pedidos: list[str] = []
        self.status = status
        self.client = httpx.Client(transport=httpx.MockTransport(self._h))

    def _h(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req.content.decode())
        corpo = self.respostas.pop(0) if self.respostas else soap(137, "Nenhum documento localizado")
        return httpx.Response(self.status, content=corpo)


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    monkeypatch.setattr(S, "PAUSA_ENTRE_LOTES", 0)
    monkeypatch.setattr(S, "PAUSA_MANIFESTACAO", 0)
    monkeypatch.setattr(distribuicao, "ESPERA_ENTRE_TENTATIVAS", 0)


def abrir_de(env):
    return lambda: contextlib.nullcontext(env)


def docs(env, **filtros):
    dom = Filter.and_(*[Filter.eq(k, v) for k, v in filtros.items()]) if filtros else Filter.TRUE
    return env["dfe.documento"].search(dom, order="nsu")


# --------------------------------------------------------------------------- leitura da resposta
def test_analisar_le_nota_completa_e_resumo():
    r = resposta.analisar(soap(ult=2, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1)),
                                                  doc_zip(2, "resNFe_v1.01.xsd", res_nfe(2))]))
    assert (r.cstat, r.ult_nsu, r.max_nsu, r.ha_mais) == (138, "000000000000002", "000000000000002", False)
    nfe, res = r.documentos
    assert (nfe.tipo, nfe.chave, nfe.numero, nfe.serie) == ("nfe", chave(1), "1", "1")
    assert (str(nfe.valor), nfe.cnpj_emitente, nfe.nome_emitente) == ("150.50", CNPJ_EMIT, "FORNECEDOR LTDA")
    assert nfe.data.isoformat().startswith("2026-09-14T10:00:00")
    assert (res.tipo, res.chave, res.situacao) == ("resumo_nfe", chave(2), "1")


def test_analisar_docZip_estragado_nao_derruba_o_lote():
    r = resposta.analisar(soap(ult=2, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))],
                               raw_docs=[(2, "procNFe_v4.00.xsd", "isto-nao-e-gzip")]))
    assert len(r.documentos) == 1 and len(r.brutos) == 1 and r.brutos[0][0] == "000000000000002"


def test_analisar_fault_vira_erro_claro():
    with pytest.raises(resposta.ErroResposta, match="sem retDistDFeInt"):
        resposta.analisar(b'<e xmlns:s="x"><s:Text>Certificado recusado</s:Text></e>')


# --------------------------------------------------------------------------- ciclo de busca
def test_sincronizar_grava_documentos_e_avanca_o_ponteiro(make_env):
    sefaz = Sefaz(soap(ult=2, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1)),
                                          doc_zip(2, "resNFe_v1.01.xsd", res_nfe(2))]))
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert (r.novos, r.duplicados, r.erros, r.lotes, r.cstat) == (2, 0, 0, 1, 138)
        assert [d.tipo for d in docs(env)] == ["nfe", "resumo_nfe"]
        d = docs(env, tipo="nfe")
        assert d.company_id == env.company_id and d.xml.startswith("<nfeProc") and len(d.sha256) == 64
        p = S.ponteiro(env, "nfe")
        assert (p.ult_nsu, p.ultimo_cstat) == ("000000000000002", 138) and p.proxima_consulta > S._agora()
        # o pedido leva ultNSU 0, o CNPJ da empresa e o cUFAutor da UF dela
        assert "<ultNSU>000000000000000</ultNSU>" in sefaz.pedidos[0]
        assert f"<CNPJ>{env.company.cnpj}</CNPJ>" in sefaz.pedidos[0]
        assert f"<cUFAutor>{distribuicao.CODIGO_UF[env.company.uf]}</cUFAutor>" in sefaz.pedidos[0]


def test_nao_consulta_de_novo_antes_do_prazo_mas_forcar_consulta(make_env):
    sefaz = Sefaz(soap(ult=1, mx=1, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))]))
    with make_env("A") as env:
        S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert r.ignorada.startswith("em espera") and len(sefaz.pedidos) == 1
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe", forcar=True)
        assert len(sefaz.pedidos) == 2 and "<ultNSU>000000000001</ultNSU>"[:0] == ""
        assert "<ultNSU>000000000000001</ultNSU>" in sefaz.pedidos[1]  # continua de onde parou


def test_varios_lotes_enquanto_ultNSU_menor_que_maxNSU(make_env):
    sefaz = Sefaz(
        soap(ult=1, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))]),
        soap(ult=2, mx=2, docs=[doc_zip(2, "procNFe_v4.00.xsd", proc_nfe(2))]))
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert (r.novos, r.lotes) == (2, 2) and len(sefaz.pedidos) == 2


def test_documento_repetido_por_nsu_ou_por_chave_nao_duplica(make_env):
    sefaz = Sefaz(
        soap(ult=2, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1)),
                                doc_zip(2, "procNFe_v4.00.xsd", proc_nfe(1))]),  # mesma chave, NSU diferente
        soap(ult=2, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))]))   # mesmo NSU
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert (r.novos, r.duplicados) == (1, 1)
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe", forcar=True)
        assert (r.novos, r.duplicados) == (0, 1) and len(docs(env)) == 1


def test_docZip_ilegivel_vai_para_erros_e_o_ponteiro_avanca(make_env):
    sefaz = Sefaz(soap(ult=2, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))],
                       raw_docs=[(2, "procNFe_v4.00.xsd", "lixo")]))
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert (r.novos, r.erros) == (1, 1)
        assert S.ponteiro(env, "nfe").ult_nsu == "000000000000002"
        e = env["dfe.erro"].search(Filter.eq("etapa", "documento"))
        assert len(e) == 1 and e.nsu == "000000000000002" and not e.resolvido and e.conteudo


def test_reprocessar_quarentena_recupera_sem_falar_com_a_sefaz(make_env):
    with make_env("A") as env:
        xml = proc_nfe(7)
        S.registrar_erro(env, "documento", "docZip ilegível", nsu="000000000000007",
                         conteudo=base64.b64encode(xml).decode(), detalhe="procNFe_v4.00.xsd")
        assert S.reprocessar_quarentena(abrir_de(env)) == 1
        assert docs(env).chave == chave(7)
        assert S.reprocessar_quarentena(abrir_de(env)) == 0   # já resolvido


def test_ponteiro_nunca_anda_para_tras_com_137_zerado(make_env):
    sefaz = Sefaz(soap(137, "Nenhum documento localizado", ult=0, mx=0))
    with make_env("A") as env:
        S.gravar_estado(env, "nfe", ult_nsu="000000000000500")
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe", forcar=True)
        assert r.cstat == 137
        assert S.ponteiro(env, "nfe").ult_nsu == "000000000000500"


def test_consumo_indevido_656_bloqueia_por_uma_hora_e_guarda_o_intervalo(make_env):
    sefaz = Sefaz(soap(656, "Consumo Indevido. Deve ser utilizado o ultNSU nas solicitacoes subsequentes.",
                       ult=40, mx=90))
    with make_env("A") as env:
        S.gravar_estado(env, "nfe", ult_nsu="000000000000010")
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe", forcar=True)
        assert r.erros == 1 and len(sefaz.pedidos) == 1     # não insiste
        p = S.ponteiro(env, "nfe")
        assert p.ult_nsu == "000000000000040"
        assert p.proxima_consulta >= S._agora() + dt.timedelta(minutes=59)
        rec = env["dfe.erro"].search(Filter.eq("etapa", "recuperacao"))
        assert len(rec) == 1 and "000000000000011 a 000000000000040" in rec.mensagem


def test_nsu_acima_do_maximo_589_realinha(make_env):
    sefaz = Sefaz(soap(589, "ultNSU maior que o maxNSU", ult=0, mx=30))
    with make_env("A") as env:
        S.gravar_estado(env, "nfe", ult_nsu="000000000009999")
        S.sincronizar(abrir_de(env), sefaz.client, "nfe", forcar=True)
        assert S.ponteiro(env, "nfe").ult_nsu == "000000000000030"


def test_falha_de_rede_registra_erro_e_mantem_a_reserva(make_env):
    sefaz = Sefaz(status=500)
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert r.erros == 1 and len(sefaz.pedidos) == distribuicao.TENTATIVAS
        assert not S.pode_consultar(env, "nfe")       # não repete o NSU logo em seguida
        assert S.ponteiro(env, "nfe").ult_nsu == "0" * 15
        assert "HTTP 500" in env["dfe.erro"].search(Filter.eq("etapa", "consulta")).mensagem


def test_http_4xx_nao_repete(make_env):
    sefaz = Sefaz(status=403)
    with make_env("A") as env:
        S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert len(sefaz.pedidos) == 1


def test_nfe_e_cte_tem_ponteiros_independentes(make_env):
    sefaz = Sefaz(soap(ult=5, mx=5, docs=[doc_zip(5, "procNFe_v4.00.xsd", proc_nfe(5))]),
                  soap(137, "Nenhum documento localizado"))
    with make_env("A") as env:
        S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        S.sincronizar(abrir_de(env), sefaz.client, "cte")
        assert S.ponteiro(env, "nfe").ult_nsu == "000000000000005"
        assert S.ponteiro(env, "cte").ult_nsu == "0" * 15
        assert "cteDistDFeInteresse" in sefaz.pedidos[1] and "<distDFeInt xmlns=\"http://www.portalfiscal.inf.br/cte\"" in sefaz.pedidos[1]


def test_url_segue_o_ambiente_configurado():
    assert "hom1" in distribuicao.URL_DISTRIBUICAO["nfe"][2] and "www1" in distribuicao.URL_DISTRIBUICAO["nfe"][1]


# --------------------------------------------------------------------------- isolamento
def test_documentos_de_uma_empresa_nao_aparecem_em_outra(make_env, companies):
    sefaz = Sefaz(soap(ult=1, mx=1, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))]))
    with make_env("A") as env:
        S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert len(docs(env)) == 1
        n_a = env.conn.execute("SELECT count(*) FROM dfe_documento").fetchone()[0]
    with make_env("B") as env:
        assert len(docs(env)) == 0
        assert env.conn.execute("SELECT count(*) FROM dfe_documento").fetchone()[0] == 0   # RLS do banco
        assert n_a == 1
        from mooduo.orm import AccessError

        with pytest.raises(Exception):  # SQL escrito à mão também não grava na outra empresa
            env.conn.execute("INSERT INTO dfe_erro (id, company_id, etapa, mensagem) VALUES (gen_random_uuid(), %s, 'x', 'y')",
                             (companies["A"],))


# --------------------------------------------------------------------------- certificado
def gerar_pfx(tmp_path, senha=b"senha", cn="EMPRESA TESTE LTDA:12345678000195", dias=365):
    chave_priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave_priv.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(agora + dt.timedelta(days=dias) - dt.timedelta(days=400))
            .not_valid_after(agora + dt.timedelta(days=dias)).sign(chave_priv, hashes.SHA256()))
    caminho = tmp_path / "cert.pfx"
    caminho.write_bytes(pkcs12.serialize_key_and_certificates(
        b"cert", chave_priv, cert, None, serialization.BestAvailableEncryption(senha)))
    return str(caminho)


def test_certificado_le_titular_cnpj_e_validade(tmp_path):
    c = Certificado(gerar_pfx(tmp_path), "senha")
    assert c.cnpj == "12345678000195" and c.dias_para_expirar in (363, 364) and c.validar() == ""
    assert "expira" in Certificado(gerar_pfx(tmp_path, dias=10), "senha").validar()
    with pytest.raises(ErroCertificado, match="expirou"):
        Certificado(gerar_pfx(tmp_path, dias=-5), "senha").validar()


def test_certificado_erros_dizem_o_que_fazer(tmp_path):
    with pytest.raises(ErroCertificado, match="não encontrado"):
        Certificado(str(tmp_path / "nao-existe.pfx"), "x")
    with pytest.raises(ErroCertificado, match="senha"):
        Certificado(gerar_pfx(tmp_path), "")
    with pytest.raises(ErroCertificado, match="senha"):
        Certificado(gerar_pfx(tmp_path), "errada")


def test_certificado_monta_contexto_tls_e_nao_deixa_a_chave_em_disco(tmp_path, monkeypatch):
    import tempfile

    pastas = []
    real = tempfile.mkdtemp
    monkeypatch.setattr(tempfile, "mkdtemp", lambda **kw: pastas.append(real(**kw)) or pastas[-1])
    ctx = Certificado(gerar_pfx(tmp_path), "senha").contexto_ssl()
    assert ctx is not None and pastas
    import os

    assert not os.path.exists(pastas[0])


def _pfx_da_empresa(env, tmp_path, **kw):
    return gerar_pfx(tmp_path, cn=f"EMPRESA TESTE LTDA:{env.company.cnpj}", **kw)


def _guardar(env, tmp_path, senha="senha", **kw):
    caminho = _pfx_da_empresa(env, tmp_path, **kw)
    with open(caminho, "rb") as f:
        env.company.write({"cert_pfx": f.read(), "cert_senha": senha})
    return caminho


def test_certificado_no_cadastro_da_empresa_guarda_dados_e_cifra_a_senha(make_env, tmp_path):
    with make_env("A") as env:
        assert not S.tem_certificado(env)
        _guardar(env, tmp_path)
        c = env.company
        assert c.cert_cnpj == c.cnpj and c.cert_titular.startswith("EMPRESA TESTE") and c.cert_validade
        bruto = env.conn.execute("SELECT cert_senha_enc FROM core_company WHERE id=%s", (c.id,)).fetchone()[0]
        assert bruto and "senha" != bruto and "senha" not in bruto      # nunca em texto puro
        assert S.tem_certificado(env) and S.carregar_certificado(env).cnpj == c.cnpj


def test_filial_usa_o_certificado_da_matriz(make_env, companies, tmp_path):
    with make_env("A", allowed="AB") as env:   # a Cantina (B) é filial do Empório (A): mesma raiz de CNPJ
        _guardar(env, tmp_path)
        filial = env.with_company(companies["B"])
        assert S.tem_certificado(filial)
        assert S.carregar_certificado(filial).cnpj == env.company.cnpj


def test_certificado_recusado_com_senha_errada_outro_cnpj_ou_expirado(make_env, tmp_path):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Certificado digital"):
            _guardar(env, tmp_path, senha="errada")
        with pytest.raises(ValueError, match="não é da mesma empresa"):
            env.company.write({"cert_pfx": open(gerar_pfx(tmp_path, cn="OUTRA:99999999000100"), "rb").read(),
                               "cert_senha": "senha"})
        with pytest.raises(ValueError, match="expirou"):
            _guardar(env, tmp_path, dias=-5)
        with pytest.raises(ValueError, match="informe a senha"):
            env.company.write({"cert_pfx": open(_pfx_da_empresa(env, tmp_path), "rb").read()})
        assert not S.tem_certificado(env)


def test_remover_certificado_e_trocar_so_a_senha(make_env, tmp_path):
    with make_env("A") as env:
        _guardar(env, tmp_path)
        env.company.write({"cert_senha": "senha"})          # só reconfirma a senha: continua válido
        assert S.tem_certificado(env)
        env.company.write({"cert_remover": True})
        assert not S.tem_certificado(env) and env.company.cert_titular is None
        with pytest.raises(ErroCertificado, match="aba Certificado digital"):
            S.carregar_certificado(env)


def test_tela_da_empresa_tem_a_aba_do_certificado(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    r = web.get("/configuracoes/empresas")
    assert r.status_code == 200
    from mooduo import db

    with db.init_pool().connection() as conn:
        rid = conn.execute("SELECT id FROM core_company ORDER BY cnpj LIMIT 1").fetchone()[0]
    t = web.get(f"/configuracoes/empresas/{rid}").text
    assert "Certificado digital" in t and 'name="cert_pfx"' in t and 'name="cert_senha"' in t


# --------------------------------------------------------------------------- manifestação
def ret_evento(cstat=135, motivo="Evento registrado e vinculado a NF-e"):
    return (f'<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body><nfeResultMsg>'
            f'<retEnvEvento xmlns="{NS}"><cStat>128</cStat><xMotivo>Lote processado</xMotivo><retEvento><infEvento>'
            f'<cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo></infEvento></retEvento></retEnvEvento></nfeResultMsg>'
            f'</soap:Body></soap:Envelope>').encode()


def test_evento_de_ciencia_e_assinado_corretamente(tmp_path):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    xml = manifestacao.montar_envelope(1, "12345678000195", chave(1), cert, "ciencia")
    # a SEFAZ valida o envEvento como documento próprio (sem os prefixos do envelope SOAP)
    soap_ = etree.fromstring(xml.encode())
    arvore = etree.fromstring(etree.tostring(soap_.xpath("//*[local-name()='envEvento']")[0]))
    etree.cleanup_namespaces(arvore)
    inf = arvore.xpath("//*[local-name()='infEvento']")[0]
    campos = {etree.QName(e).localname: e.text for e in inf}
    assert inf.get("Id") == f"ID210210{chave(1)}01"
    assert (campos["cOrgao"], campos["tpEvento"], campos["nSeqEvento"], campos["chNFe"]) == ("91", "210210", "1", chave(1))
    # a assinatura confere com a chave pública do certificado, e o digest com o infEvento canonicalizado
    ds = "{http://www.w3.org/2000/09/xmldsig#}"
    sig = arvore.xpath("//*[local-name()='Signature']")[0]
    digest = base64.b64decode(sig.find(f".//{ds}DigestValue").text)
    h = hashes.Hash(hashes.SHA1())
    h.update(manifestacao._canonicalizar(inf))
    assert h.finalize() == digest
    assert sig.find(f".//{ds}SignatureMethod").get("Algorithm").endswith("rsa-sha1")
    info = sig.find(f"{ds}SignedInfo")
    cert.certificado_x509.public_key().verify(base64.b64decode(sig.find(f"{ds}SignatureValue").text),
                                              manifestacao._canonicalizar(info), padding.PKCS1v15(), hashes.SHA1())


def test_operacao_nao_realizada_exige_justificativa_de_15_a_255():
    with pytest.raises(manifestacao.ErroManifestacao, match="exige justificativa"):
        manifestacao.montar_evento(1, "12345678000195", chave(1), tipo="nao_realizada")
    with pytest.raises(manifestacao.ErroManifestacao, match="15 a 255"):
        manifestacao.montar_evento(1, "12345678000195", chave(1), tipo="nao_realizada", justificativa="curta")
    ev = manifestacao.montar_evento(1, "12345678000195", chave(1), tipo="nao_realizada",
                                    justificativa="Mercadoria não foi entregue no prazo")
    assert "210240" in etree.tostring(ev).decode() and "xJust" in etree.tostring(ev).decode()


def _com_resumo(env):
    S.gravar_documento(env, "nfe", resposta.Documento("000000000000001", "resNFe_v1.01.xsd", res_nfe(1)))
    return docs(env)


def test_manifestar_marca_o_documento_e_envia_pelo_recepcao_evento(make_env, tmp_path):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    sefaz = Sefaz(ret_evento())
    with make_env("A") as env:
        d = _com_resumo(env)
        aceita, cstat, _m = S.manifestar_documento(abrir_de(env), sefaz.client, cert, d.id, "ciencia")
        assert aceita and cstat == 135
        assert "NFeRecepcaoEvento4" in sefaz.pedidos[0] and "210210" in sefaz.pedidos[0]
        d = docs(env)
        assert d.manifestacao == "ciencia" and d.manifestado_em is not None


def test_manifestacao_recusada_nao_marca_e_registra_erro(make_env, tmp_path):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    sefaz = Sefaz(ret_evento(494, "Rejeicao: chave de acesso inexistente"))
    with make_env("A") as env:
        d = _com_resumo(env)
        aceita, cstat, _m = S.manifestar_documento(abrir_de(env), sefaz.client, cert, d.id)
        assert not aceita and cstat == 494 and docs(env).manifestado_em is None
        assert "494" in env["dfe.erro"].search(Filter.eq("etapa", "manifestacao")).mensagem


def test_manifestacao_ja_registrada_573_conta_como_sucesso(make_env, tmp_path):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    with make_env("A") as env:
        d = _com_resumo(env)
        aceita, *_ = S.manifestar_documento(abrir_de(env), Sefaz(ret_evento(573, "Duplicidade de evento")).client, cert, d.id)
        assert aceita


def test_nota_confirmada_nao_pode_ser_desconhecida_depois(make_env, tmp_path):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    sefaz = Sefaz(ret_evento(), ret_evento())
    with make_env("A") as env:
        d = _com_resumo(env)
        S.manifestar_documento(abrir_de(env), sefaz.client, cert, d.id, "confirmar")
        with pytest.raises(manifestacao.ErroManifestacao, match="não se desfaz"):
            S.manifestar_documento(abrir_de(env), sefaz.client, cert, d.id, "desconhecer")
        assert len(sefaz.pedidos) == 1


def test_so_nfe_pode_ser_manifestada(make_env, tmp_path):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    with make_env("A") as env:
        d = env["dfe.documento"].create({"servico": "cte", "nsu": "1", "tipo": "cte", "chave": chave(9),
                                         "xml": "<x/>", "sha256": "0" * 64})
        with pytest.raises(manifestacao.ErroManifestacao, match="só NF-e"):
            S.manifestar_documento(abrir_de(env), Sefaz().client, cert, d.id)


def test_ciencia_automatica_so_roda_se_a_empresa_ligou(make_env, tmp_path):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    sefaz = Sefaz(ret_evento())
    with make_env("A") as env:
        _com_resumo(env)
        assert S.manifestar_pendentes(abrir_de(env), sefaz.client, cert) == 0 and not sefaz.pedidos
        from mooduo.addons.mooduo_settings.models import set_values

        set_values(env, {"dfe.ciencia_automatica": True})
        assert S.manifestar_pendentes(abrir_de(env), sefaz.client, cert) == 1 and len(sefaz.pedidos) == 1


# --------------------------------------------------------------------------- módulo
def test_modulo_instalado_e_com_configuracoes(database):
    assert "mooduo_dfe" in database
    from mooduo.addons.mooduo_settings.models import definition

    assert definition("dfe.ambiente").default_value() == "1"
    assert definition("dfe.intervalo").min == 60


# --------------------------------------------------------------------------- tela
@pytest.fixture(scope="module")
def web():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_tela_de_notas_recebidas(web, conn, companies):
    r = web.post("/login", data={"login": "ana", "senha": "mooduo"})
    assert r.status_code == 200
    t = web.get("/dfe").text
    assert "Nenhum documento baixado ainda" in t and "Falta o certificado" not in t   # sem aviso nem abas repetidas
    assert 'role="tab"' not in t
    for aba in ("nfe", "cte", "resumos", "erros"):
        assert web.get(f"/dfe?aba={aba}").status_code == 200
    # com um documento gravado (transação real, limpa no final)
    from mooduo import db
    from mooduo.addons.mooduo_dfe import servico as S

    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        S.gravar_documento(env, "nfe", resposta.Documento("000000000000042", "procNFe_v4.00.xsd", proc_nfe(42)))
    try:
        t = web.get("/dfe").text
        assert "FORNECEDOR LTDA" in t and "R$ 150,50" in t and "Autorizada" in t and "data-href" in t
        assert "FORNECEDOR" in web.get("/dfe?q=fornecedor").text
        assert "Nenhum documento encontrado" in web.get("/dfe?q=nao-existe").text
        rid = conn.execute("SELECT id FROM dfe_documento WHERE chave=%s", (chave(42),)).fetchone() or None
    finally:
        with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
            env.conn.execute("DELETE FROM dfe_documento WHERE nsu = '000000000000042'")
    # empresa B (bruno) nunca vê o que é da A
    web.post("/logout")
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    assert "FORNECEDOR LTDA" not in web.get("/dfe").text


def test_buscar_sem_certificado_explica_o_que_fazer(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    r = web.post("/dfe/buscar", follow_redirects=True)
    assert r.status_code == 200 and "certificado digital" in r.text

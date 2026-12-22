"""mooduo_dfe: ficha da nota (itens, totais, protocolo), DANFE em PDF anexado e manifestação dentro da ficha."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_dfe import impressao, leitura
from mooduo.addons.mooduo_dfe import servico as S
from mooduo.addons.mooduo_dfe.sefaz import resposta
from mooduo.addons.mooduo_dfe.sefaz.certificado import Certificado
from tests.test_dfe import NS, CNPJ_EMIT, Sefaz, chave, doc_zip, gerar_pfx, res_nfe, ret_evento, soap  # noqa: F401


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    monkeypatch.setattr(S, "PAUSA_ENTRE_LOTES", 0)
    monkeypatch.setattr(S, "PAUSA_MANIFESTACAO", 0)


def proc_completa(n: int) -> bytes:
    return (
        f'<nfeProc xmlns="{NS}" versao="4.00"><NFe><infNFe Id="NFe{chave(n)}" versao="4.00"><ide><natOp>Venda de mercadoria</natOp>'
        f"<mod>55</mod><serie>1</serie><nNF>{n}</nNF><dhEmi>2026-09-14T10:00:00-04:00</dhEmi><tpNF>1</tpNF><finNFe>1</finNFe></ide>"
        f"<emit><CNPJ>{CNPJ_EMIT}</CNPJ><xNome>FORNECEDOR LTDA</xNome><enderEmit><xLgr>Rua A</xLgr><nro>10</nro><xBairro>Centro</xBairro>"
        f"<xMun>Porto Velho</xMun><UF>RO</UF><CEP>76800000</CEP></enderEmit><IE>1234</IE></emit>"
        f"<dest><CNPJ>08777931000102</CNPJ><xNome>CLIENTE SA</xNome></dest>"
        f"<det nItem=\"1\"><prod><cProd>A1</cProd><cEAN>SEM GTIN</cEAN><xProd>Racao 25kg</xProd><NCM>23099090</NCM><CFOP>5102</CFOP>"
        f"<uCom>SC</uCom><qCom>10.0000</qCom><vUnCom>15.0500</vUnCom><vProd>150.50</vProd></prod></det>"
        f"<total><ICMSTot><vBC>0.00</vBC><vICMS>0.00</vICMS><vProd>150.50</vProd><vFrete>0.00</vFrete><vDesc>0.00</vDesc><vNF>150.50</vNF></ICMSTot></total>"
        f"<transp><modFrete>0</modFrete><transporta><xNome>TRANSPORTES RAPIDO</xNome></transporta></transp>"
        f"<cobr><dup><nDup>001</nDup><dVenc>2026-10-14</dVenc><vDup>150.50</vDup></dup></cobr>"
        f"<pag><detPag><tPag>15</tPag><vPag>150.50</vPag></detPag></pag><infAdic><infCpl>Pedido 77</infCpl></infAdic></infNFe></NFe>"
        f"<protNFe><infProt><nProt>111222333</nProt><cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe></nfeProc>"
    ).encode()


def _gravar(conn, companies, *docs_):
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        for nsu, schema, xml in docs_:
            S.gravar_documento(env, "nfe", resposta.Documento(f"{nsu:015d}", schema, xml))


def _limpar(conn, companies, *nsus):
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        env.conn.execute("DELETE FROM dfe_documento WHERE nsu = ANY(%s)", ([f"{n:015d}" for n in nsus],))
        env.conn.execute("DELETE FROM dfe_erro WHERE company_id = %s", (companies["A"],))


def _sql(conn, companies, consulta: str, params=()):
    """Consulta como a empresa A (a RLS esconde as linhas de quem não tem o contexto de empresa)."""
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        return env.conn.execute(consulta, params).fetchall()


def _id(conn, companies, nsu: int):
    return _sql(conn, companies, "SELECT id FROM dfe_documento WHERE nsu = %s", (f"{nsu:015d}",))[0][0]


def test_leitura_da_ficha_da_nfe():
    d = leitura.ler(proc_completa(5))
    assert d["natureza"] == "Venda de mercadoria" and d["tipo_operacao"] == "Saída" and d["numero"] == "5"
    assert d["emitente"]["nome"] == "FORNECEDOR LTDA" and d["emitente"]["cidade"] == "Porto Velho / RO"
    assert d["destinatario"]["nome"] == "CLIENTE SA"
    assert [(i["codigo"], str(i["quantidade"]), str(i["total"])) for i in d["itens"]] == [("A1", "10.0000", "150.50")]
    assert d["duplicatas"][0]["vencimento"] == "2026-10-14" and d["pagamentos"][0]["forma"] == "Boleto bancário"
    assert str(d["totais"]["Total da nota"]) == "150.50" and d["frete"] == "Por conta do emitente"
    assert d["protocolo"]["numero"] == "111222333" and d["informacoes"] == "Pedido 77"
    assert "erro" in leitura.ler(res_nfe(1)) and "erro" in leitura.ler(b"<nao-xml")
    assert leitura.ler_resumo(res_nfe(1))["situacao"] == "Autorizada"


def test_ficha_da_nota_completa_com_pdf_anexado(web, conn, companies, monkeypatch):
    chamadas = []
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: chamadas.append(tipo) or b"%PDF-1.4 fake")
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    _gravar(conn, companies, (61, "procNFe_v4.00.xsd", proc_completa(61)))
    try:
        rid = _id(conn, companies, 61)
        assert _sql(conn, companies, "SELECT pdf IS NOT NULL FROM dfe_documento WHERE id=%s", (rid,))[0][0]  # anexado ao baixar
        t = web.get(f"/dfe/{rid}").text
        for esperado in ("61 / 1", "Identificação", "o-ribbon-ok", "Autorizada", "Documento baixado da SEFAZ", "PDF do DANFE anexado", "Danfe NF-e", "Dados principais", "Participantes", "Cobrança e pagamento", "Protocolo", "FORNECEDOR LTDA", "Racao 25kg", "23099090", "Venda de mercadoria", "111222333",
                         "TRANSPORTES RAPIDO", "Boleto bancário", "Pedido 77", "DANFE (PDF)", f'src="/dfe/{rid}/pdf"',
                         "Ciência da operação", "Manifestar", "Confirmar a operação", "Desconhecer a operação", "Operação não realizada", "R$ 150,50"):
            assert esperado in t, esperado
        r = web.get(f"/dfe/{rid}/pdf")
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
        assert "attachment" in web.get(f"/dfe/{rid}/pdf?baixar=1").headers["content-disposition"]
        assert chamadas == ["nfe", "nfe", "nfe"]  # ao baixar e a cada impressão: o rodapé leva a data de impressão
    finally:
        _limpar(conn, companies, 61)


def test_nota_sem_pdf_gera_ao_abrir_e_guarda(web, conn, companies, monkeypatch):
    def falha(tipo, xml, *a, **k):
        raise impressao.ErroImpressao("variação do XML")

    monkeypatch.setattr(impressao, "gerar", falha)
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    _gravar(conn, companies, (65, "procNFe_v4.00.xsd", proc_completa(65)))  # a baixa não pode falhar por causa do PDF
    try:
        rid = _id(conn, companies, 65)
        assert not _sql(conn, companies, "SELECT pdf IS NOT NULL FROM dfe_documento WHERE id=%s", (rid,))[0][0]
        assert web.get(f"/dfe/{rid}/pdf").status_code == 422
        monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 depois")
        assert web.get(f"/dfe/{rid}/pdf").content == b"%PDF-1.4 depois"
        assert _sql(conn, companies, "SELECT pdf_em IS NOT NULL FROM dfe_documento WHERE id=%s", (rid,))[0][0]
    finally:
        _limpar(conn, companies, 65)


def test_ficha_do_resumo_explica_e_nao_tem_pdf(web, conn, companies):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    _gravar(conn, companies, (62, "resNFe_v1.01.xsd", res_nfe(62)))
    try:
        rid = _id(conn, companies, 62)
        t = web.get(f"/dfe/{rid}").text
        assert "Nota ainda não manifestada" in t and "só o resumo" in t and "Ciência da operação" in t and "o-ribbon-ok" in t and "Sem DANFE ainda" in t
        r = web.get(f"/dfe/{rid}/pdf")
        assert r.status_code == 422 and "resumo" in r.text
        lista = web.get("/dfe?aba=resumos").text
        assert "/manifestar" not in lista and f"/dfe/{rid}" in lista  # a lista só abre a ficha
    finally:
        _limpar(conn, companies, 62)


def test_manifestar_pela_ficha_baixa_o_xml_completo(web, conn, companies, tmp_path, monkeypatch):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    sefaz = Sefaz(ret_evento(), soap(ult=63, mx=63, docs=[doc_zip(63, "procNFe_v4.00.xsd", proc_completa(66))]))
    monkeypatch.setattr(S, "carregar_certificado", lambda env: cert)
    monkeypatch.setattr(Certificado, "sessao", lambda self: sefaz.client)
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 fake")
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    _gravar(conn, companies, (66, "resNFe_v1.01.xsd", res_nfe(66)))
    try:
        rid = _id(conn, companies, 66)
        r = web.post(f"/dfe/{rid}/manifestar", data={"tipo": "ciencia"}, follow_redirects=True)
        assert r.status_code == 200 and "XML completo e o DANFE já estão na nota" in r.text
        assert "210210" in sefaz.pedidos[0] and "consChNFe" in sefaz.pedidos[1]
        linhas = dict(_sql(conn, companies, "SELECT tipo, manifestacao FROM dfe_documento WHERE chave=%s", (chave(66),)))
        assert linhas["resumo_nfe"] == "ciencia" and "nfe" in linhas
        assert "Abrir a nota completa" in r.text and "Esta manifestação é definitiva" not in r.text  # ciência ainda permite as outras
    finally:
        _limpar(conn, companies, 66, 63)


def test_manifestar_sem_certificado_avisa_e_volta_para_a_ficha(web, conn, companies):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    _gravar(conn, companies, (64, "resNFe_v1.01.xsd", res_nfe(64)))
    try:
        rid = _id(conn, companies, 64)
        r = web.post(f"/dfe/{rid}/manifestar", data={"tipo": "ciencia"}, follow_redirects=True)
        assert r.status_code == 200 and "certificado digital" in r.text and "Nota ainda não manifestada" in r.text
        assert "Escolha o tipo" in web.post(f"/dfe/{rid}/manifestar", data={"tipo": "nada"}, follow_redirects=True).text
    finally:
        _limpar(conn, companies, 64)


def test_lista_e_ficha_sao_desenhadas_por_visoes_editaveis(web, conn, companies):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    _gravar(conn, companies, (71, "procNFe_v4.00.xsd", proc_completa(71)), (72, "resNFe_v1.01.xsd", res_nfe(72)))
    try:
        rid = _id(conn, companies, 71)
        # a baratinha mostra as visões que desenham a lista e a ficha, para editar
        lista = web.get("/dfe?debug=1").text
        assert "mooduo_dfe.documento_list" in lista and "Editar lista: visão principal" in lista
        ficha = web.get(f"/dfe/{rid}").text
        assert "mooduo_dfe.documento_form" in ficha and "Editar formulário: visão principal" in ficha and "Metadados" in ficha
        # busca por filtros e agrupar por, vindos da visão de busca
        assert "Sem manifestar" in lista and "Fornecedor" in lista
        sem = web.get("/dfe?aba=resumos&f=sem_manifestar").text
        assert "FORNECEDOR LTDA" in sem and "o-facet-filter" in sem
        assert "o-list-group" in web.get("/dfe?aba=resumos&g=situacao").text
        assert "o-list-group" not in web.get("/dfe?aba=resumos").text
        # editar a visão da lista muda a tela: tirar a coluna Série
        from mooduo import db
        from mooduo.addons.mooduo_studio import models as S
        from mooduo import views as V

        base = next(v for v in V.all_views(conn) if v.xml_id == "mooduo_dfe.documento_list")
        novo = __import__("re").sub(r'<field name="serie"\s*/>', "", base.arch)
        assert novo != base.arch
        conn.commit()  # a conexão do teste já abriu transação ao ler; sem isso a edição não chega ao servidor web
        with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
            S.save_view_override(env, "mooduo_dfe.documento_list", novo)
        try:
            assert ">Série</th>" not in web.get("/dfe").text
        finally:
            conn.commit()
            with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
                S.restore_view_override(env, "mooduo_dfe.documento_list")
        conn.commit()
        assert ">Série</th>" in web.get("/dfe").text
    finally:
        conn.commit()
        _limpar(conn, companies, 71, 72)


def test_ficha_da_nota_completa_tem_o_botao_dar_entrada(web, conn, companies):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    _gravar(conn, companies, (73, "procNFe_v4.00.xsd", proc_completa(73)), (74, "resNFe_v1.01.xsd", res_nfe(74)))
    try:
        completa = web.get(f"/dfe/{_id(conn, companies, 73)}").text
        assert 'action="/entrada/iniciar"' in completa and "Dar entrada" in completa
        assert 'name="documento_id"' in completa
        assert "Dar entrada" not in web.get(f"/dfe/{_id(conn, companies, 74)}").text   # resumo não dá entrada
    finally:
        _limpar(conn, companies, 73, 74)

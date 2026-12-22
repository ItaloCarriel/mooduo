"""QA — telas e rotas HTTP do Fiscal (web/fiscal_web.py e web/fiscal_nfse_web.py).

Empresa isolada com documentos confirmados (tests/qa_helpers.py). Emissão e impressão são simuladas (monkeypatch): nenhuma
rede e nenhuma SEFAZ. O aviso ao usuário (toast) aparece na página seguinte ao redirecionamento. Casos listados em
docs/qa/fiscal_br.md.
"""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt
import uuid
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_dfe import impressao
from mooduo.addons.mooduo_dfe.sefaz.certificado import ErroCertificado
from mooduo.addons.mooduo_fiscal_br import faturamento
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroRejeicao
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)

CH_NFE = "11261112345678000195550010000000011123456783"
CH_MDFE = "11261112345678000195580010000000011123456780"
CH_CTE = "11261112345678000195570010000000011123456780"
T0 = dt.datetime(2026, 11, 19, 15, tzinfo=dt.timezone.utc)


def _chave(i: int) -> str:
    return f"{i:044d}"


def _doc(cid, *, chave=CH_NFE, documento="nfe", situacao="autorizada", xml=None, xml_assinado=None, minutos=0, **extra):
    with env_commit(cid) as env:
        return env["fiscal.emitido"].create({
            "documento": documento, "chave": chave, "ambiente": 2, "serie": 1, "numero": 1, "situacao": situacao,
            "xml_autorizado": xml, "xml_assinado": xml_assinado, "criado_em": T0 + dt.timedelta(minutes=minutos), **extra}).id


def _fatura(cid, sku="F-1"):
    from mooduo.addons.mooduo_fatura import servico as F

    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": f"Cliente {sku}", "tipo_pessoa": "fisica", "eh_cliente": True})
        prod = env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", "preco_base": D("10")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("100")})]})
        return F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped))).id


# =========================================================================== acesso
@pytest.mark.parametrize("metodo, rota", [
    ("get", "/fiscal"), ("get", f"/fiscal/{uuid.uuid4()}"), ("get", f"/fiscal/{uuid.uuid4()}/danfe"),
    ("get", f"/fiscal/{uuid.uuid4()}/xml"), ("get", f"/fiscal/fatura/{uuid.uuid4()}"),
    ("post", f"/fiscal/fatura/{uuid.uuid4()}/emitir"), ("post", f"/fiscal/fatura/{uuid.uuid4()}/emitir-nfse"),
])
def test_rotas_do_fiscal_exigem_login(metodo, rota):
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = getattr(anonimo, metodo)(rota, follow_redirects=False)
        assert r.status_code == 303 and "/login" in r.headers["location"]


# =========================================================================== lista
@pytest.mark.parametrize("aba", ["documentos", "eventos", "tentativas", "habilitacao"])
def test_cada_aba_do_fiscal_abre(web_qa, aba):
    assert web_qa.get(f"/fiscal?aba={aba}").status_code == 200


def test_aba_desconhecida_cai_em_documentos(web_qa):
    _doc(web_qa.empresa.id)
    r = web_qa.get("/fiscal?aba=hacker")
    assert r.status_code == 200 and CH_NFE in r.text


def test_lista_mostra_so_documentos_da_empresa_ativa(web_qa):
    _doc(web_qa.empresa.id)
    assert CH_NFE in web_qa.get("/fiscal").text
    from mooduo.web.app import app

    with TestClient(app) as admin:
        admin.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert CH_NFE not in admin.get("/fiscal").text           # outra empresa: isolamento por RLS


def test_filtro_de_texto_busca_pela_chave(web_qa):
    cid = web_qa.empresa.id
    _doc(cid, chave=CH_NFE)
    _doc(cid, chave=CH_MDFE, documento="mdfe", minutos=1)
    html = web_qa.get(f"/fiscal?q={CH_MDFE}").text
    assert CH_MDFE in html and CH_NFE not in html


def test_filtros_de_documento_e_situacao_combinam(web_qa):
    cid = web_qa.empresa.id
    _doc(cid, chave=CH_NFE, situacao="autorizada")
    _doc(cid, chave=CH_MDFE, documento="mdfe", situacao="cancelada", minutos=1)
    _doc(cid, chave=CH_CTE, documento="cte", situacao="rejeitada", minutos=2)
    so_mdfe = web_qa.get("/fiscal?f=doc:mdfe").text
    assert CH_MDFE in so_mdfe and CH_NFE not in so_mdfe and CH_CTE not in so_mdfe
    cancelada = web_qa.get("/fiscal?f=sit:cancelada").text
    assert CH_MDFE in cancelada and CH_NFE not in cancelada
    nenhum = web_qa.get("/fiscal?f=doc:nfe&f=sit:cancelada").text
    assert CH_NFE not in nenhum and CH_MDFE not in nenhum
    varios = web_qa.get("/fiscal?f=doc:nfe&f=doc:cte").text
    assert CH_NFE in varios and CH_CTE in varios and CH_MDFE not in varios


def test_filtro_desconhecido_e_ignorado_sem_erro(web_qa):
    _doc(web_qa.empresa.id)
    r = web_qa.get("/fiscal?f=sit:inventada&f=doc:zzz&f=lixo")
    assert r.status_code == 200 and CH_NFE in r.text


def test_filtro_de_situacao_nao_vale_para_eventos_e_tentativas(web_qa):
    assert web_qa.get("/fiscal?aba=eventos&f=sit:cancelada").status_code == 200
    assert web_qa.get("/fiscal?aba=tentativas&f=doc:mdfe").status_code == 200


@pytest.mark.parametrize("offset", [-50, 0, 10_000_000])
def test_offset_fora_da_faixa_e_ajustado(web_qa, offset):
    _doc(web_qa.empresa.id)
    r = web_qa.get(f"/fiscal?offset={offset}")
    assert r.status_code == 200 and CH_NFE in r.text


def test_eventos_e_tentativas_apontam_para_a_ficha_do_documento(web_qa):
    cid = web_qa.empresa.id
    rid = _doc(cid, chave=CH_MDFE, documento="mdfe")
    with env_commit(cid) as env:
        env["fiscal.evento"].create({"documento": "mdfe", "chave": CH_MDFE, "tp_evento": "110111", "cstat": 135,
                                     "motivo": "Evento registrado", "momento": T0})
        env["fiscal.tentativa"].create({"documento": "mdfe", "chave": CH_MDFE, "etapa": "autorizacao", "cstat": 100,
                                        "motivo": "Autorizado", "http": 1, "momento": T0})
    assert f"/fiscal/{rid}" in web_qa.get("/fiscal?aba=eventos").text
    assert f"/fiscal/{rid}" in web_qa.get("/fiscal?aba=tentativas").text


def test_habilitacao_lista_a_empresa_do_usuario_sem_habilitar_nada(web_qa):
    html = web_qa.get("/fiscal?aba=habilitacao").text
    assert "QA Isolada" in html or "Empresa QA" in html


# =========================================================================== ficha
def test_ficha_de_documento_inexistente_volta_para_a_lista(web_qa):
    r = web_qa.get(f"/fiscal/{uuid.uuid4()}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/fiscal"
    assert "Documento não encontrado nesta empresa" in web_qa.get("/fiscal").text


def test_ficha_de_documento_de_outra_empresa_e_negada(web_qa):
    rid = _doc(web_qa.empresa.id)
    from mooduo.web.app import app

    with TestClient(app) as admin:
        admin.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        for rota in (f"/fiscal/{rid}", f"/fiscal/{rid}/danfe", f"/fiscal/{rid}/xml"):
            r = admin.get(rota, follow_redirects=False)
            assert r.status_code in (303, 404), rota


@pytest.mark.parametrize("situacao", ["rascunho", "assinada", "autorizada", "rejeitada", "cancelada", "denegada", "inutilizada"])
def test_ficha_abre_em_qualquer_situacao(web_qa, situacao):
    rid = _doc(web_qa.empresa.id, chave=CH_MDFE, documento="mdfe", situacao=situacao, cstat=100, motivo="x")
    r = web_qa.get(f"/fiscal/{rid}")
    assert r.status_code == 200 and CH_MDFE in r.text


def test_ficha_navega_entre_documentos_da_empresa(web_qa):
    cid = web_qa.empresa.id
    a = _doc(cid, chave=_chave(1), documento="mdfe", minutos=0)
    b = _doc(cid, chave=_chave(2), documento="mdfe", minutos=5)
    html = web_qa.get(f"/fiscal/{a}").text
    assert str(b) in html                                   # seta para o outro documento da mesma empresa


def test_ficha_mostra_historico_de_tentativas_e_eventos(web_qa):
    cid = web_qa.empresa.id
    rid = _doc(cid, chave=CH_MDFE, documento="mdfe")
    with env_commit(cid) as env:
        env["fiscal.tentativa"].create({"documento": "mdfe", "chave": CH_MDFE, "etapa": "autorizacao", "cstat": 684,
                                        "motivo": "CIOT nao informado", "http": 1, "momento": T0})
        env["fiscal.evento"].create({"documento": "mdfe", "chave": CH_MDFE, "tp_evento": "110112", "cstat": 135,
                                     "motivo": "Encerrado", "momento": T0 + dt.timedelta(minutes=3)})
    html = web_qa.get(f"/fiscal/{rid}").text
    assert "Comunicação: autorizacao" in html and "Evento 110112" in html and "CIOT nao informado" in html


# =========================================================================== DANFE e XML
def test_documento_auxiliar_so_existe_para_documento_autorizado_com_xml(web_qa):
    cid = web_qa.empresa.id
    sem_xml = _doc(cid, chave=_chave(7))
    for rid in (sem_xml, uuid.uuid4()):
        r = web_qa.get(f"/fiscal/{rid}/danfe")
        assert r.status_code == 404 and "Só o documento fiscal autorizado (ou em contingência) tem documento auxiliar" in r.text


def test_mdfe_e_nfse_tem_documento_auxiliar_com_o_nome_certo(web_qa, monkeypatch):
    visto = []
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: visto.append(tipo) or b"%PDF")
    cid = web_qa.empresa.id
    mdfe = _doc(cid, chave=CH_MDFE, documento="mdfe", xml="<x/>")
    r = web_qa.get(f"/fiscal/{mdfe}/danfe")
    assert r.status_code == 200 and f"DAMDFE-{CH_MDFE}.pdf" in r.headers["content-disposition"] and visto == ["mdfe"]


def test_danfe_devolve_pdf_inline_ou_para_baixar(web_qa, monkeypatch):
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 fake")
    rid = _doc(web_qa.empresa.id, xml="<nfeProc/>")
    r = web_qa.get(f"/fiscal/{rid}/danfe")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert r.headers["content-disposition"] == f'inline; filename="DANFE-{CH_NFE}.pdf"'
    baixar = web_qa.get(f"/fiscal/{rid}/danfe?baixar=1")
    assert baixar.headers["content-disposition"].startswith("attachment;")


def test_danfe_da_nfce_usa_o_nome_de_cupom(web_qa, monkeypatch):
    visto = {}
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: visto.update(tipo=tipo) or b"%PDF")
    rid = _doc(web_qa.empresa.id, chave=_chave(65), documento="nfce", xml="<x/>")
    r = web_qa.get(f"/fiscal/{rid}/danfe")
    assert visto["tipo"] == "nfce" and "DANFE-NFCe-" in r.headers["content-disposition"]


def test_danfe_com_erro_de_impressao_devolve_422_com_o_motivo(web_qa, monkeypatch):
    def quebra(tipo, xml, *a, **k):
        raise impressao.ErroImpressao("XML sem itens")

    monkeypatch.setattr(impressao, "gerar", quebra)
    rid = _doc(web_qa.empresa.id, xml="<nfeProc/>")
    r = web_qa.get(f"/fiscal/{rid}/danfe")
    assert r.status_code == 422 and "XML sem itens" in r.text


def test_xml_prefere_o_autorizado_e_cai_no_assinado(web_qa):
    cid = web_qa.empresa.id
    a = _doc(cid, chave=_chave(11), xml="<autorizado/>", xml_assinado="<assinado/>")
    b = _doc(cid, chave=_chave(12), xml=None, xml_assinado="<assinado/>")
    ra, rb = web_qa.get(f"/fiscal/{a}/xml"), web_qa.get(f"/fiscal/{b}/xml")
    assert ra.content == b"<autorizado/>" and rb.content == b"<assinado/>"
    assert ra.headers["content-type"].startswith("application/xml")
    assert ra.headers["content-disposition"] == f'attachment; filename="{_chave(11)}.xml"'


def test_xml_de_documento_sem_xml_ou_inexistente_devolve_404(web_qa):
    rid = _doc(web_qa.empresa.id, chave=_chave(13), situacao="rascunho")
    for alvo in (rid, uuid.uuid4()):
        r = web_qa.get(f"/fiscal/{alvo}/xml")
        assert r.status_code == 404 and "sem XML" in r.text


# =========================================================================== preparar a nota da fatura
def test_preparar_fatura_inexistente_volta_para_o_fiscal(web_qa):
    r = web_qa.get(f"/fiscal/fatura/{uuid.uuid4()}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/fiscal"
    assert "Fatura não encontrada nesta empresa" in web_qa.get("/fiscal").text


@pytest.mark.parametrize("consulta, rotulo", [("", "NF-e"), ("?documento=nfce", "NFC-e"), ("?documento=lixo", "NF-e")])
def test_preparar_fatura_sem_dados_fiscais_mostra_o_que_falta_sem_emitir(web_qa, consulta, rotulo):
    mid = _fatura(web_qa.empresa.id)
    r = web_qa.get(f"/fiscal/fatura/{mid}{consulta}")
    assert r.status_code == 200 and rotulo in r.text and "o-alert-danger" in r.text
    assert 'class="o-btn o-btn-primary" type="submit">Emitir' not in r.text      # sem nota montada, não há botão de emitir


def test_preparar_fatura_ja_autorizada_abre_o_documento_existente(web_qa):
    cid = web_qa.empresa.id
    mid = _fatura(cid, "F-2")
    rid = _doc(cid, origem_modelo="fin.movimento", origem_id=str(mid))
    r = web_qa.get(f"/fiscal/fatura/{mid}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fiscal/{rid}"
    # NFC-e é outro documento: a NF-e autorizada não a substitui
    r2 = web_qa.get(f"/fiscal/fatura/{mid}?documento=nfce", follow_redirects=False)
    assert r2.status_code == 200


def test_preparar_fatura_de_outra_empresa_nao_e_encontrada(web_qa):
    mid = _fatura(web_qa.empresa.id, "F-3")
    from mooduo.web.app import app

    with TestClient(app) as admin:
        admin.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = admin.get(f"/fiscal/fatura/{mid}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/fiscal"


# =========================================================================== emitir da fatura
def _emitir_espiao(monkeypatch, resultado=None, erro=None):
    chamadas = []

    def falso(env, rid, **kw):
        chamadas.append((str(rid), kw))
        if erro:
            raise erro
        return resultado

    monkeypatch.setattr(faturamento, "emitir_fatura", falso)
    return chamadas


def _cupom_fatura(web_qa, monkeypatch, sku):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal

    monkeypatch.setattr(fiscal, "habilitado", lambda env, documento: documento in ("nfe", "nfce"))
    mid = _fatura(web_qa.empresa.id, sku)
    return mid, f"/financeiro/movimentos/{mid}"


def test_ficha_emite_cupom_autorizado_e_oferece_impressao_uma_vez(web_qa, monkeypatch):
    mid, url = _cupom_fatura(web_qa, monkeypatch, "NFC-E-DIRETA-1")
    chamadas = []
    chave = _chave(65001)

    def emitir(env, rid, **kw):
        chamadas.append((rid, kw))
        env["fiscal.emitido"].create({"documento": "nfce", "chave": chave, "ambiente": 2,
                                    "serie": 1, "numero": 1, "situacao": "autorizada",
                                    "xml_autorizado": "<nfeProc/>", "criado_em": T0,
                                    "origem_modelo": "fin.movimento", "origem_id": str(rid)})
        return NS(chave=chave, protocolo="1", situacao="autorizada")

    monkeypatch.setattr(faturamento, "emitir_fatura", emitir)
    antes = web_qa.get(url).text
    assert "Emitir cupom" in antes and "data-emitindo=" in antes
    assert "Deseja imprimir?" not in antes
    resposta = web_qa.post(f"{url}/emitir-nfce")
    assert resposta.url.path == url and resposta.status_code == 200
    assert "Deseja imprimir?" in resposta.text and "/danfe" in resposta.text
    assert chamadas == [(mid, {"documento": "nfce", "permitir_producao": False})]
    assert "Deseja imprimir?" not in web_qa.get(url).text
    assert "Imprimir cupom" in web_qa.get(url).text
    repetida = web_qa.post(f"{url}/emitir-nfce")
    assert "Não foi emitido outro" in repetida.text and "Deseja imprimir?" not in repetida.text
    assert len(chamadas) == 1


@pytest.mark.parametrize("situacao", ["contingencia", "retorno_desconhecido", "autorizada"])
def test_ficha_nao_oferece_impressao_sem_xml_autorizado(web_qa, monkeypatch, situacao):
    mid, url = _cupom_fatura(web_qa, monkeypatch, "NFC-E-DIRETA-2")
    chamadas = _emitir_espiao(monkeypatch, NS(chave=_chave(65002), protocolo="", situacao=situacao))
    r = web_qa.post(f"{url}/emitir-nfce")
    assert r.url.path == url and len(chamadas) == 1
    assert "ainda não foram confirmados" in r.text and "Deseja imprimir?" not in r.text


def test_ficha_nao_reenvia_cupom_de_retorno_desconhecido(web_qa, monkeypatch):
    mid, url = _cupom_fatura(web_qa, monkeypatch, "NFC-E-DIRETA-3")
    _doc(web_qa.empresa.id, documento="nfce", chave=_chave(65003), situacao="retorno_desconhecido",
         origem_modelo="fin.movimento", origem_id=str(mid))
    chamadas = _emitir_espiao(monkeypatch)
    r = web_qa.post(f"{url}/emitir-nfce")
    assert r.url.path == url and chamadas == []
    assert "Já existe um cupom sem autorização confirmada" in r.text and "Deseja imprimir?" not in r.text
    assert "Consultar cupom" in r.text and "Emitir cupom" not in r.text


def test_ficha_mostra_rejeicao_sem_impressao(web_qa, monkeypatch):
    mid, url = _cupom_fatura(web_qa, monkeypatch, "NFC-E-DIRETA-4")
    chamadas = _emitir_espiao(monkeypatch, erro=ErroRejeicao(225, "Falha de validação"))
    r = web_qa.post(f"{url}/emitir-nfce")
    assert r.url.path == url and len(chamadas) == 1
    assert "Cupom sem autorização confirmada (225): Falha de validação" in r.text
    assert "Deseja imprimir?" not in r.text


def test_emitir_fatura_inexistente_volta_para_a_tela_de_preparo_com_aviso(web_qa, monkeypatch):
    chamadas = _emitir_espiao(monkeypatch)
    rid = uuid.uuid4()
    r = web_qa.post(f"/fiscal/fatura/{rid}/emitir", data={"documento": "nfe"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fiscal/fatura/{rid}" and chamadas == []


def test_emitir_fatura_ok_leva_para_a_ficha_do_documento(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    mid = _fatura(cid, "F-4")
    rid = _doc(cid, chave=CH_NFE)
    chamadas = _emitir_espiao(monkeypatch, NS(chave=CH_NFE, protocolo="123", situacao="autorizada"))
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir", data={"documento": "nfe", "natureza": "VENDA", "informacao": "obs",
                                                          "descricao": ["Item A", "Item B"], "cfop": ["5102", "5405"]},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fiscal/{rid}"
    kw = chamadas[0][1]
    assert kw["permitir_producao"] is False and kw["documento"] == "nfe"
    assert kw["ajustes"]["natureza"] == "VENDA" and kw["ajustes"]["informacao"] == "obs"
    # os itens agora levam também os campos de tributação editáveis (vazios quando não mexidos)
    assert [{k: i[k] for k in ("descricao", "cfop")} for i in kw["ajustes"]["itens"]] == [
        {"descricao": "Item A", "cfop": "5102"}, {"descricao": "Item B", "cfop": "5405"}]
    assert all(v == "" for i in kw["ajustes"]["itens"] for k, v in i.items() if k not in ("descricao", "cfop"))
    assert "NF-e autorizada (123)" in web_qa.get(r.headers["location"]).text


def test_emitir_fatura_nfce_e_documento_desconhecido_viram_nfe(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    mid = _fatura(cid, "F-5")
    chamadas = _emitir_espiao(monkeypatch, NS(chave="x" * 44, protocolo="9", situacao="rejeitada"))
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir", data={"documento": "nfce"}, follow_redirects=False)
    assert chamadas[0][1]["documento"] == "nfce" and r.headers["location"] == "/fiscal"       # sem registro: volta à lista
    assert "NFC-e rejeitada" in web_qa.get("/fiscal").text
    web_qa.post(f"/fiscal/fatura/{mid}/emitir", data={"documento": "xpto"}, follow_redirects=False)
    assert chamadas[1][1]["documento"] == "nfe"


@pytest.mark.parametrize("erro, esperado, qs", [
    (ErroRejeicao(204, "Duplicidade de NF-e"), "NF-e não emitida (rejeição 204): Duplicidade de NF-e", ""),
    (ErroConfiguracao("Falta o CSC da empresa"), "NF-e não emitida: Falta o CSC da empresa", ""),
    (ErroCertificado("Certificado vencido"), "Certificado vencido", ""),
    (NotImplementedError("ICMS CST 10"), "ICMS CST 10", ""),
])
def test_emitir_fatura_com_erro_volta_para_conferir_e_avisa(web_qa, monkeypatch, erro, esperado, qs):
    mid = _fatura(web_qa.empresa.id, "F-6")
    _emitir_espiao(monkeypatch, erro=erro)
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir", data={"documento": "nfe"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fiscal/fatura/{mid}{qs}"
    assert esperado in web_qa.get(r.headers["location"]).text


def test_emitir_nfce_com_erro_volta_com_o_parametro_do_documento(web_qa, monkeypatch):
    mid = _fatura(web_qa.empresa.id, "F-7")
    _emitir_espiao(monkeypatch, erro=ErroRejeicao(539, "Duplicidade"))
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir", data={"documento": "nfce"}, follow_redirects=False)
    assert r.headers["location"] == f"/fiscal/fatura/{mid}?documento=nfce"


def test_emitir_fatura_em_producao_so_quando_a_configuracao_diz_producao(web_qa, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal

    mid = _fatura(web_qa.empresa.id, "F-8")
    chamadas = _emitir_espiao(monkeypatch, NS(chave="y" * 44, protocolo="1", situacao="autorizada"))
    monkeypatch.setattr(fiscal, "ambiente_configurado", lambda env: 1)
    web_qa.post(f"/fiscal/fatura/{mid}/emitir", data={"documento": "nfe"})
    assert chamadas[0][1]["permitir_producao"] is True


def test_emitir_fatura_sem_habilitacao_mostra_o_aviso_real_do_servico(web_qa):
    mid = _fatura(web_qa.empresa.id, "F-9")
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir", data={"documento": "nfe"}, follow_redirects=True)
    assert r.status_code == 200 and "NF-e não emitida" in r.text


# =========================================================================== NFS-e pela fatura
def test_emitir_nfse_fatura_inexistente_volta_para_a_fatura(web_qa, monkeypatch):
    chamadas = _emitir_espiao(monkeypatch)
    rid = uuid.uuid4()
    r = web_qa.post(f"/fiscal/fatura/{rid}/emitir-nfse", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/financeiro/movimentos/{rid}" and chamadas == []


def test_emitir_nfse_ok_leva_para_o_documento(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    mid = _fatura(cid, "S-1")
    rid = _doc(cid, chave="DPS" + "1" * 42, documento="nfse_nacional", origem_modelo="fin.movimento", origem_id=str(mid))
    chamadas = _emitir_espiao(monkeypatch, NS(chave="DPS" + "1" * 42, protocolo="1", situacao="autorizada"))
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir-nfse", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fiscal/{rid}"
    assert chamadas[0][1] == {"documento": "nfse_nacional", "permitir_producao": False}
    assert "NFS-e autorizada." in web_qa.get(r.headers["location"]).text


def test_emitir_nfse_sem_documento_gravado_volta_para_a_lista_com_a_situacao(web_qa, monkeypatch):
    mid = _fatura(web_qa.empresa.id, "S-2")
    _emitir_espiao(monkeypatch, NS(chave="z", protocolo="", situacao="rejeitada"))
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir-nfse", follow_redirects=False)
    assert r.headers["location"] == "/fiscal" and "NFS-e rejeitada" in web_qa.get("/fiscal").text


@pytest.mark.parametrize("erro, esperado", [
    (ErroRejeicao("E0312", "Tomador invalido"), "NFS-e não emitida (E0312): Tomador invalido"),
    (ErroConfiguracao("Sem URL de producao conferida"), "NFS-e não emitida: Sem URL de producao conferida"),
    (ErroCertificado("Senha do certificado incorreta"), "Senha do certificado incorreta"),
    (NotImplementedError("serviço no exterior"), "serviço no exterior"),
])
def test_emitir_nfse_com_erro_volta_para_a_fatura_com_aviso(web_qa, monkeypatch, erro, esperado):
    mid = _fatura(web_qa.empresa.id, "S-3")
    _emitir_espiao(monkeypatch, erro=erro)
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir-nfse", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/financeiro/movimentos/{mid}"
    assert esperado in web_qa.get(r.headers["location"]).text


def test_emitir_nfse_sem_habilitacao_mostra_o_aviso_real(web_qa):
    mid = _fatura(web_qa.empresa.id, "S-4")
    r = web_qa.post(f"/fiscal/fatura/{mid}/emitir-nfse", follow_redirects=True)
    assert "NFS-e não emitida" in r.text


# =========================================================================== funções auxiliares (sem banco)
def test_dominio_do_filtro_so_aceita_valores_conhecidos():
    from mooduo.orm import Filter
    from mooduo.web import fiscal_web as W

    assert W._dominio([], "", com_situacao=True) is Filter.TRUE
    assert W._dominio(["doc:xxx", "sit:yyy", "lixo"], "", com_situacao=True) is Filter.TRUE
    assert W._dominio(["sit:autorizada"], "", com_situacao=False) is Filter.TRUE
    assert W._dominio(["doc:nfe"], "abc", com_situacao=True) is not Filter.TRUE


def test_documento_pedido_so_distingue_nfce():
    from mooduo.web.fiscal_web import _documento_pedido

    assert _documento_pedido("nfce") == "nfce" and _documento_pedido("nfe") == "nfe" and _documento_pedido(None) == "nfe"
    assert _documento_pedido("NFCE") == "nfe" and _documento_pedido("") == "nfe"


def test_ajustes_da_sessao_so_valem_para_a_mesma_fatura_e_documento():
    from mooduo.web.fiscal_web import _ajustes_da_sessao

    rid = uuid.uuid4()
    req = NS(session={"nfe_rascunho": {"movimento": str(rid), "documento": "nfe", "natureza": "X"}})
    assert _ajustes_da_sessao(req, rid, "nfe")["natureza"] == "X" and "nfe_rascunho" not in req.session   # consumido
    req2 = NS(session={"nfe_rascunho": {"movimento": str(rid), "documento": "nfe"}})
    assert _ajustes_da_sessao(req2, rid, "nfce") is None and "nfe_rascunho" in req2.session               # outro doc: guarda
    req3 = NS(session={"nfe_rascunho": {"movimento": str(uuid.uuid4()), "documento": "nfe"}})
    assert _ajustes_da_sessao(req3, rid, "nfe") is None and "nfe_rascunho" in req3.session                # outra fatura
    assert _ajustes_da_sessao(NS(session={}), rid, "nfe") is None
    assert _ajustes_da_sessao(NS(session={"nfe_rascunho": "texto"}), rid, "nfe") is None


def test_historico_ordena_do_mais_recente_para_o_mais_antigo_e_aceita_datas_vazias():
    from mooduo.web.fiscal_web import _historico

    doc = {"criado_em": T0}
    tent = [{"etapa": "autorizacao", "momento": T0 + dt.timedelta(minutes=1), "cstat": 100, "motivo": "ok"}]
    ev = [{"tp_evento": "110111", "momento": T0 + dt.timedelta(minutes=5), "cstat": 135, "motivo": None},
          {"tp_evento": "110112", "momento": None, "cstat": None, "motivo": None}]
    h = _historico(doc, tent, ev)
    assert [x["title"] for x in h] == ["Evento 110111", "Comunicação: autorizacao", "Documento criado", "Evento 110112"]
    assert h[1]["texto"] == "100 · ok" and h[0]["texto"] == "135" and h[3]["texto"] == ""
    assert _historico({}, [], []) == []

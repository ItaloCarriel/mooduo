"""QA — notas pendentes de transmissão (Fiscal › Notas pendentes) e formatos do DANFE na ficha.

Empresa isolada (tests/qa_helpers.py). A SEFAZ é simulada (monkeypatch no transmissor): nenhuma rede.
O que se prova: a lista mostra contingência/fila/erro (só NF-e/NFC-e), transmitir consulta a chave antes de
enviar (sem duplicar), rejeitada só é consultada, a fila de contingência é forçada no manual, a transmissão
automática é uma ação programada do cron/automações por empresa com resultado registrado, e a ficha da
NF-e/NFC-e oferece DANFE completo, simplificado/resumido, varejo, etiqueta e informe.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS

import pytest

from mooduo.addons.mooduo_dfe import impressao
from mooduo.addons.mooduo_fiscal_br import pendentes as P
from mooduo.addons.mooduo_fiscal_br import servico
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroTransporte
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)

T0 = dt.datetime(2026, 12, 22, 10, tzinfo=dt.timezone.utc)
XML = "<NFe><infNFe Id=\"NFe{chave}\"><ide><serie>1</serie><nNF>7</nNF></ide></infNFe></NFe>"


def _chave(i: int) -> str:
    return f"{i:044d}"


def _doc(cid, i, *, documento="nfe", situacao="assinada", numero=7, **extra):
    chave = _chave(i)
    with env_commit(cid) as env:
        return env["fiscal.emitido"].create({
            "documento": documento, "chave": chave, "ambiente": 2, "serie": 1, "numero": numero,
            "situacao": situacao, "modelo": 65 if documento == "nfce" else 55,
            "xml_assinado": XML.format(chave=chave), "criado_em": T0, **extra}).id


def _situacao(cid, rid):
    with env_commit(cid) as env:
        return env["fiscal.emitido"].browse([rid]).situacao


@pytest.fixture()
def sefaz(monkeypatch):
    """Contexto de emissão falso + transmissor simulado que grava como o de verdade (pelo repositório)."""
    chamadas = []
    monkeypatch.setattr(servico, "contexto_emissao",
                        lambda env, documento: NS(sessao=object(), assinador=None, ambiente=2))

    def adotar(xml, soap, repo, *, uf, ambiente, modelo=65, em=None, retorno=None):
        chamadas.append(("consulta", modelo))
        return None

    def autorizar(xml, soap, repo, *, uf, ambiente, modelo=65, permitir_producao=False, em=None, id_lote=None):
        chamadas.append(("envio", modelo))
        chave = xml.split('Id="NFe')[1][:44] if isinstance(xml, str) else xml.decode().split('Id="NFe')[1][:44]
        repo.gravar(chave, situacao="autorizada", cstat=100, motivo="Autorizado o uso da NF-e",
                    protocolo="113260000000001", xml_autorizado=xml)
        repo.registrar_tentativa(chave, "autorizacao", cstat=100, motivo="Autorizado", http=1)
        return T.Resultado(chave, "autorizada", 100, "Autorizado", "113260000000001", b"<proc/>")

    monkeypatch.setattr(T, "adotar_da_consulta", adotar)
    monkeypatch.setattr(T, "autorizar_xml", autorizar)
    return chamadas


# --------------------------------------------------------------------------- lista
def test_lista_mostra_contingencia_fila_e_erro_so_de_nfe_e_nfce(web_qa):
    cid = web_qa.empresa.id
    _doc(cid, 1, situacao="assinada")
    _doc(cid, 2, documento="nfce", situacao="contingencia", tp_emis=9)
    _doc(cid, 3, situacao="rejeitada", cstat=539, motivo="Duplicidade")
    _doc(cid, 4, situacao="autorizada", xml_autorizado="<proc/>")
    _doc(cid, 5, documento="cte", situacao="assinada")
    r = web_qa.get("/fiscal/pendentes")
    assert r.status_code == 200
    for texto in ("Notas pendentes", "Assinada, aguardando transmissão", "Contingência (fila)",
                  "Rejeitada (erro)", "539", "Transmitir todas as pendentes", "Transmissão automática"):
        assert texto in r.text, texto
    assert _chave(4) not in r.text and _chave(5) not in r.text
    assert "3 notas pendentes" in r.text


def test_pendentes_exige_login():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = anonimo.get("/fiscal/pendentes", follow_redirects=False)
        assert r.status_code == 303 and "/login" in r.headers["location"]


# --------------------------------------------------------------------------- transmissão manual
def test_transmitir_nfe_assinada_consulta_antes_de_enviar(web_qa, sefaz):
    cid = web_qa.empresa.id
    rid = _doc(cid, 11, situacao="assinada")
    r = web_qa.post(f"/fiscal/pendentes/{rid}/transmitir", follow_redirects=True)
    assert r.status_code == 200 and "1 autorizada(s)" in r.text
    assert sefaz == [("consulta", 55), ("envio", 55)]        # consulta a chave antes: sem duplicar
    assert _situacao(cid, rid) == "autorizada"


def test_retorno_desconhecido_adota_o_protocolo_sem_reenviar(web_qa, sefaz, monkeypatch):
    cid = web_qa.empresa.id
    rid = _doc(cid, 12, situacao="retorno_desconhecido")

    def adotar(xml, soap, repo, *, uf, ambiente, modelo=65, em=None, retorno=None):
        chave = _chave(12)
        repo.gravar(chave, situacao="autorizada", cstat=100, protocolo="113260000000002", xml_autorizado=xml)
        return T.Resultado(chave, "autorizada", 100, "Autorizado", "113260000000002", b"<proc/>",
                           adotado_da_consulta=True)

    monkeypatch.setattr(T, "adotar_da_consulta", adotar)
    r = web_qa.post(f"/fiscal/pendentes/{rid}/transmitir", follow_redirects=True)
    assert "protocolo adotado da consulta, sem reenvio" in r.text
    assert sefaz == []                                       # autorizar_xml nem foi chamado
    assert _situacao(cid, rid) == "autorizada"


def test_rejeitada_so_e_consultada_sem_reenviar_o_xml(web_qa, sefaz):
    cid = web_qa.empresa.id
    rid = _doc(cid, 13, situacao="rejeitada", cstat=232, motivo="IE do destinatário inválida")
    r = web_qa.post(f"/fiscal/pendentes/{rid}/transmitir", follow_redirects=True)
    assert "consultada" in r.text and "emita de novo pela origem" in r.text
    assert sefaz == [("consulta", 55)]                       # nenhum envio do XML rejeitado
    assert _situacao(cid, rid) == "rejeitada"
    with env_commit(cid) as env:
        tentativas = env["fiscal.tentativa"].search()
        assert any(t.etapa == "pendentes" for t in tentativas)


def test_sem_conexao_marca_retorno_desconhecido_e_para(web_qa, sefaz, monkeypatch):
    cid = web_qa.empresa.id
    rid = _doc(cid, 14, situacao="assinada")

    def sem_rede(xml, soap, repo, **kw):
        raise ErroTransporte("timeout")

    monkeypatch.setattr(T, "autorizar_xml", sem_rede)
    r = web_qa.post("/fiscal/pendentes/transmitir", data={"todas": "1"}, follow_redirects=True)
    assert "sem conexão com a SEFAZ" in r.text
    assert _situacao(cid, rid) == "retorno_desconhecido"


def test_contingencia_nfce_manual_forca_a_fila(web_qa, sefaz):
    cid = web_qa.empresa.id
    rid = _doc(cid, 15, documento="nfce", situacao="contingencia", tp_emis=9)
    with env_commit(cid) as env:
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfce = true WHERE id=%s", (cid,))
        env["fiscal.fila_nfce"].create({
            "emitido_id": rid, "chave": _chave(15), "serie": 1, "numero": 7, "dh_emi": T0, "dh_cont": T0,
            "estado": "contingencia", "tentativas": 2,
            "proxima_tentativa_em": T0 + dt.timedelta(days=1), "criado_em": T0, "atualizado_em": T0})
    r = web_qa.post("/fiscal/pendentes/transmitir", data={"todas": "1"}, follow_redirects=True)
    assert "1 autorizada(s)" in r.text
    assert sefaz == [("consulta", 65), ("envio", 65)]
    assert _situacao(cid, rid) == "autorizada"
    with env_commit(cid) as env:
        assert env["fiscal.fila_nfce"].search().estado == "autorizada"


def test_transmitir_marcadas_so_mexe_nas_marcadas(web_qa, sefaz):
    cid = web_qa.empresa.id
    a = _doc(cid, 16, situacao="assinada", numero=16)
    b = _doc(cid, 17, situacao="assinada", numero=17)
    web_qa.post("/fiscal/pendentes/transmitir", data={"ids": [str(a)]}, follow_redirects=True)
    assert _situacao(cid, a) == "autorizada" and _situacao(cid, b) == "assinada"


# --------------------------------------------------------------------------- transmissão automática (cron)
def test_automatico_liga_agenda_por_empresa_e_desliga(web_qa):
    cid = web_qa.empresa.id
    r = web_qa.post("/fiscal/pendentes/automatico",
                    data={"ativo": "1", "intervalo": "15", "unidade": "minutos"}, follow_redirects=True)
    assert "Transmissão automática ligada" in r.text and "a cada 15 minutos" in r.text
    with env_commit(cid) as env:
        cfg = P.automatico(env)
        assert cfg and cfg["ativo"] and cfg["intervalo"] == 15 and cfg["unidade"] == "minutos"
        linha = env.conn.execute(
            """SELECT a.kind, a.model FROM studio_cron c JOIN studio_action a ON a.id=c.action_id
               WHERE c.id=%s""", (cfg["id"],)).fetchone()
        assert linha == ("fiscal_pendentes", "fiscal.emitido")
    r = web_qa.get("/fiscal/pendentes")
    assert "Ligada" in r.text and "próxima execução" in r.text
    web_qa.post("/fiscal/pendentes/automatico", data={"intervalo": "15", "unidade": "minutos"},
                follow_redirects=True)
    with env_commit(cid) as env:
        assert P.automatico(env)["ativo"] is False


def test_acao_programada_transmite_e_registra_o_resultado(web_qa, sefaz):
    cid = web_qa.empresa.id
    rid = _doc(cid, 18, situacao="assinada")
    web_qa.post("/fiscal/pendentes/automatico",
                data={"ativo": "1", "intervalo": "1", "unidade": "horas"}, follow_redirects=True)
    from mooduo import db
    from mooduo.addons.mooduo_studio import automacao as AU

    with env_commit(cid) as env:
        cron_id = P.automatico(env)["id"]
        env.conn.execute("UPDATE studio_cron SET next_run = now() - interval '1 minute' WHERE id=%s", (cron_id,))
    with db.init_pool().connection() as conn:
        resultado = AU.run_cron(conn, cron_id)
    assert resultado["status"] == "ok" and resultado["n"] == 1
    assert any("1 autorizada(s)" in linha for linha in resultado["log"])
    assert _situacao(cid, rid) == "autorizada"
    with env_commit(cid) as env:
        cfg = P.automatico(env)
        assert cfg["ultima"] is not None and cfg["ultimo_status"] == "ok" and cfg["proxima"] > cfg["ultima"]
        auditoria = env.conn.execute(
            "SELECT detail FROM studio_audit WHERE action='ação executada' AND detail ? 'resultado' "
            "ORDER BY at DESC LIMIT 1").fetchone()
        assert auditoria and auditoria[0]["resultado"]["autorizadas"] == 1


def test_acao_fiscal_so_vale_no_modelo_do_documento_emitido(web_qa):
    from mooduo.addons.mooduo_studio import actions as A
    from mooduo.addons.mooduo_studio.models import StudioError

    with env_commit(web_qa.empresa.id) as env:
        with pytest.raises(StudioError):
            A.save_action(env, module=P.MODULO_AUTOMACAO, name="Errada", model="core.produto",
                          kind="fiscal_pendentes", binding=False)
        with pytest.raises(StudioError):
            A.save_action(env, module=P.MODULO_AUTOMACAO, name="Errada 2", model="fiscal.emitido",
                          kind="codigo", code="log('x')", binding=False)


# --------------------------------------------------------------------------- formatos do DANFE na ficha
@pytest.mark.parametrize("documento,rotulo", [("nfe", "DANFE completo"), ("nfce", "DANFE NFC-e completo")])
def test_ficha_oferece_todos_os_formatos(web_qa, documento, rotulo):
    cid = web_qa.empresa.id
    rid = _doc(cid, 21, documento=documento, situacao="autorizada", xml_autorizado="<proc/>")
    r = web_qa.get(f"/fiscal/{rid}")
    assert r.status_code == 200
    assert rotulo in r.text and "Imprimir Informe de Nota Fiscal" in r.text
    assert f"/fiscal/{rid}/danfe?formato=informe" in r.text
    assert f"/fiscal/{rid}/danfe?formato=varejo" not in r.text  # só quando XML declara tpImp=6 + QR
    for formato in ("simplificado", "etiqueta"):
        assert (f"/fiscal/{rid}/danfe?formato={formato}" in r.text) == (documento == "nfe")


def test_danfe_por_formato_e_resumido(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    from tests.test_qa_dfe_impressao import _nfe_tipo2

    rid = _doc(cid, 22, situacao="autorizada", xml_autorizado=_nfe_tipo2())
    vistos = []
    monkeypatch.setattr(impressao, "gerar_formato",
                        lambda xml, formato, env=None: vistos.append(formato) or b"%PDF-fake")
    r = web_qa.get(f"/fiscal/{rid}/danfe?formato=varejo")
    assert r.status_code == 200 and r.content == b"%PDF-fake"
    assert f"DANFE-varejo-{_chave(22)}.pdf" in r.headers["content-disposition"]
    r = web_qa.get(f"/fiscal/{rid}/danfe?formato=resumido")
    assert r.status_code == 200 and vistos == ["varejo", "simplificado"]
    assert web_qa.get(f"/fiscal/{rid}/danfe?formato=inventado").status_code == 404


def test_contingencia_imprime_da_ficha_com_xml_assinado(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    rid = _doc(cid, 23, documento="nfce", situacao="contingencia", tp_emis=9)
    r = web_qa.get(f"/fiscal/{rid}")
    assert "Imprimir DANFE NFC-e completo" in r.text and "Pendente de transmissão" in r.text
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, env=None, **kw: b"%PDF-" + xml.encode()[:20])
    r = web_qa.get(f"/fiscal/{rid}/danfe")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-<NFe>")


def test_gerar_formato_real_nos_quatro_formatos():
    chave = _chave(24)
    xml = f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe Id="NFe{chave}"><ide><mod>55</mod><tpNF>1</tpNF><serie>1</serie><nNF>7</nNF>
    <dhEmi>2026-12-22T10:00:00-04:00</dhEmi><tpAmb>2</tpAmb><tpEmis>1</tpEmis></ide>
    <emit><CNPJ>12345678000195</CNPJ><xNome>Loja Teste</xNome><IE>123</IE>
    <enderEmit><UF>RO</UF></enderEmit></emit>
    <dest><CPF>12345678909</CPF><xNome>Cliente</xNome><enderDest><UF>RO</UF></enderDest></dest>
    <det nItem="1"><prod><cProd>1</cProd><xProd>Produto</xProd><qCom>1</qCom><uCom>UN</uCom>
    <vUnCom>10.00</vUnCom><vProd>10.00</vProd></prod></det>
    <total><ICMSTot><vNF>10.00</vNF></ICMSTot></total></infNFe></NFe>
    <protNFe><infProt><chNFe>{chave}</chNFe><nProt>113260000000001</nProt></infProt></protNFe></nfeProc>"""
    from tests.test_qa_dfe_impressao import _nfe_tipo2

    for formato in ("simplificado", "varejo", "etiqueta", "informe"):
        pdf = impressao.gerar_formato(_nfe_tipo2() if formato == "varejo" else xml, formato)
        assert pdf[:5] == b"%PDF-" and len(pdf) > 1000, formato
    assert impressao.nome_arquivo("nfe", chave, "etiqueta") == f"DANFE-etiqueta-{chave}.pdf"
    with pytest.raises(impressao.ErroImpressao):
        impressao.gerar_formato(xml, "inventado")

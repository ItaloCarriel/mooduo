"""QA — serviço de distribuição DF-e (mooduo/addons/mooduo_dfe/servico.py): bordas e erros que o fluxo feliz não cobre.

SEFAZ simulada (httpx.MockTransport, a mesma de tests/test_dfe.py). Casos em docs/qa/dfe.md.
"""

from __future__ import annotations

import base64
import contextlib
import types

import pytest

from mooduo.addons.mooduo_dfe import impressao
from mooduo.addons.mooduo_dfe import servico as S
from mooduo.addons.mooduo_dfe.sefaz import distribuicao, manifestacao, resposta
from mooduo.addons.mooduo_dfe.sefaz.certificado import Certificado, ErroCertificado
from mooduo.orm import AccessError, Filter
from tests.qa_helpers import empresa_isolada, env_commit  # noqa: F401  (fixture)
from tests.test_dfe import Sefaz, chave, doc_zip, gerar_pfx, proc_nfe, res_nfe, soap


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    monkeypatch.setattr(S, "PAUSA_ENTRE_LOTES", 0)
    monkeypatch.setattr(S, "PAUSA_MANIFESTACAO", 0)
    monkeypatch.setattr(distribuicao, "ESPERA_ENTRE_TENTATIVAS", 0)


def abrir_de(env):
    return lambda: contextlib.nullcontext(env)


def docs(env, **f):
    dom = Filter.and_(*[Filter.eq(k, v) for k, v in f.items()]) if f else Filter.TRUE
    return env["dfe.documento"].search(dom, order="nsu")


def erros(env, etapa):
    return list(env["dfe.erro"].search(Filter.eq("etapa", etapa)))


# ------------------------------------------------------------------ helpers puros
def test_deve_descrever_o_resumo_com_contagens_ou_com_o_motivo_de_ter_sido_ignorado():
    r = S.Resumo("Empresa X", "nfe", novos=2, duplicados=1, erros=0, lotes=1, cstat=138)
    assert r.etiqueta == distribuicao.SERVICOS["nfe"]["etiqueta"]
    assert "2 novos, 1 repetidos, 0 erros (1 lotes, cStat 138)" in str(r)
    ign = S.Resumo("Empresa X", "cte", ignorada="em espera até 10/10 10:00")
    assert str(ign).endswith("em espera até 10/10 10:00") and "novos" not in str(ign)


@pytest.mark.parametrize("atual,novo,esperado", [
    ("000000000000010", "000000000000020", "000000000000020"), ("000000000000030", "000000000000020", "000000000000030"),
    (None, "5", "000000000000005"), ("7", None, "000000000000007"), ("", "", "000000000000000"),
    (None, "xyz", "000000000000000"),
])
def test_deve_escolher_o_maior_nsu_com_quinze_digitos_e_tolerar_lixo(atual, novo, esperado):
    assert S._maior_nsu(atual, novo) == esperado


@pytest.mark.parametrize("sefaz,nosso,esperado", [("100", "40", 60), ("40", "100", 0), (None, None, 0), ("x", "1", 0), ("5", "5", 0)])
def test_deve_contar_quantos_nsu_faltam_sem_ficar_negativo(sefaz, nosso, esperado):
    assert S._quantos_por_tras(sefaz, nosso) == esperado


def test_deve_guardar_a_situacao_que_veio_quando_a_leitura_fiscal_falha(monkeypatch):
    from mooduo.addons.mooduo_dfe import leitura

    def quebra(tipo, xml, *a, **k):
        raise ValueError("xml fora do padrão")
    monkeypatch.setattr(leitura, "situacao_fiscal", quebra)
    assert S._situacao(types.SimpleNamespace(tipo="nfe", xml=b"<x/>", situacao="Autorizada")) == "Autorizada"
    assert S._situacao(types.SimpleNamespace(tipo="nfe", xml=b"<x/>", situacao=None)) == ""


def test_deve_usar_a_situacao_do_protocolo_do_xml_quando_ele_traz_cstat(monkeypatch):
    xml = proc_nfe(1).replace(b"</nfeProc>", b'<protNFe><infProt><cStat>101</cStat></infProt></protNFe></nfeProc>')
    assert S._situacao(types.SimpleNamespace(tipo="nfe", xml=xml, situacao="x")) == "Cancelada"


def test_deve_ignorar_pdf_de_tipo_sem_layout_e_de_xml_que_a_biblioteca_recusa(monkeypatch):
    assert S._pdf_ou_nada("resumo_nfe", b"<x/>") is None
    assert S._pdf_ou_nada("nfe", b"<x/>", chave(1)) is None                         # ErroImpressao vira "sem PDF"
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 ok")
    assert S._pdf_ou_nada("nfe", b"<x/>") == b"%PDF-1.4 ok"


# ------------------------------------------------------------------ sincronizar: erros do lote
def test_deve_ignorar_empresa_com_uf_desconhecida_e_registrar_o_motivo(make_env):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET uf = 'ZZ' WHERE id = %s", (env.company_id,))
        sefaz = Sefaz()
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert "UF" in r.ignorada and "ZZ" in r.ignorada and not sefaz.pedidos
        assert any("ZZ" in e.mensagem for e in erros(env, "consulta"))


def test_deve_registrar_erro_e_reservar_proxima_consulta_quando_cstat_inesperado(make_env):
    sefaz = Sefaz(soap(215, "Rejeicao: falha no schema"))
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert r.erros == 1 and len(sefaz.pedidos) == 1
        assert "215" in erros(env, "consulta")[0].mensagem
        p = S.ponteiro(env, "nfe")
        assert p.ultimo_cstat == 215 and p.proxima_consulta > S._agora()


def test_deve_guardar_documento_que_nao_grava_e_seguir_com_o_resto_do_lote(make_env, monkeypatch):
    sefaz = Sefaz(soap(ult=2, mx=2, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1)),
                                          doc_zip(2, "procNFe_v4.00.xsd", proc_nfe(2))]))
    original = S.gravar_documento

    def falha_no_primeiro(env, servico, doc):
        if doc.nsu.endswith("1"):
            raise RuntimeError("disco cheio")
        return original(env, servico, doc)
    monkeypatch.setattr(S, "gravar_documento", falha_no_primeiro)
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert (r.novos, r.erros) == (1, 1)
        e = erros(env, "gravacao")
        assert len(e) == 1 and "disco cheio" in e[0].mensagem and e[0].conteudo           # XML guardado para reprocessar
        assert S.ponteiro(env, "nfe").ult_nsu == "000000000000002"                        # o ponteiro não fica preso


def test_deve_propagar_erro_de_acesso_entre_empresas_em_vez_de_engolir(make_env, monkeypatch):
    sefaz = Sefaz(soap(ult=1, mx=1, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))]))

    def nega(env, servico, doc):
        raise AccessError("outra empresa")
    monkeypatch.setattr(S, "gravar_documento", nega)
    with make_env("A") as env:
        with pytest.raises(AccessError):
            S.sincronizar(abrir_de(env), sefaz.client, "nfe")


def test_deve_parar_com_erro_quando_o_lote_nao_avanca_o_nsu(make_env):
    # a SEFAZ diz que há mais (maxNSU 9) mas devolve ultNSU 0: sem a trava seria laço infinito
    sefaz = Sefaz(soap(138, "Documento(s) localizado(s)", ult=0, mx=9, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))]),
                  soap(138, "x", ult=0, mx=9))
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert r.erros == 1 and len(sefaz.pedidos) == 1
        assert any("sem avanço" in e.mensagem for e in erros(env, "consulta"))


def test_deve_respeitar_o_limite_de_lotes_por_execucao(make_env, monkeypatch):
    monkeypatch.setattr(S, "MAX_LOTES_POR_EXECUCAO", 2)
    sefaz = Sefaz(*[soap(ult=i, mx=99, docs=[doc_zip(i, "procNFe_v4.00.xsd", proc_nfe(i))]) for i in (1, 2, 3)])
    with make_env("A") as env:
        r = S.sincronizar(abrir_de(env), sefaz.client, "nfe")
        assert r.lotes == 2 and r.novos == 2 and len(sefaz.pedidos) == 2
        assert S.ponteiro(env, "nfe").ult_nsu == "000000000000002" and not S.pode_consultar(env, "nfe")


# ------------------------------------------------------------------ buscar por chave
def test_deve_gravar_o_xml_completo_pedido_por_chave(make_env):
    sefaz = Sefaz(soap(138, "ok", ult=3, mx=3, docs=[doc_zip(3, "procNFe_v4.00.xsd", proc_nfe(3))]))
    with make_env("A") as env:
        assert S.buscar_chave(abrir_de(env), sefaz.client, "nfe", chave(3)) == 1
        assert f"<chNFe>{chave(3)}</chNFe>" in sefaz.pedidos[0]
        assert docs(env).chave == chave(3)
        # pedir de novo não duplica
        assert S.buscar_chave(abrir_de(env), Sefaz(soap(138, "ok", ult=3, mx=3, docs=[doc_zip(3, "procNFe_v4.00.xsd", proc_nfe(3))])).client,
                              "nfe", chave(3)) == 0
        assert len(docs(env)) == 1


def test_deve_registrar_erro_e_devolver_zero_quando_a_busca_por_chave_falha_na_rede(make_env):
    with make_env("A") as env:
        assert S.buscar_chave(abrir_de(env), Sefaz(status=403).client, "nfe", chave(4)) == 0
        e = erros(env, "consulta")
        assert len(e) == 1 and "consulta por chave" in e[0].mensagem and e[0].chave == chave(4)


def test_deve_registrar_erro_quando_a_busca_por_chave_volta_com_cstat_de_rejeicao(make_env):
    with make_env("A") as env:
        n = S.buscar_chave(abrir_de(env), Sefaz(soap(641, "Rejeicao: sem permissao")).client, "nfe", chave(5))
        assert n == 0 and "641" in erros(env, "consulta")[0].mensagem


# ------------------------------------------------------------------ PDF do documento
def test_deve_recusar_pdf_de_documento_inexistente(make_env):
    import uuid
    with make_env("A") as env:
        with pytest.raises(impressao.ErroImpressao, match="não encontrado"):
            S.pdf_do_documento(env, uuid.uuid4())


def test_deve_devolver_o_pdf_guardado_sem_gerar_de_novo(make_env, monkeypatch):
    # CT-e não leva data de impressão no rodapé: serve o PDF guardado
    with make_env("A") as env:
        S.gravar_documento(env, "cte", resposta.Documento("000000000000001", "procCTe_v4.00.xsd", proc_nfe(1)))
        d = docs(env)
        d.write({"pdf": b"%PDF-1.4 guardado"})
        monkeypatch.setattr(impressao, "gerar", lambda *a, **k: pytest.fail("não deveria regerar"))
        conteudo, nome = S.pdf_do_documento(env, d.id)
        assert conteudo == b"%PDF-1.4 guardado" and nome == f"DACTE-{chave(1)}.pdf"


def test_deve_regerar_o_danfe_na_impressao_para_a_data_do_rodape(make_env, monkeypatch):
    with make_env("A") as env:
        S.gravar_documento(env, "nfe", resposta.Documento("000000000000001", "procNFe_v4.00.xsd", proc_nfe(1)))
        d = docs(env)
        d.write({"pdf": b"%PDF-1.4 guardado"})
        monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 de agora")
        conteudo, nome = S.pdf_do_documento(env, d.id)
        assert conteudo == b"%PDF-1.4 de agora" and nome == f"DANFE-{chave(1)}.pdf"


def test_deve_gerar_e_guardar_o_pdf_quando_ainda_nao_existe(make_env, monkeypatch):
    with make_env("A") as env:
        S.gravar_documento(env, "nfe", resposta.Documento("000000000000001", "procNFe_v4.00.xsd", proc_nfe(1)))
        d = docs(env)
        monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 novo")
        conteudo, _ = S.pdf_do_documento(env, d.id)
        assert conteudo == b"%PDF-1.4 novo"
        assert bytes(docs(env).pdf) == b"%PDF-1.4 novo" and docs(env).pdf_em is not None


def test_deve_propagar_erro_de_impressao_quando_o_xml_nao_gera_pdf(make_env):
    with make_env("A") as env:
        S.gravar_documento(env, "nfe", resposta.Documento("000000000000001", "procNFe_v4.00.xsd", proc_nfe(1)))
        d = docs(env)
        d.write({"pdf": None})
        with pytest.raises(impressao.ErroImpressao):
            S.pdf_do_documento(env, d.id)                                            # proc_nfe de teste é enxuto demais para o DANFE


# ------------------------------------------------------------------ certificado
def test_deve_explicar_que_falta_certificado_quando_a_empresa_nao_tem(make_env):
    with make_env("A") as env:
        assert S.tem_certificado(env) is False
        with pytest.raises(ErroCertificado, match="não tem certificado digital"):
            S.carregar_certificado(env)


# ------------------------------------------------------------------ quarentena e manifestação
def test_deve_pular_na_quarentena_o_que_nao_tem_conteudo_ou_nsu_e_o_que_nao_decodifica(make_env):
    with make_env("A") as env:
        S.registrar_erro(env, "documento", "sem conteúdo", nsu="000000000000001")
        S.registrar_erro(env, "documento", "sem nsu", conteudo=base64.b64encode(proc_nfe(1)).decode())
        S.registrar_erro(env, "documento", "base64 torto", nsu="000000000000003", conteudo="@@@###", detalhe="procNFe_v4.00.xsd")
        assert S.reprocessar_quarentena(abrir_de(env)) == 0
        assert all(not e.resolvido for e in erros(env, "documento")) and len(docs(env)) == 0


def test_deve_reprocessar_quarentena_de_cte_no_servico_certo(make_env):
    cte = (b'<cteProc xmlns="http://www.portalfiscal.inf.br/cte"><CTe><infCte Id="CTe' + chave(8).encode() +
           b'"><ide><nCT>8</nCT></ide></infCte></CTe></cteProc>')
    with make_env("A") as env:
        S.registrar_erro(env, "documento", "ilegível", nsu="000000000000008", conteudo=base64.b64encode(cte).decode(),
                         detalhe="procCTe_v3.00.xsd")
        assert S.reprocessar_quarentena(abrir_de(env)) == 1
        assert docs(env).servico == "cte" and docs(env).tipo == "cte"


def test_deve_registrar_erro_e_seguir_quando_a_ciencia_automatica_falha_em_uma_nota(make_env, tmp_path, monkeypatch):
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    with make_env("A") as env:
        S.gravar_documento(env, "nfe", resposta.Documento("000000000000001", "resNFe_v1.01.xsd", res_nfe(1)))
        S.gravar_documento(env, "nfe", resposta.Documento("000000000000002", "resNFe_v1.01.xsd", res_nfe(2)))
        from mooduo.addons.mooduo_settings.models import set_values
        set_values(env, {"dfe.ciencia_automatica": True})
        docs(env).write({"data_documento": S._agora()})
        chamadas = []

        def manifestar(abrir, sessao, certificado, did, tipo="ciencia", justificativa=None):
            chamadas.append(did)
            if len(chamadas) == 1:
                raise manifestacao.ErroManifestacao("resposta ilegível", "<xml>detalhe</xml>")
            return True, 135, "ok"
        monkeypatch.setattr(S, "manifestar_documento", manifestar)
        assert S.manifestar_pendentes(abrir_de(env), Sefaz().client, cert) == 1          # uma falhou, a outra passou
        e = erros(env, "manifestacao")
        assert len(e) == 1 and "resposta ilegível" in e[0].mensagem and e[0].detalhe == "<xml>detalhe</xml>"


def test_nao_deve_manifestar_automaticamente_resumo_fora_do_prazo(make_env, tmp_path, monkeypatch):
    import datetime as dt
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    with make_env("A") as env:
        S.gravar_documento(env, "nfe", resposta.Documento("000000000000001", "resNFe_v1.01.xsd", res_nfe(1)))
        docs(env).write({"data_documento": S._agora() - dt.timedelta(days=S.PRAZO_MANIFESTACAO_DIAS + 5)})
        from mooduo.addons.mooduo_settings.models import set_values
        set_values(env, {"dfe.ciencia_automatica": True})
        monkeypatch.setattr(S, "manifestar_documento", lambda *a, **k: pytest.fail("fora do prazo não manifesta"))
        assert S.manifestar_pendentes(abrir_de(env), Sefaz().client, cert) == 0


def test_deve_recusar_manifestar_documento_inexistente(make_env, tmp_path):
    import uuid
    cert = Certificado(gerar_pfx(tmp_path), "senha")
    with make_env("A") as env:
        with pytest.raises(manifestacao.ErroManifestacao, match="não encontrado"):
            S.manifestar_documento(abrir_de(env), Sefaz().client, cert, uuid.uuid4())


# ------------------------------------------------------------------ executar (ciclo completo, com commit)
def _guardar_certificado(cid, tmp_path):
    with env_commit(cid) as env:
        caminho = gerar_pfx(tmp_path, cn=f"EMPRESA QA LTDA:{env.company.cnpj}")
        with open(caminho, "rb") as f:
            env.company.write({"cert_pfx": f.read(), "cert_senha": "senha"})


def test_deve_pular_empresa_sem_certificado_no_ciclo_completo(empresa_isolada, conn):
    resumos = S.executar(conn, empresas={empresa_isolada.id}, sessao_para=lambda cert: Sefaz().client)
    assert resumos == []


def test_deve_rodar_o_ciclo_completo_nfe_e_cte_e_gravar_o_que_a_sefaz_devolve(empresa_isolada, conn, tmp_path):
    _guardar_certificado(empresa_isolada.id, tmp_path)
    sefaz = Sefaz(soap(ult=1, mx=1, docs=[doc_zip(1, "procNFe_v4.00.xsd", proc_nfe(1))]), soap(137, "Nenhum documento localizado"))
    resumos = S.executar(conn, empresas={empresa_isolada.id}, sessao_para=lambda cert: sefaz.client)
    assert [r.servico for r in resumos] == ["nfe", "cte"] and resumos[0].novos == 1 and resumos[1].novos == 0
    with env_commit(empresa_isolada.id) as env:
        assert docs(env).chave == chave(1)
        assert S.ponteiro(env, "nfe").ult_nsu == "000000000000001"


def test_deve_registrar_erro_e_seguir_quando_o_certificado_da_empresa_e_invalido(empresa_isolada, conn, tmp_path):
    _guardar_certificado(empresa_isolada.id, tmp_path)
    with env_commit(empresa_isolada.id) as env:                                   # senha cifrada corrompida
        env.conn.execute("UPDATE core_company SET cert_senha_enc = 'lixo' WHERE id = %s", (empresa_isolada.id,))
    resumos = S.executar(conn, empresas={empresa_isolada.id}, sessao_para=lambda cert: Sefaz().client)
    assert len(resumos) == 1 and "chave de segurança" in resumos[0].ignorada
    with env_commit(empresa_isolada.id) as env:
        assert any("chave de segurança" in e.mensagem for e in erros(env, "consulta"))


def test_nao_deve_executar_o_ciclo_de_empresa_fora_da_lista(empresa_isolada, conn, tmp_path):
    _guardar_certificado(empresa_isolada.id, tmp_path)
    sefaz = Sefaz()
    assert S.executar(conn, empresas=set(), sessao_para=lambda cert: sefaz.client) == [] and not sefaz.pedidos


# ------------------------------------------------------------------ cifra da senha do certificado
def test_deve_cifrar_e_decifrar_a_senha_sem_guardar_texto_puro():
    from mooduo.addons.mooduo_dfe import cripto
    token = cripto.cifrar("s3nh@ çã")
    assert token != "s3nh@ çã" and "s3nh" not in token and cripto.decifrar(token) == "s3nh@ çã"
    assert cripto.cifrar("a") != cripto.cifrar("a")                                  # Fernet usa IV aleatório


@pytest.mark.parametrize("token", ["lixo", "", "gAAAAA-nao-e-fernet"])
def test_deve_explicar_quando_a_senha_guardada_nao_abre_mais(token):
    from mooduo.addons.mooduo_dfe import cripto
    with pytest.raises(ErroCertificado, match="chave de segurança"):
        cripto.decifrar(token)

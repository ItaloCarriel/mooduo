"""QA — telas e rotas HTTP do frete (web/frete_web.py): MDF-e, CT-e e CIOT.

Usa a empresa isolada com dados confirmados (tests/qa_helpers.py). Os serviços fiscais/ANTT são trocados por dublês
(monkeypatch): nenhuma rede. O aviso ao usuário (toast) aparece na página seguinte ao redirecionamento. Casos listados em
docs/qa/frete.md.
"""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import uuid
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_dfe.sefaz.certificado import ErroCertificado
from mooduo.addons.mooduo_fiscal_br import servico as fiscal
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroRejeicao, ErroTransporte
from mooduo.addons.mooduo_frete import servico as frete
from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)

CH_NFE = "11261112345678000195550010000000011123456783"


def _viagem(cid, **vals):
    with env_commit(cid) as env:
        return env["frete.viagem"].create(vals).id


def _emitida(cid, **vals):
    rid = _viagem(cid, **vals)
    with env_commit(cid) as env:
        env["frete.viagem"].browse([rid]).write({"estado": "emitida", "mdfe_chave": CH_NFE, "mdfe_protocolo": "911260000000001"})
    return rid


def _ficha(cid, **vals):
    with env_commit(cid) as env:
        return env["frete.conhecimento"].create(vals).id


def _espiao(monkeypatch, modulo, nome, *, efeito=None):
    """Troca ``modulo.nome`` por um dublê que guarda (args, kwargs) e, se pedido, levanta ``efeito``."""
    chamadas = []

    def falso(*a, **kw):
        chamadas.append((a, kw))
        if efeito is not None:
            raise efeito
        return None

    monkeypatch.setattr(modulo, nome, falso)
    return chamadas


def _aviso(r):
    return r.text


# =========================================================================== acesso
@pytest.mark.parametrize("metodo, rota", [
    ("get", "/frete/viagens"), ("get", "/frete/veiculos"), ("get", "/frete/condutores"), ("get", "/frete/conhecimentos"),
    ("get", f"/frete/viagens/{uuid.uuid4()}/encerrar"), ("get", f"/frete/viagens/{uuid.uuid4()}/cancelar"),
    ("get", f"/frete/fatura/{uuid.uuid4()}"), ("get", f"/frete/carrinho/{uuid.uuid4()}"),
    ("post", f"/frete/viagens/{uuid.uuid4()}/emitir-mdfe"), ("post", f"/frete/viagens/{uuid.uuid4()}/encerrar"),
    ("post", f"/frete/viagens/{uuid.uuid4()}/cancelar"), ("post", f"/frete/viagens/{uuid.uuid4()}/gerar-ciot"),
    ("post", f"/frete/viagens/{uuid.uuid4()}/declarar-ciot"), ("post", f"/frete/viagens/{uuid.uuid4()}/encerrar-ciot"),
    ("post", f"/frete/conhecimentos/{uuid.uuid4()}/emitir-cte"), ("post", f"/frete/conhecimentos/{uuid.uuid4()}/cancelar"),
    ("post", "/frete/api/preencher"),
])
def test_rotas_do_frete_exigem_login(metodo, rota):
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        kw = {"json": {"modelo": "frete.viagem", "campo": "tp_emit", "valor": "1"}} if metodo == "post" else {}
        r = getattr(anonimo, metodo)(rota, follow_redirects=False, **kw)
        assert r.status_code == 303 and "/login" in r.headers["location"]


def test_listas_e_formularios_do_frete_abrem(web_qa):
    for rota in ("/frete/viagens", "/frete/viagens/novo", "/frete/veiculos", "/frete/veiculos/novo", "/frete/condutores",
                 "/frete/condutores/novo", "/frete/conhecimentos", "/frete/conhecimentos/novo"):
        assert web_qa.get(rota).status_code == 200, rota


def test_ficha_da_viagem_mostra_o_botao_de_emitir_so_em_rascunho(web_qa):
    rid = _viagem(web_qa.empresa.id)
    html = web_qa.get(f"/frete/viagens/{rid}").text
    assert "Emitir MDF-e" in html and f"/frete/viagens/{rid}/emitir-mdfe" in html and "Encerrar viagem" not in html


def test_ficha_da_viagem_emitida_mostra_encerrar_cancelar_e_ver_no_fiscal(web_qa):
    rid = _emitida(web_qa.empresa.id)
    html = web_qa.get(f"/frete/viagens/{rid}").text
    assert "Encerrar viagem" in html and "Cancelar MDF-e" in html and "Ver no Fiscal" in html and "Emitir MDF-e" not in html


# =========================================================================== emitir / erros da camada de ação
def test_emitir_sem_habilitacao_mostra_aviso_e_volta_para_a_viagem(web_qa):
    rid = _viagem(web_qa.empresa.id)
    r = web_qa.post(f"/frete/viagens/{rid}/emitir-mdfe", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/frete/viagens/{rid}"
    assert "não está habilitada" in web_qa.get(r.headers["location"]).text


def test_emitir_registro_inexistente_nao_chega_ao_servico_e_avisa_que_nao_esta_disponivel(web_qa, monkeypatch):
    rid = uuid.uuid4()
    chamadas = _espiao(monkeypatch, frete, "emitir_viagem")
    r = web_qa.post(f"/frete/viagens/{rid}/emitir-mdfe", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/frete/viagens/{rid}"
    # a ficha genérica não acha o registro e devolve à lista com o próprio aviso (sobrepõe o da ação)
    final = web_qa.get(r.headers["location"], follow_redirects=True)
    assert final.status_code == 200 and "não está disponível nesta empresa" in final.text and chamadas == []


@pytest.mark.xfail(strict=True, reason="BUG-WEB-01 (docs/qa/BUGS_frete_fiscal_web.md)")
def test_aviso_de_registro_ausente_deve_concordar_com_o_genero_do_cadastro(web_qa):
    final = web_qa.get(f"/frete/viagens/{uuid.uuid4()}", follow_redirects=True)
    assert "Essa viagem não está disponível" in final.text         # viagem é feminino; o texto genérico diz "Esse viagem"


def test_emitir_viagem_de_outra_empresa_nao_deve_chegar_ao_servico(web_qa, monkeypatch):
    # Arrange: a viagem existe, mas na empresa isolada; o usuário admin da demonstração não a enxerga
    rid = _viagem(web_qa.empresa.id)
    chamadas = _espiao(monkeypatch, frete, "emitir_viagem")
    from mooduo.web.app import app

    with TestClient(app) as admin:
        admin.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        # Act
        r = admin.post(f"/frete/viagens/{rid}/emitir-mdfe", follow_redirects=True)
    # Assert
    assert "não está disponível nesta empresa" in r.text and chamadas == []


def test_emitir_com_sucesso_chama_o_servico_em_homologacao_e_avisa(web_qa, monkeypatch):
    rid = _viagem(web_qa.empresa.id)
    chamadas = _espiao(monkeypatch, frete, "emitir_viagem")
    r = web_qa.post(f"/frete/viagens/{rid}/emitir-mdfe", follow_redirects=True)
    assert "MDF-e autorizado" in r.text
    (args, kw), = chamadas
    assert str(args[1]) == str(rid) and kw == {"permitir_producao": False}


def test_emitir_em_producao_so_libera_quando_a_configuracao_diz_producao(web_qa, monkeypatch):
    rid = _viagem(web_qa.empresa.id)
    chamadas = _espiao(monkeypatch, frete, "emitir_viagem")
    monkeypatch.setattr(fiscal, "ambiente_configurado", lambda env: 1)
    web_qa.post(f"/frete/viagens/{rid}/emitir-mdfe")
    assert chamadas[0][1] == {"permitir_producao": True}


@pytest.mark.parametrize("erro, esperado", [
    (frete.FreteErro("Informe o condutor da viagem."), "Informe o condutor da viagem."),
    (ErroRejeicao(684, "CIOT nao informado"), "Rejeição 684: CIOT nao informado"),
    (ErroTransporte("falha de rede ao chamar sefaz"), "falha de rede ao chamar sefaz"),
    (ErroCertificado("Certificado vencido"), "Certificado vencido"),
    (NotImplementedError("ICMS CST 10"), "ICMS CST 10"),
    (ValueError("justificativa curta"), "justificativa curta"),
])
def test_erro_de_negocio_vira_aviso_amigavel_sem_derrubar_a_tela(web_qa, monkeypatch, erro, esperado):
    rid = _viagem(web_qa.empresa.id)
    _espiao(monkeypatch, frete, "emitir_viagem", efeito=erro)
    r = web_qa.post(f"/frete/viagens/{rid}/emitir-mdfe", follow_redirects=True)
    assert r.status_code == 200 and esperado in r.text and "MDF-e autorizado" not in r.text


# =========================================================================== encerrar / cancelar MDF-e
def test_form_de_encerrar_viagem_inexistente_volta_para_a_lista(web_qa):
    r = web_qa.get(f"/frete/viagens/{uuid.uuid4()}/encerrar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/frete/viagens"


@pytest.mark.parametrize("acao", ["encerrar", "cancelar"])
def test_form_de_acao_so_abre_para_viagem_emitida(web_qa, acao):
    rid = _viagem(web_qa.empresa.id)
    r = web_qa.get(f"/frete/viagens/{rid}/{acao}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/frete/viagens/{rid}"


def test_form_de_encerrar_mostra_campo_do_municipio(web_qa):
    rid = _emitida(web_qa.empresa.id)
    r = web_qa.get(f"/frete/viagens/{rid}/encerrar")
    assert r.status_code == 200 and "Encerrar a viagem" in r.text and 'name="cod_municipio"' in r.text and CH_NFE in r.text


def test_form_de_cancelar_pede_justificativa_obrigatoria(web_qa):
    rid = _emitida(web_qa.empresa.id)
    r = web_qa.get(f"/frete/viagens/{rid}/cancelar")
    assert r.status_code == 200 and "Cancelar o MDF-e" in r.text and 'name="justificativa"' in r.text


@pytest.mark.parametrize("digitado, enviado", [(" 1200401 ", "1200401"), ("", None), ("   ", None)])
def test_encerrar_envia_o_municipio_sem_espacos_ou_nada(web_qa, monkeypatch, digitado, enviado):
    rid = _emitida(web_qa.empresa.id)
    chamadas = _espiao(monkeypatch, frete, "encerrar_viagem")
    r = web_qa.post(f"/frete/viagens/{rid}/encerrar", data={"cod_municipio": digitado}, follow_redirects=True)
    assert "MDF-e encerrado" in r.text and chamadas[0][1] == {"cod_municipio": enviado}


def test_cancelar_envia_a_justificativa_digitada(web_qa, monkeypatch):
    rid = _emitida(web_qa.empresa.id)
    chamadas = _espiao(monkeypatch, frete, "cancelar_viagem")
    r = web_qa.post(f"/frete/viagens/{rid}/cancelar", data={"justificativa": "Documento incluido por engano"}, follow_redirects=True)
    assert "MDF-e cancelado" in r.text and chamadas[0][0][2] == "Documento incluido por engano"


def test_cancelar_sem_justificativa_sobe_o_aviso_do_servico(web_qa):
    rid = _emitida(web_qa.empresa.id)
    r = web_qa.post(f"/frete/viagens/{rid}/cancelar", data={}, follow_redirects=True)
    assert r.status_code == 200 and "MDF-e cancelado" not in r.text


def test_encerrar_viagem_sem_mdfe_autorizado_mostra_aviso_do_servico(web_qa):
    rid = _viagem(web_qa.empresa.id)
    r = web_qa.post(f"/frete/viagens/{rid}/encerrar", data={}, follow_redirects=True)
    assert "MDF-e autorizado" in r.text and "MDF-e encerrado" not in r.text


# =========================================================================== CIOT
@pytest.mark.parametrize("rota, funcao, ok", [("declarar-ciot", "declarar_ciot", "CIOT declarado à ANTT"),
                                              ("encerrar-ciot", "encerrar_ciot", "CIOT encerrado na ANTT")])
def test_acoes_do_ciot_chamam_o_servico_em_homologacao(web_qa, monkeypatch, rota, funcao, ok):
    rid = _viagem(web_qa.empresa.id, tp_emit="1")
    chamadas = _espiao(monkeypatch, frete, funcao)
    r = web_qa.post(f"/frete/viagens/{rid}/{rota}", follow_redirects=True)
    assert ok in r.text and chamadas[0][1] == {"permitir_producao": False}


def test_declarar_ciot_em_producao_envia_a_permissao_so_com_ambiente_de_producao(web_qa, monkeypatch):
    rid = _viagem(web_qa.empresa.id, tp_emit="1")
    chamadas = _espiao(monkeypatch, frete, "declarar_ciot")
    monkeypatch.setattr(fiscal, "ambiente_configurado", lambda env: 1)
    web_qa.post(f"/frete/viagens/{rid}/declarar-ciot")
    assert chamadas[0][1] == {"permitir_producao": True}


def test_declarar_ciot_sem_dados_mostra_a_lista_do_que_falta(web_qa):
    rid = _viagem(web_qa.empresa.id, tp_emit="1", ciot="123456789012")
    r = web_qa.post(f"/frete/viagens/{rid}/declarar-ciot", follow_redirects=True)
    assert "Para declarar o CIOT informe" in r.text or "não está habilitada" in r.text


def test_gerar_ciot_chama_o_gerador_e_avisa(web_qa, monkeypatch):
    rid = _viagem(web_qa.empresa.id, tp_emit="1")
    chamadas = _espiao(monkeypatch, frete, "gerar_ciot_id")
    r = web_qa.post(f"/frete/viagens/{rid}/gerar-ciot", follow_redirects=True)
    assert "CIOT gerado pela ANTT" in r.text and str(chamadas[0][0][1]) == str(rid)


def test_gerar_ciot_de_carga_propria_e_barrado_sem_chamar_a_antt(web_qa):
    rid = _viagem(web_qa.empresa.id, tp_emit="2")
    r = web_qa.post(f"/frete/viagens/{rid}/gerar-ciot", follow_redirects=True)
    assert "Carga própria não exige CIOT" in r.text


# =========================================================================== CT-e (ficha de frete)
def test_ficha_inexistente_nao_deve_emitir_cte(web_qa, monkeypatch):
    chamadas = _espiao(monkeypatch, frete, "emitir_conhecimento")
    r = web_qa.post(f"/frete/conhecimentos/{uuid.uuid4()}/emitir-cte", follow_redirects=True)
    assert "não está disponível nesta empresa" in r.text and chamadas == []


def test_emitir_cte_chama_o_servico_e_volta_para_a_ficha(web_qa, monkeypatch):
    fid = _ficha(web_qa.empresa.id)
    chamadas = _espiao(monkeypatch, frete, "emitir_conhecimento")
    r = web_qa.post(f"/frete/conhecimentos/{fid}/emitir-cte", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/frete/conhecimentos/{fid}"
    assert "CT-e autorizado" in web_qa.get(r.headers["location"]).text and chamadas[0][1] == {"permitir_producao": False}


def test_emitir_cte_sem_habilitacao_mostra_aviso(web_qa):
    fid = _ficha(web_qa.empresa.id)
    r = web_qa.post(f"/frete/conhecimentos/{fid}/emitir-cte", follow_redirects=True)
    assert "não está habilitada" in r.text


def test_form_de_cancelar_cte_so_abre_para_ficha_emitida(web_qa):
    fid = _ficha(web_qa.empresa.id)
    r = web_qa.get(f"/frete/conhecimentos/{fid}/cancelar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/frete/conhecimentos/{fid}"
    r2 = web_qa.get(f"/frete/conhecimentos/{uuid.uuid4()}/cancelar", follow_redirects=False)
    assert r2.status_code == 303 and r2.headers["location"] == "/frete/conhecimentos"


def test_form_de_cancelar_cte_abre_para_ficha_emitida_e_cancela_com_justificativa(web_qa, monkeypatch):
    fid = _ficha(web_qa.empresa.id)
    with env_commit(web_qa.empresa.id) as env:
        env["frete.conhecimento"].browse([fid]).write({"estado": "emitido", "cte_chave": CH_NFE})
    html = web_qa.get(f"/frete/conhecimentos/{fid}/cancelar").text
    assert "Cancelar o CT-e" in html and 'name="justificativa"' in html and "Cancelar CT-e" in web_qa.get(f"/frete/conhecimentos/{fid}").text
    chamadas = _espiao(monkeypatch, frete, "cancelar_conhecimento")
    r = web_qa.post(f"/frete/conhecimentos/{fid}/cancelar", data={"justificativa": "Servico nao prestado ao cliente"}, follow_redirects=True)
    assert "CT-e cancelado" in r.text and chamadas[0][0][2] == "Servico nao prestado ao cliente"


# =========================================================================== fichas a partir da fatura/carrinho
def test_ficha_de_fatura_inexistente_volta_para_a_fatura_com_aviso(web_qa):
    rid = uuid.uuid4()
    r = web_qa.get(f"/frete/fatura/{rid}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/financeiro/movimentos/{rid}"


def test_ficha_de_carrinho_inexistente_volta_para_o_carrinho(web_qa):
    rid = uuid.uuid4()
    r = web_qa.get(f"/frete/carrinho/{rid}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/carrinhos/{rid}"


def test_ficha_nasce_da_fatura_de_venda_e_reabre_a_mesma(web_qa):
    from mooduo.addons.mooduo_fatura import servico as F

    cid = web_qa.empresa.id
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Frete", "tipo_pessoa": "fisica", "eh_cliente": True})
        prod = env["core.produto"].create({"sku": "FRT-1", "nome": "Produto frete", "preco_base": D("10")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("150")})]})
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        mid = fat.id
    r1 = web_qa.get(f"/frete/fatura/{mid}", follow_redirects=False)
    assert r1.status_code == 303 and r1.headers["location"].startswith("/frete/conhecimentos/")
    r2 = web_qa.get(f"/frete/fatura/{mid}", follow_redirects=False)
    assert r2.headers["location"] == r1.headers["location"]                      # a mesma ficha, sem duplicar
    with env_commit(cid) as env:
        assert env["frete.conhecimento"].search_count(Filter.eq("movimento_id", mid)) == 1
        ficha = env["frete.conhecimento"].search(Filter.eq("movimento_id", mid), limit=1)
        dados = dict(ficha._records[0])
        assert dados["valor_frete"] == D("150.00") and str(dados["remetente_id"]) == str(cli.id) and dados["tomador"] == "0"
    assert web_qa.get(r1.headers["location"]).status_code == 200


# =========================================================================== API de preenchimento
@pytest.mark.xfail(strict=True, reason="BUG-FRETE-02 (docs/qa/BUGS_frete_fiscal_web.md)")
def test_api_preencher_com_corpo_invalido_deve_devolver_4xx_e_nao_500(web_qa):
    r = web_qa.post("/frete/api/preencher", content=b"isto nao e json", headers={"content-type": "application/json"})
    assert 400 <= r.status_code < 500


@pytest.mark.xfail(strict=True, reason="BUG-FRETE-03 (docs/qa/BUGS_frete_fiscal_web.md)")
def test_api_preencher_sem_login_deve_pedir_login_mesmo_com_modelo_invalido():
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = anonimo.post("/frete/api/preencher", json={"modelo": "core.produto"}, follow_redirects=False)
        assert r.status_code in (303, 401)


@pytest.mark.xfail(strict=True, reason="BUG-FRETE-02 (docs/qa/BUGS_frete_fiscal_web.md)")
def test_api_preencher_sem_login_e_sem_corpo_deve_pedir_login_e_nao_dar_500():
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = anonimo.post("/frete/api/preencher", follow_redirects=False)
        assert r.status_code in (303, 401)


def test_api_preencher_modelo_fora_da_lista_devolve_vazio(web_qa):
    r = web_qa.post("/frete/api/preencher", json={"modelo": "core.produto", "campo": "nome", "valor": "x"})
    assert r.status_code == 200 and r.json() == {"preencher": {}}


def test_api_preencher_tipo_de_emissao_sugere_tipo_de_transportador(web_qa):
    r = web_qa.post("/frete/api/preencher", json={"modelo": "frete.viagem", "campo": "tp_emit", "valor": "1", "atuais": {}})
    assert r.json() == {"preencher": {"tp_transp": {"valor": "1"}}}


def test_api_preencher_sem_valor_ou_campo_desconhecido_devolve_vazio(web_qa):
    assert web_qa.post("/frete/api/preencher", json={"modelo": "frete.viagem", "campo": "tp_emit", "valor": ""}).json() == {"preencher": {}}
    assert web_qa.post("/frete/api/preencher", json={"modelo": "frete.viagem", "campo": "inexistente", "valor": "9"}).json() == {"preencher": {}}
    assert web_qa.post("/frete/api/preencher", json={}).json() == {"preencher": {}}


def test_api_preencher_cfop_pelas_ufs_de_partes_da_empresa(web_qa):
    with env_commit(web_qa.empresa.id) as env:
        a = env["core.parceiro"].create({"nome": "Rem", "tipo_pessoa": "fisica", "estado": "AM"})
        b = env["core.parceiro"].create({"nome": "Dest", "tipo_pessoa": "fisica", "estado": "AC"})
        a_id, b_id = str(a.id), str(b.id)
        cfop = env["entrada.cfop"].search(Filter.eq("codigo", "6353"), limit=1)        # o CFOP agora é relação
        esperado = {"cfop_id": {"valor": str(cfop.id), "label": cfop.display_name}}
    r = web_qa.post("/frete/api/preencher", json={"modelo": "frete.conhecimento", "campo": "remetente_id", "valor": a_id,
                                                  "atuais": {"destinatario_id": b_id}})
    assert r.json() == {"preencher": esperado}


def test_api_preencher_nao_enxerga_parceiro_de_outra_empresa(web_qa):
    # um parceiro da empresa A (demonstração) não pode alimentar sugestão para a empresa isolada
    from mooduo.web.app import app

    with TestClient(app) as admin:
        admin.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        outro = admin.post("/frete/api/preencher", json={"modelo": "frete.conhecimento", "campo": "remetente_id",
                                                         "valor": str(uuid.uuid4()), "atuais": {}})
    assert outro.json() == {"preencher": {}}


# =========================================================================== botões (sem banco)
class _SemDocumentoEmitido:
    """env falso: nenhum documento autorizado no Fiscal, então o botão "Imprimir DAMDFE/DACTE" não aparece."""

    def __getitem__(self, _model):
        return self

    def search(self, *_a, **_k):
        return None


_ENV = _SemDocumentoEmitido()


def _rec(**kw):
    base = dict(id=uuid.uuid4(), estado="rascunho", tp_emit="2", ciot="", ciot_estado=None, mdfe_chave=None, env=_ENV)
    base.update(kw)
    return NS(**base)


def _rotulos(botoes):
    return [b["label"] for b in botoes]


def test_botoes_da_viagem_sem_registro_ou_nao_gravada_sao_vazios():
    from mooduo.web.frete_web import botoes

    assert botoes(None) == [] and botoes(NS(id=None)) == []


@pytest.mark.parametrize("rec, esperado", [
    (dict(), ["Emitir MDF-e"]),
    (dict(tp_emit="1"), ["Emitir MDF-e", "Gerar CIOT"]),
    (dict(tp_emit="3"), ["Emitir MDF-e", "Gerar CIOT"]),
    (dict(tp_emit="1", ciot="123456789012"), ["Emitir MDF-e", "Declarar CIOT"]),
    (dict(tp_emit="1", ciot="123456789012", ciot_estado="declarado"), ["Emitir MDF-e"]),
    (dict(tp_emit="2", ciot="123456789012"), ["Emitir MDF-e"]),
    (dict(estado="emitida", ciot_estado="declarado", mdfe_chave=CH_NFE),
     ["Encerrar CIOT", "Encerrar viagem", "Cancelar MDF-e", "Ver no Fiscal"]),
    (dict(estado="encerrada", ciot_estado="declarado", mdfe_chave=CH_NFE), ["Encerrar CIOT", "Ver no Fiscal"]),
    (dict(estado="cancelada", mdfe_chave=CH_NFE), ["Ver no Fiscal"]),
    (dict(estado="emitida", mdfe_chave=CH_NFE), ["Encerrar viagem", "Cancelar MDF-e", "Ver no Fiscal"]),
])
def test_botoes_da_viagem_por_situacao_e_ciot(rec, esperado):
    from mooduo.web.frete_web import botoes

    assert _rotulos(botoes(_rec(**rec))) == esperado


def test_botao_emitir_pede_confirmacao_e_os_de_encerrar_e_cancelar_sao_links_get():
    from mooduo.web.frete_web import botoes

    emitir = botoes(_rec())[0]
    assert emitir["primary"] and emitir["confirm"] and emitir["url"].endswith("/emitir-mdfe") and "method" not in emitir
    enc = botoes(_rec(estado="emitida"))
    assert [b.get("method") for b in enc] == ["get", "get"]


def test_botoes_da_ficha_de_frete_por_situacao():
    from mooduo.web.frete_web import botoes_ficha

    base = dict(id=uuid.uuid4(), estado="rascunho", movimento_id=None, carrinho_id=None, cte_chave=None, env=_ENV)
    assert botoes_ficha(None) == [] and botoes_ficha(NS(id=None)) == []
    assert _rotulos(botoes_ficha(NS(**base))) == ["Emitir CT-e"]
    mid, cid = uuid.uuid4(), uuid.uuid4()
    assert _rotulos(botoes_ficha(NS(**{**base, "movimento_id": mid, "carrinho_id": cid}))) == ["Emitir CT-e", "Abrir fatura", "Abrir carrinho"]
    assert _rotulos(botoes_ficha(NS(**{**base, "estado": "emitido", "cte_chave": CH_NFE}))) == ["Cancelar CT-e", "Ver no Fiscal"]
    assert _rotulos(botoes_ficha(NS(**{**base, "estado": "cancelado", "cte_chave": CH_NFE}))) == ["Ver no Fiscal"]

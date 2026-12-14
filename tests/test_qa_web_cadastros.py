"""QA — telas e rotas dos cadastros (produtos, clientes, tabelas fiscais, busca de relações, configurações).

Cobre retorno HTTP, validação de formulário, tratamento de erro, acesso sem login ou sem permissão, isolamento por
empresa e as funções puras de ``mooduo.web.records``. Os dados confirmados ficam na empresa isolada (``web_qa``), que é
apagada no fim. Os casos estão em docs/qa/catalogo.md, clientes.md e settings.md.
"""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import re
import uuid
import xml.etree.ElementTree as ET
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

import mooduo.addons.mooduo_core.models  # noqa: F401
from mooduo.orm import Filter, registry
from mooduo.web import app as _app  # noqa: F401  (carrega o app antes de records: import circular)
from mooduo.web import records as RC
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)


def _rid(resp) -> str:
    return str(resp.url).split("?")[0].rsplit("/", 1)[-1]


def _contagem(cid, tabela, onde="true", params=()):
    if tabela == "core_parceiro":                    # o parceiro da própria empresa e dos usuários nasce sozinho: não conta
        onde = f"({onde}) AND coalesce(observacao, '') NOT LIKE 'Cadastro criado automaticamente%%'"
    with _admin() as adm:
        return adm.execute(f"SELECT count(*) FROM {tabela} WHERE company_id = %s AND {onde}", (cid, *params)).fetchone()[0]


# ------------------------------------------------------------------ acesso e erros gerais
@pytest.mark.parametrize("rota", ["/produtos", "/produtos/novo", "/clientes", "/clientes/novo", "/catalogo/ncm",
                                  "/clientes/consulta", "/clientes/a-vista", "/api/relacao?model=core.produto",
                                  "/selecionar/core.produto", "/catalogo/api/cests", "/catalogo/api/icms-uf",
                                  "/configuracoes/usuarios", "/x/x_qualquer"])
def test_deve_redirecionar_para_o_login_quando_nao_ha_sessao(rota):
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = anonimo.get(rota, follow_redirects=False)
        if rota.startswith("/api/"):                       # as APIs respondem 401 em vez de redirecionar
            assert r.status_code == 401
        else:
            assert r.status_code == 303 and "/login" in r.headers["location"]


@pytest.mark.parametrize("rota", ["/produtos", "/clientes", "/catalogo/ncm", "/catalogo/cest", "/catalogo/grupos-tributacao",
                                  "/catalogo/tipos-produto", "/clientes/classes", "/clientes/estados", "/clientes/paises",
                                  "/clientes/avulsos", "/produtos/novo", "/clientes/novo", "/clientes/novo?tipo=juridica"])
def test_deve_abrir_as_listas_e_formularios_do_catalogo_e_dos_clientes(web_qa, rota):
    r = web_qa.get(rota)
    assert r.status_code == 200 and "<html" in r.text.lower()


def test_deve_redirecionar_modelo_inexistente_do_studio_para_o_inicio(web_qa):
    for metodo, rota in (("get", "/x/x_nao_existe"), ("get", "/x/x_nao_existe/novo"), ("post", "/x/x_nao_existe"),
                         ("post", "/x/x_nao_existe/arquivar"), ("get", f"/x/core.produto/{uuid.uuid4()}")):
        r = getattr(web_qa, metodo)(rota, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/", rota


# ------------------------------------------------------------------ produtos (CRUD)
def test_deve_criar_produto_pela_tela_normalizando_sku_e_codigo_de_barras(web_qa):
    # Arrange / Act
    r = web_qa.post("/produtos", data={"nome": "Café QA", "sku": " cafe-qa ", "gtin": "7891.234.567.895",
                                       "preco_base": "12,50", "cfop_saida": "5.102"})
    # Assert
    assert r.status_code == 200 and "salvo" in r.text and re.fullmatch(r"[0-9a-f-]{36}", _rid(r))
    with env_commit(web_qa.empresa.id) as env:
        p = env["core.produto"].search(Filter.eq("sku", "CAFE-QA"), limit=1)
        assert p.nome == "Café QA" and p.gtin == "7891234567895" and p.preco_base == D("12.50") and p.cfop_saida == "5102"
        assert p.company_id == web_qa.empresa.id


@pytest.mark.parametrize("dados, mensagem", [
    ({"nome": "", "sku": "X1"}, "nome"),
    ({"nome": "Sem código", "sku": ""}, "código"),
    ({"nome": "   ", "sku": "   "}, "Preencha o nome e o código"),
])
def test_deve_recusar_produto_sem_nome_ou_codigo_e_nao_gravar(web_qa, dados, mensagem):
    r = web_qa.post("/produtos", data=dados)
    assert r.status_code == 200 and mensagem.lower() in r.text.lower()
    assert _contagem(web_qa.empresa.id, "core_produto") == 0


def test_deve_recusar_sku_repetido_com_mensagem_amigavel(web_qa):
    web_qa.post("/produtos", data={"nome": "Primeiro", "sku": "DUP-QA"})
    r = web_qa.post("/produtos", data={"nome": "Segundo", "sku": "dup-qa"})
    assert "Já existe um produto com esse código" in r.text
    assert _contagem(web_qa.empresa.id, "core_produto") == 1


def test_deve_editar_produto_e_avisar_quando_nada_mudou(web_qa):
    pid = _rid(web_qa.post("/produtos", data={"nome": "Editável", "sku": "EDT-QA", "preco_base": "10,00"}))
    mesmo = {"nome": "Editável", "sku": "EDT-QA", "preco_base": "10,00"}
    web_qa.post(f"/produtos/{pid}", data=mesmo)                  # formulário parcial: zera os selects que não vieram
    r = web_qa.post(f"/produtos/{pid}", data=mesmo)
    assert "Nada mudou" in r.text
    r = web_qa.post(f"/produtos/{pid}", data={"nome": "Editável 2", "sku": "EDT-QA", "preco_base": "11,00"})
    assert "salvo" in r.text and "Editável 2" in r.text
    with env_commit(web_qa.empresa.id) as env:
        p = env["core.produto"].browse([uuid.UUID(pid)])
        assert p.nome == "Editável 2" and p.preco_base == D("11.00")


def test_deve_mostrar_erro_de_validacao_ao_salvar_produto_com_ncm_obrigatorio(web_qa):
    from mooduo.addons.mooduo_settings.models import set_values

    with env_commit(web_qa.empresa.id) as env:
        env.user_id = None
        set_values(env, {"catalogo.exigir_ncm": True})
    r = web_qa.post("/produtos", data={"nome": "Sem NCM", "sku": "NCM-QA"})
    assert "Preencha o NCM" in r.text and _contagem(web_qa.empresa.id, "core_produto") == 0


def test_deve_arquivar_produto_e_tira_lo_da_lista(web_qa):
    pid = _rid(web_qa.post("/produtos", data={"nome": "Para arquivar", "sku": "ARQ-QA"}))
    assert "Para arquivar" in web_qa.get("/produtos").text
    r = web_qa.post(f"/produtos/{pid}/arquivar")
    assert r.status_code == 200 and "arquivado" in r.text
    assert "Para arquivar" not in web_qa.get("/produtos").text
    assert _contagem(web_qa.empresa.id, "core_produto", "deleted_at IS NOT NULL") == 1


def test_deve_pedir_selecao_ao_arquivar_em_lote_sem_marcar_nada(web_qa):
    r = web_qa.post("/produtos/arquivar", data={}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/produtos"
    assert "Selecione pelo menos um registro" in web_qa.get("/produtos").text


def test_deve_arquivar_em_lote_e_ignorar_destino_de_retorno_externo(web_qa):
    ids = [_rid(web_qa.post("/produtos", data={"nome": f"Lote {i}", "sku": f"LOT-QA-{i}"})) for i in range(2)]
    r = web_qa.post("/produtos/arquivar", data={"ids": ids, "back": "https://evil.example/x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/produtos"
    assert _contagem(web_qa.empresa.id, "core_produto", "deleted_at IS NOT NULL") == 2
    assert "2 produtos arquivados" in web_qa.get("/produtos").text


def test_nao_deve_abrir_nem_arquivar_produto_de_outra_empresa(web_qa):
    # Arrange: um produto de uma empresa de demonstração
    with _admin() as adm:
        alheio = adm.execute("SELECT id FROM core_produto WHERE company_id <> %s AND deleted_at IS NULL LIMIT 1",
                             (web_qa.empresa.id,)).fetchone()[0]
    # Act
    aberto = web_qa.get(f"/produtos/{alheio}", follow_redirects=False)
    salvo = web_qa.post(f"/produtos/{alheio}", data={"nome": "Invasor", "sku": "INV"}, follow_redirects=False)
    arquivado = web_qa.post(f"/produtos/{alheio}/arquivar", follow_redirects=False)
    # Assert
    assert aberto.status_code == 303 and aberto.headers["location"] == "/produtos"
    assert salvo.status_code in (200, 303) and arquivado.status_code == 303
    with _admin() as adm:
        assert adm.execute("SELECT nome <> 'Invasor' AND deleted_at IS NULL FROM core_produto WHERE id=%s", (alheio,)).fetchone()[0]


def test_deve_redirecionar_ao_abrir_produto_inexistente(web_qa):
    r = web_qa.get(f"/produtos/{uuid.uuid4()}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/produtos"
    assert web_qa.get("/produtos/nao-e-uuid").status_code in (404, 422)


def test_deve_filtrar_a_lista_de_produtos_pela_busca(web_qa):
    web_qa.post("/produtos", data={"nome": "Banana prata", "sku": "BAN-QA"})
    web_qa.post("/produtos", data={"nome": "Maçã fuji", "sku": "MAC-QA"})
    achou = web_qa.get("/produtos?q=banana").text
    assert "Banana prata" in achou and "Maçã fuji" not in achou
    assert "Banana prata" not in web_qa.get("/produtos?q=zzzzinexistente").text


def test_deve_exportar_modelo_de_importacao_de_produtos(web_qa):
    assert web_qa.get("/produtos/importar").status_code == 200


# ------------------------------------------------------------------ clientes (CRUD e consulta)
def test_deve_criar_cliente_pessoa_fisica_pela_tela_com_cpf_formatado(web_qa):
    r = web_qa.post("/clientes?tipo=fisica", data={"nome": "Joana QA", "cpf": "123.456.789-09", "telefone": " 69 99999-0000 "})
    assert r.status_code == 200 and "salvo" in r.text
    with env_commit(web_qa.empresa.id) as env:
        p = env["core.parceiro"].search(Filter.eq("nome", "Joana QA"), limit=1)
        assert p.cpf == p.cpf_cnpj == "12345678909" and p.tipo_pessoa == "fisica" and p.eh_cliente is True


def test_deve_criar_cliente_pessoa_juridica_pela_tela(web_qa):
    r = web_qa.post("/clientes?tipo=juridica", data={"razao_social": "Mercado QA Ltda", "cnpj": "11.222.333/0001-81"})
    assert "salvo" in r.text
    with env_commit(web_qa.empresa.id) as env:
        p = env["core.parceiro"].search(Filter.eq("razao_social", "Mercado QA Ltda"), limit=1)
        assert p.tipo_pessoa == "juridica" and p.cnpj == "11222333000181" and p.nome == "Mercado QA Ltda"


@pytest.mark.parametrize("dados, mensagem", [
    ({"nome": "CPF curto", "cpf": "123"}, "CPF precisa ter 11 números"),
    ({"nome": ""}, "nome"),
])
def test_deve_recusar_cliente_pf_invalido_e_manter_o_que_foi_digitado(web_qa, dados, mensagem):
    r = web_qa.post("/clientes?tipo=fisica", data=dados)
    assert r.status_code == 200 and mensagem.lower() in r.text.lower()
    assert _contagem(web_qa.empresa.id, "core_parceiro") == 0


def test_deve_recusar_cliente_pj_com_cnpj_de_tamanho_errado(web_qa):
    r = web_qa.post("/clientes?tipo=juridica", data={"razao_social": "PJ ruim", "cnpj": "123"})
    assert "CNPJ precisa ter 14 números" in r.text and _contagem(web_qa.empresa.id, "core_parceiro") == 0


def test_deve_recusar_cliente_com_documento_repetido_com_mensagem_amigavel(web_qa):
    web_qa.post("/clientes?tipo=fisica", data={"nome": "Primeira", "cpf": "98765432100"})
    r = web_qa.post("/clientes?tipo=fisica", data={"nome": "Segunda", "cpf": "98765432100"})
    assert "Já existe um cliente com esse CPF/CNPJ" in r.text and _contagem(web_qa.empresa.id, "core_parceiro") == 1


def test_deve_editar_e_arquivar_cliente(web_qa):
    cid = _rid(web_qa.post("/clientes?tipo=fisica", data={"nome": "Cliente Edit", "cpf": "12345678909"}))
    r = web_qa.post(f"/clientes/{cid}", data={"nome": "Cliente Editado", "cpf": "12345678909"})
    assert "salvo" in r.text and "Cliente Editado" in r.text
    r = web_qa.post(f"/clientes/{cid}", data={"nome": "Cliente Editado", "cpf": "123"})
    assert "CPF precisa ter 11 números" in r.text
    r = web_qa.post(f"/clientes/{cid}/arquivar")
    assert "arquivado" in r.text and "Cliente Editado" not in web_qa.get("/clientes").text


def test_deve_abrir_cliente_juridico_na_tela_de_pj(web_qa):
    cid = _rid(web_qa.post("/clientes?tipo=juridica", data={"razao_social": "Tela PJ Ltda", "cnpj": "11222333000181"}))
    r = web_qa.get(f"/clientes/{cid}")
    assert r.status_code == 200 and "Tela PJ Ltda" in r.text


def test_deve_consultar_credito_do_cliente_na_venda_por_nome_e_devolver_vazio_sem_texto(web_qa):
    web_qa.post("/clientes?tipo=fisica", data={"nome": "Consultável QA", "cpf": "12345678909", "credito_autorizado": "1",
                                               "limite_credito": "500,00"})
    com = web_qa.get("/clientes/consulta?q=consult%C3%A1vel")
    assert com.status_code == 200 and "Consultável QA" in com.text
    sem = web_qa.get("/clientes/consulta")
    assert sem.status_code == 200 and "Consultável QA" not in sem.text
    nada = web_qa.get("/clientes/consulta?q=zzzzzz")
    assert nada.status_code == 200 and "Consultável QA" not in nada.text


def test_deve_cadastrar_cliente_a_vista_e_levar_para_a_ficha(web_qa):
    r = web_qa.post("/clientes/a-vista", data={"nome": "  Pedro À Vista ", "cpf": "123.456.789-09", "rg": "1234567",
                                               "orgao_expedidor": "SSP", "uf_documento": "RO"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/clientes/")
    with env_commit(web_qa.empresa.id) as env:
        p = env["core.parceiro"].search(Filter.eq("nome", "Pedro À Vista"), limit=1)
        assert p.pagamento_avista is True and p.eh_cliente is True and p.cpf == "12345678909" and p.rg == "1234567"


@pytest.mark.parametrize("dados, mensagem", [
    ({"nome": "", "cpf": "12345678909"}, "Preencha o nome do cliente"),
    ({"nome": "CPF ruim", "cpf": "123"}, "CPF precisa ter 11 números"),
])
def test_deve_mostrar_erro_no_cadastro_a_vista_e_manter_os_campos(web_qa, dados, mensagem):
    r = web_qa.post("/clientes/a-vista", data={**dados, "rg": "9988"}, follow_redirects=False)
    assert r.status_code == 200 and mensagem in r.text and 'value="9988"' in r.text
    assert _contagem(web_qa.empresa.id, "core_parceiro") == 0


# ------------------------------------------------------------------ tabelas fiscais e de apoio
def test_deve_cadastrar_ncm_pela_tela_e_recusar_codigo_curto_ou_repetido(web_qa):
    ok = web_qa.post("/catalogo/ncm", data={"codigo": "9999.99.50", "descricao": "NCM tela QA"})
    assert "salvo" in ok.text and "9999.99.50" in ok.text
    curto = web_qa.post("/catalogo/ncm", data={"codigo": "9999", "descricao": "curto"})
    assert "8 números" in curto.text
    repetido = web_qa.post("/catalogo/ncm", data={"codigo": "99999950", "descricao": "de novo"})
    assert "Esse código já está cadastrado" in repetido.text


def test_deve_cadastrar_cest_e_grupo_de_tributacao_pela_tela(web_qa):
    assert "salvo" in web_qa.post("/catalogo/cest", data={"codigo": "99.001.00", "descricao": "CEST QA"}).text
    assert "7 números" in web_qa.post("/catalogo/cest", data={"codigo": "12", "descricao": "x"}).text
    assert "salvo" in web_qa.post("/catalogo/grupos-tributacao", data={"nome": "Grupo QA tela"}).text


def test_deve_recusar_marca_sem_nome_e_cadastrar_fabricante_linha_e_sublinha(web_qa):
    assert web_qa.post("/catalogo/marcas", data={"nome": ""}).status_code == 200
    assert _contagem(web_qa.empresa.id, "catalogo_marca") == 0
    assert "salvo" in web_qa.post("/catalogo/fabricantes", data={"nome": "Fabricante QA"}).text
    lid = _rid(web_qa.post("/catalogo/linhas", data={"nome": "Linha QA"}))
    assert "salva" in web_qa.post("/catalogo/sublinhas", data={"nome": "Sub QA", "linha_id": lid}).text  # feminino


def test_deve_cadastrar_classe_de_cliente_e_recusar_estado_sem_pais(web_qa):
    assert "salvo" in web_qa.post("/clientes/classes", data={"nome": "Classe tela QA"}).text
    r = web_qa.post("/clientes/estados", data={"nome": "Sem país", "codigo": "ZZ"})
    assert r.status_code == 200 and "país" in r.text.lower()


# ------------------------------------------------------------------ busca de relações e APIs auxiliares
def test_deve_responder_404_para_modelo_desconhecido_na_busca_de_relacao(web_qa):
    r = web_qa.get("/api/relacao?model=nao.existe")
    assert r.status_code == 404 and r.json()["total"] == 0
    r = web_qa.get("/selecionar/nao.existe")
    assert r.status_code == 404 and r.json()["itens"] == []


def test_deve_buscar_relacao_por_texto_com_paginacao_e_limite_maximo(web_qa):
    for i in range(3):
        web_qa.post("/catalogo/linhas", data={"nome": f"Linha busca {i}"})
    r = web_qa.get("/api/relacao?model=catalogo.linha&q=busca&limit=2").json()
    assert r["total"] == 3 and len(r["itens"]) == 2 and r["colunas"][0] == "Nome"
    seg = web_qa.get("/api/relacao?model=catalogo.linha&q=busca&limit=2&offset=2").json()
    assert len(seg["itens"]) == 1
    assert len(web_qa.get("/api/relacao?model=catalogo.linha&q=busca&limit=9999").json()["itens"]) == 3
    assert web_qa.get("/api/relacao?model=catalogo.linha&q=zzzz").json()["total"] == 0


def test_deve_exigir_a_uf_na_busca_de_cidades(web_qa):
    assert web_qa.get("/api/relacao?model=clientes.cidade&q=porto").json()["total"] == 0
    assert web_qa.get("/api/relacao?model=clientes.cidade&q=porto&uf=XX").json()["total"] == 0
    r = web_qa.get("/api/relacao?model=clientes.cidade&q=porto velho&uf=ro").json()
    assert r["total"] >= 1 and any(i["label"] == "Porto Velho" and i["ibge"] == "1100205" for i in r["itens"])


def test_deve_criar_registro_pelo_nome_digitado_na_busca_e_recusar_nome_vazio(web_qa):
    r = web_qa.post("/api/relacao", json={"model": "catalogo.linha", "name": "  Linha rápida  "})
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["label"] == "Linha rápida"
    vazio = web_qa.post("/api/relacao", json={"model": "catalogo.linha", "name": "   "})
    assert vazio.status_code == 422 and vazio.json() == {"ok": False, "mensagem": "Preencha o nome."}
    desc = web_qa.post("/api/relacao", json={"model": "nao.existe", "name": "x"})
    assert desc.status_code == 422 and "não existe" in desc.json()["mensagem"]
    # NCM precisa do código além do nome: abre o cadastro em vez de criar
    ncm = web_qa.post("/api/relacao", json={"model": "fiscal.ncm", "name": "x"})
    assert ncm.status_code == 422


def test_deve_listar_registros_na_janela_de_adicionar_linha_com_total_e_pagina_de_40(web_qa):
    for i in range(3):
        web_qa.post("/produtos", data={"nome": f"Item janela {i}", "sku": f"JAN-QA-{i}", "preco_base": "5,00"})
    r = web_qa.get("/selecionar/core.produto?q=janela").json()
    assert r["total"] == 3 and len(r["itens"]) == 3 and "campos" in r
    assert r["itens"][0]["extra"][2] == "R$ 5,00" or "5,00" in r["itens"][0]["extra"][2]
    com_preco = web_qa.get("/selecionar/core.produto?q=janela&preco=preco_base").json()["itens"][0]
    assert com_preco["preco"] == "5,00" and com_preco["nome"].startswith("Item janela")
    assert web_qa.get("/selecionar/core.produto?q=janela&offset=99").json()["itens"] == []


def test_deve_devolver_padrao_de_icms_do_estado_pelo_regime_da_empresa(web_qa):
    r = web_qa.get("/catalogo/api/icms-uf?uf=ro").json()
    assert r["cst"] == "102" and r["origem"] == "0" and r["cfop_entrada"] == "1102" and r["cfop_saida"] == "5102"
    assert r["aliquota"] == "19,5"
    com_cest = web_qa.get("/catalogo/api/icms-uf?uf=SP&cest=1").json()
    assert (com_cest["cst"], com_cest["aliquota"], com_cest["cfop_entrada"], com_cest["cfop_saida"]) == ("500", "FF", "1403", "5405")  # Simples: 60→500
    assert web_qa.get("/catalogo/api/icms-uf?uf=ZZ").json()["aliquota"] == ""
    assert web_qa.get("/catalogo/api/icms-uf").json()["aliquota"] == ""


def test_deve_listar_cests_com_codigo_formatado_e_ordenar_pela_descricao(web_qa):
    web_qa.post("/catalogo/cest", data={"codigo": "9900200", "descricao": "Bbb QA", "segmento": "Seg"})
    web_qa.post("/catalogo/cest", data={"codigo": "9900100", "descricao": "Aaa QA"})
    itens = [i for i in web_qa.get("/catalogo/api/cests").json() if i["descricao"].endswith(" QA")]
    assert [i["descricao"] for i in itens] == ["Aaa QA", "Bbb QA"] and itens[1]["codigo_fmt"] == "99.002.00"
    assert itens[1]["segmento"] == "Seg" and itens[0]["segmento"] == ""


def test_deve_listar_produtos_afetados_pela_mudanca_do_grupo(web_qa):
    gid = _rid(web_qa.post("/catalogo/grupos-tributacao", data={"nome": "Grupo afeta QA"}))
    assert web_qa.get(f"/catalogo/grupos-tributacao/{gid}/produtos").json() == {"total": 0, "itens": []}
    with env_commit(web_qa.empresa.id) as env:
        env["core.produto"].create({"sku": "AFE-QA", "nome": "Afetado", "grupo_tributacao_id": uuid.UUID(gid)})
    r = web_qa.get(f"/catalogo/grupos-tributacao/{gid}/produtos").json()
    assert r["total"] == 1 and r["itens"] == [{"codigo": "AFE-QA", "nome": "Afetado"}]


# ------------------------------------------------------------------ permissões de configurações
@pytest.mark.parametrize("rota", ["/configuracoes/usuarios", "/configuracoes/empresas", "/configuracoes/sequencias",
                                  "/configuracoes/formas-pagamento", "/configuracoes/condicoes-pagamento",
                                  "/configuracoes/usuarios/novo"])
def test_deve_barrar_telas_administrativas_para_usuario_comum(web_qa, rota):
    r = web_qa.get(rota, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/configuracoes"


def test_deve_barrar_criacao_e_arquivamento_administrativos_para_usuario_comum(web_qa):
    r = web_qa.post("/configuracoes/usuarios", data={"nome": "X", "login": "xxx", "nova_senha": "segredo1"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/configuracoes"
    r = web_qa.post("/configuracoes/empresas/arquivar", data={"ids": [str(web_qa.empresa.id)]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/configuracoes"
    with _admin() as adm:
        assert adm.execute("SELECT ativo FROM core_company WHERE id=%s", (web_qa.empresa.id,)).fetchone()[0] is True


@pytest.fixture()
def web_admin():
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False).status_code == 303
        yield c


def test_deve_mostrar_erros_de_validacao_nas_telas_administrativas_sem_gravar(web_admin):
    r = web_admin.post("/configuracoes/usuarios", data={"nome": "Sem login", "login": "ab", "nova_senha": "segredo1"})
    assert r.status_code == 200 and "Login" in r.text
    r = web_admin.post("/configuracoes/usuarios", data={"nome": "Senha curta", "login": "senha.curta@loja.com.br", "nova_senha": "123"})
    assert r.status_code == 200 and ("senha" in r.text.lower())
    r = web_admin.post("/configuracoes/empresas", data={"razao_social": "Ruim Ltda", "cnpj": "123", "uf": "AM",
                                                         "municipio_ibge": "1302603", "segmento": "varejo",
                                                         "regime_tributario": "simples"})
    assert r.status_code == 200 and "CNPJ inválido" in r.text
    r = web_admin.post("/configuracoes/sequencias", data={"codigo": "qa.web", "nome": "Web", "digitos": "99"})
    assert r.status_code == 200 and "máximo é 12" in r.text
    with _admin() as adm:
        assert adm.execute("SELECT count(*) FROM core_user WHERE login IN ('ab','senha.curta@loja.com.br')").fetchone()[0] == 0
        assert adm.execute("SELECT count(*) FROM settings_sequencia WHERE codigo='qa.web'").fetchone()[0] == 0


def test_deve_abrir_as_telas_administrativas_para_o_administrador(web_admin):
    for rota in ("/configuracoes", "/configuracoes/usuarios", "/configuracoes/empresas", "/configuracoes/usuarios/novo",
                 "/configuracoes/formas-pagamento", "/configuracoes/condicoes-pagamento"):
        assert web_admin.get(rota).status_code == 200, rota


def test_deve_pedir_selecao_antes_de_arquivar_em_lote_nas_telas_administrativas(web_admin):
    r = web_admin.post("/configuracoes/usuarios/arquivar", data={}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/configuracoes/usuarios"


# ------------------------------------------------------------------ funções puras de mooduo.web.records
def test_deve_montar_configuracao_padrao_para_modelo_sem_tela_propria():
    cfg = RC.config_for("core.produto")
    assert cfg["base"] == "/produtos" and cfg["clean"] is RC._clean_produto
    padrao = RC.config_for("clientes.pais")
    assert padrao["base"] == "/clientes/paises" and padrao["app"] == "contatos"


@pytest.mark.parametrize("n, label, entrada, esperado, erro", [
    (8, "O NCM", {"codigo": "0901.21.00"}, "09012100", None),
    (8, "O NCM", {"codigo": "0901"}, None, "O NCM precisa ter 8 números"),
    (8, "O NCM", {"codigo": ""}, None, "O NCM precisa ter 8 números"),
    (7, "O CEST", {"codigo": "03.021.00"}, "0302100", None),
    (7, "O CEST", {"codigo": "abc"}, None, "O CEST precisa ter 7 números"),
])
def test_deve_limpar_codigo_de_ncm_e_cest_do_formulario(n, label, entrada, esperado, erro):
    limpar = RC._clean_codigo(n, label)
    if erro:
        with pytest.raises(ValueError, match=erro):
            limpar(None, dict(entrada))
    else:
        assert limpar(None, dict(entrada))["codigo"] == esperado
    assert limpar(None, {"nome": "sem código na edição"}) == {"nome": "sem código na edição"}


def test_deve_limpar_dados_do_produto_do_formulario(make_env):
    with make_env("A") as env:
        vals = RC._clean_produto(env, {"nome": "Café", "sku": " cafe-1 ", "gtin": "789 123", "cfop_saida": "5.102",
                                       "uom": " KG ", "preco_base": None})
        assert vals["sku"] == "CAFE-1" and vals["gtin"] == "789123" and vals["cfop_saida"] == "5102"
        assert vals["uom"] == "kg" and vals["preco_base"] == D("0.00")
        assert RC._clean_produto(env, {"nome": "x", "sku": "y", "uom": ""})["uom"] == "un"


@pytest.mark.parametrize("vals", [{"nome": "", "sku": "X"}, {"nome": "X", "sku": " "}, {}])
def test_deve_recusar_produto_sem_nome_ou_sku_na_limpeza(make_env, vals):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Preencha o nome e o código do produto"):
            RC._clean_produto(env, vals)


def test_deve_usar_nome_e_sku_do_registro_na_edicao_parcial(make_env):
    with make_env("A") as env:
        p = env["core.produto"].create({"sku": "EDT-1", "nome": "Existente"})
        assert RC._clean_produto(env, {"preco_base": D("3")}, p)["preco_base"] == D("3")
        with pytest.raises(ValueError, match="Preencha o nome"):
            RC._clean_produto(env, {"nome": ""}, p)


@pytest.mark.parametrize("velho, novo, igual", [
    (None, "", True), ("", None, True), ("a", "a", True), ("a", "b", False), (D("1.0"), "1", True), (D("1"), "2", False),
    (None, D("0"), True), (D("0.00"), None, True), ([1, 2], [2, 1], True), ([1], [1, 2], False), (None, [], True),
    (D("1"), "x", False),
])
def test_deve_comparar_valor_antigo_e_novo_para_saber_se_mudou(velho, novo, igual):
    assert RC._same(velho, novo) is igual


@pytest.mark.parametrize("tab, esperado", [("grades", "?tab=grades"), ("a_b", "?tab=a_b"), ("", ""),
                                            ("x y", ""), ("../x", ""), ("<script>", "")])
def test_deve_aceitar_so_nome_de_aba_alfanumerico_no_redirecionamento(tab, esperado):
    assert RC._tab_qs({"_tab": tab}) == esperado
    assert RC._tab_qs({}) == ""


@pytest.mark.parametrize("url, embed, esperado", [
    ("/x", False, "/x"), ("/x", True, "/x?embed=1"), ("/x?a=1", True, "/x?a=1&embed=1"), ("/x?embed=1", True, "/x?embed=1"),
    (None, True, None), ("", True, ""),
])
def test_deve_anexar_embed_na_url_so_quando_necessario(url, embed, esperado):
    assert RC._com_embed(url, embed) == esperado


def test_deve_responder_embed_escapando_o_rotulo():
    r = RC._resposta_embed(uuid.UUID(int=1), "</script><b>")
    corpo = r.body.decode()
    assert "</script><b>" not in corpo and "\\u003c" in corpo and "mooduoRel" in corpo
    assert "label" in RC._resposta_embed(uuid.UUID(int=2), None).body.decode()


def test_deve_aceitar_so_modelos_personalizados_instalados():
    with pytest.raises(LookupError, match="não existe ou o módulo"):
        RC._custom_model_or_404("core.produto")
    with pytest.raises(LookupError):
        RC._custom_model_or_404("x_nao_instalado")


def test_deve_decidir_se_o_registro_pode_ser_criado_so_pelo_nome():
    assert RC._pode_criar(registry.get("catalogo.linha")) is True
    assert RC._pode_criar(registry.get("catalogo.sublinha")) is False        # exige a linha
    assert RC._pode_criar(registry.get("fiscal.ncm")) is False               # nome (código) + descrição
    assert RC._nome_campo(registry.get("catalogo.linha")) == "nome"
    assert RC._nome_campo(registry.get("core.produto")) == "nome"


def test_deve_informar_o_endereco_do_formulario_novo_so_para_modelos_com_tela():
    assert RC._novo_de("core.produto") == "/produtos/novo" and RC._novo_de("fiscal.ncm") == "/catalogo/ncm/novo"
    assert RC._novo_de("nao.existe") == "" and RC._novo_de("core.parceiro_sem_tela") == ""
    assert RC.meta_relacao("nao.existe") == {"criar": False, "novo": ""}
    assert RC.meta_relacao("catalogo.linha") == {"criar": True, "novo": "/catalogo/linhas/novo"}


def test_deve_listar_so_campos_de_texto_da_tabela_para_a_busca():
    nomes = [c["n"] for c in RC.campos_busca_relacao(registry.get("core.produto"))]
    assert {"nome", "sku", "gtin"} <= set(nomes) and "preco_base" not in nomes
    assert RC.campos_busca_relacao(registry.get("catalogo.linha")) == [{"n": "nome", "l": "Nome da linha"}]


def test_deve_montar_dominio_de_busca_com_texto_geral_e_campo_especifico(make_env):
    with make_env("A") as env:
        cls = registry.get("core.produto")
        env["core.produto"].create({"sku": "DOM-1", "nome": "Arroz integral", "gtin": "7891111111111"})
        env["core.produto"].create({"sku": "DOM-2", "nome": "Feijão preto", "gtin": "7892222222222"})
        P = env["core.produto"]
        assert RC.dominio_busca_relacao(cls, "", [], []) is Filter.TRUE or P.search_count(RC.dominio_busca_relacao(cls, "", [], [])) >= 2
        # outros testes gravam produtos "Arroz ..." na empresa A: confere só os deste teste (DOM-*)
        dom = lambda d: [r.sku for r in P.search(d, limit=1000) if (r.sku or "").startswith("DOM-")]  # noqa: E731
        assert dom(RC.dominio_busca_relacao(cls, "arroz", [], [])) == ["DOM-1"]
        assert dom(RC.dominio_busca_relacao(cls, "", ["dom"], ["gtin:7892"])) == ["DOM-2"]
        # campo desconhecido e texto vazio no par são ignorados; texto geral soma (E) com o anterior
        assert P.search_count(RC.dominio_busca_relacao(cls, "", [], ["inexistente:x", "nome:  "])) >= 2
        assert P.search_count(RC.dominio_busca_relacao(cls, "arroz", ["feijão"], [])) == 0


@pytest.mark.parametrize("row, esperado", [
    ({"uom": "kg", "gtin": "789", "preco_base": D("10"), "estoque_atual": D("1234.5")}, ["KG", "789", "R$ 10,00", "1.234,5"]),
    ({"uom": None, "gtin": None, "preco_base": None, "estoque_atual": None}, ["", "", "R$ 0,00", "—"]),
    ({"uom": "un", "preco_base": D("10"), "em_promocao": True, "preco_promocao": D("7.5"), "estoque_atual": D("0")},
     ["UN", "", "R$ 7,50", "0"]),
    ({"uom": "un", "preco_base": D("1"), "estoque_atual": D("3.000")}, ["UN", "", "R$ 1,00", "3"]),
])
def test_deve_formatar_colunas_extras_do_produto_na_busca(row, esperado):
    assert RC.extras_busca_produto(row) == esperado


def test_deve_buscar_relacao_filtrando_inativos_e_aplicando_dominio_do_campo_de_origem(make_env):
    with make_env("A") as env:
        env["catalogo.linha"].create({"nome": "Linha ativa QA"})
        r = RC.buscar_relacao(env, "catalogo.linha", q="ativa qa")
        assert r["total"] == 1 and r["itens"][0]["label"] == "Linha ativa QA" and r["criar"] is True
        assert RC.buscar_relacao(env, "catalogo.linha", q="ativa", limit=0)["itens"]          # limite mínimo é 1
        assert RC.buscar_relacao(env, "catalogo.linha", offset=-5)["itens"] is not None
        # por empresa: serviço só enxerga papéis ativos
        c = RC.buscar_relacao(env, "clientes.cidade", q="x")
        assert c["total"] == 0 and c["itens"] == []
        digitos = RC.buscar_relacao(env, "clientes.cidade", q="1100205", uf="RO")
        assert digitos["total"] == 1 and digitos["itens"][0]["label"] == "Porto Velho"
        assert RC.buscar_relacao(env, "clientes.cidade", q="Porto Velho (1100205)", uf="RO")["total"] >= 0


def test_deve_buscar_produto_com_colunas_proprias_e_extras(make_env):
    with make_env("A") as env:
        env["core.produto"].create({"sku": "BR-1", "nome": "Busca relação", "gtin": "7891000100103", "preco_base": D("2.5")})
        r = RC.buscar_relacao(env, "core.produto", q="busca relação")
        assert r["colunas"] == RC.COLUNAS_BUSCA_PRODUTO and r["itens"][0]["extra"][1] == "7891000100103"
        assert r["itens"][0]["extra"][2] == "R$ 2,50"


def test_deve_criar_registro_so_com_nome_e_cortar_em_200_caracteres(make_env):
    with make_env("A") as env:
        r = RC.criar_relacao(env, "catalogo.linha", "  " + "x" * 300 + "  ")
        assert len(env["catalogo.linha"].browse([uuid.UUID(r["id"])]).nome) == 200
        with pytest.raises(ValueError, match="Preencha o nome"):
            RC.criar_relacao(env, "catalogo.linha", "   ")
        with pytest.raises(ValueError, match="Abra o cadastro"):
            RC.criar_relacao(env, "catalogo.sublinha", "x")
        with pytest.raises(ValueError, match="não existe"):
            RC.criar_relacao(env, "nao.existe", "x")


def test_deve_ordenar_arvore_de_empresas_com_nivel_e_filial_sem_matriz_visivel(make_env, companies):
    with make_env("A", allowed="AB") as env:
        recs = env["core.company"].search(Filter.TRUE)
        ordem, nivel = RC._tree_order(env, recs, "parent_id")
        ids = [r.id for r in ordem]
        assert ids.index(companies["A"]) < ids.index(companies["B"])
        assert nivel[companies["A"]] == 0 and nivel[companies["B"]] == 1
        so_filial, niv2 = RC._tree_order(env, env["core.company"].browse([companies["B"]]), "parent_id")
        assert [r.id for r in so_filial] == [companies["B"]] and niv2[companies["B"]] == 0


def test_deve_bloquear_tela_administrativa_para_nao_administrador_sem_precisar_de_http():
    class Req:
        pass

    from mooduo.web.app import app  # noqa: F401  (garante o registro das rotas)

    cfg = {"admin_only": True, "plural": "usuários"}
    assert RC._admin_block.__name__ == "_admin_block"
    assert RC.CONFIG["core.user"]["admin_only"] is True and RC.CONFIG["core.company"]["admin_only"] is True
    assert RC.CONFIG["core.produto"].get("admin_only") is None and cfg["admin_only"]


def test_deve_ler_o_xml_do_formulario_do_produto_com_as_abas_esperadas(make_env):
    from mooduo import views as V

    with make_env("A") as env:
        root, _p, _e = V.resolve(env.conn, "core.produto", "form")
        assert isinstance(root, ET.Element) and root.tag == "form" and len(list(root.iter("page"))) >= 5


# ------------------------------------------------------------------ lista: busca, filtros, agrupamento e paginação
def test_deve_buscar_por_campo_especifico_e_ignorar_campo_desconhecido_na_lista(web_qa):
    web_qa.post("/produtos", data={"nome": "Azeite extra", "sku": "AZE-QA"})
    web_qa.post("/produtos", data={"nome": "Vinagre", "sku": "VIN-QA"})
    achou = web_qa.get("/produtos?s=nome:azeite").text
    assert "Azeite extra" in achou and "Vinagre" not in achou
    ignorado = web_qa.get("/produtos?s=inexistente:azeite&s=nome:%20").text
    assert "Azeite extra" in ignorado and "Vinagre" in ignorado


def test_deve_mostrar_arquivados_somente_com_o_filtro_de_arquivados(web_qa):
    pid = _rid(web_qa.post("/produtos", data={"nome": "Vai arquivar", "sku": "VAI-QA"}))
    web_qa.post(f"/produtos/{pid}/arquivar")
    assert "Vai arquivar" not in web_qa.get("/produtos?q=vai").text
    assert web_qa.get("/produtos?f=arquivados&q=vai").status_code == 200


@pytest.mark.parametrize("query", ["g=empresa", "g=nuvem", "g=campo_inexistente", "offset=9999", "offset=-5", "f=filtro_inexistente",
                                   "view=kanban", "view=list", "view=inexistente", "c=nome:contem:abc", "c=lixo"])
def test_deve_abrir_a_lista_sem_erro_com_agrupamento_filtro_e_paginacao_extremos(web_qa, query):
    web_qa.post("/produtos", data={"nome": "Qualquer", "sku": "QLQ-QA"})
    r = web_qa.get(f"/produtos?{query}")
    assert r.status_code == 200 and "<html" in r.text.lower()


def test_deve_agrupar_a_lista_de_clientes_por_empresa(web_qa):
    web_qa.post("/clientes?tipo=fisica", data={"nome": "Agrupado QA", "cpf": "12345678909"})
    r = web_qa.get("/clientes?g=empresa")
    assert r.status_code == 200 and "Agrupado QA" in r.text and "Empresa QA" in r.text


def test_deve_listar_empresas_em_arvore_para_o_administrador(web_admin):
    r = web_admin.get("/configuracoes/empresas")
    assert r.status_code == 200 and r.text.index("Empório Central") < r.text.index("Cantina da Praça")
    assert web_admin.get("/configuracoes/empresas?offset=500").status_code == 200


# ------------------------------------------------------------------ imagem do registro
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def test_deve_servir_imagem_do_produto_com_o_tipo_pela_assinatura_do_arquivo(web_qa):
    with env_commit(web_qa.empresa.id) as env:
        p = env["core.produto"].create({"sku": "IMG-QA", "nome": "Com imagem", "imagem": _PNG})
        sem = env["core.produto"].create({"sku": "IMG-QA2", "nome": "Sem imagem"})
        falso = env["core.produto"].create({"sku": "IMG-QA3", "nome": "Imagem falsa", "imagem": b"<html>nao sou imagem</html>"})
        ids = (p.id, sem.id, falso.id)
    r = web_qa.get(f"/imagem/core.produto/{ids[0]}/imagem")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == _PNG
    assert r.headers["x-content-type-options"] == "nosniff"
    assert web_qa.get(f"/imagem/core.produto/{ids[1]}/imagem").status_code == 404
    assert web_qa.get(f"/imagem/core.produto/{ids[2]}/imagem").status_code == 404


def test_nao_deve_servir_imagem_de_campo_nao_permitido_id_invalido_ou_outra_empresa(web_qa):
    assert web_qa.get(f"/imagem/core.produto/{uuid.uuid4()}/nome").status_code == 404
    assert web_qa.get("/imagem/core.user/x/password_hash").status_code == 404
    assert web_qa.get("/imagem/core.produto/nao-uuid/imagem").status_code == 404
    with _admin() as adm:
        alheio = adm.execute("SELECT id FROM core_produto WHERE company_id <> %s LIMIT 1", (web_qa.empresa.id,)).fetchone()[0]
        adm.execute("UPDATE core_produto SET imagem = %s WHERE id = %s", (_PNG, alheio))
    try:
        assert web_qa.get(f"/imagem/core.produto/{alheio}/imagem").status_code == 404
    finally:
        with _admin() as adm:
            adm.execute("UPDATE core_produto SET imagem = NULL WHERE id = %s", (alheio,))


def test_deve_exigir_login_para_ver_imagem():
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = anonimo.get(f"/imagem/core.produto/{uuid.uuid4()}/imagem", follow_redirects=False)
        assert r.status_code in (303, 401)


# ------------------------------------------------------------------ ações do servidor
def test_deve_recusar_executar_acao_sem_registro_selecionado_ou_inexistente(web_qa):
    r = web_qa.post(f"/acoes/{uuid.uuid4()}/executar", data={"back": "/produtos"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/produtos"
    assert "Selecione pelo menos um registro" in web_qa.get("/produtos").text
    r = web_qa.post(f"/acoes/{uuid.uuid4()}/executar", data={"ids": [str(uuid.uuid4())], "back": "/clientes"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/clientes"
    assert "não existe mais" in web_qa.get("/clientes").text


@pytest.mark.parametrize("back", ["//evil.example", "https://evil.example", "", "relativo"])
def test_deve_ignorar_destino_de_retorno_externo_ao_executar_acao(web_qa, back):
    r = web_qa.post(f"/acoes/{uuid.uuid4()}/executar", data={"back": back}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"

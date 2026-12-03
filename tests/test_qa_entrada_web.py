"""QA — telas e rotas HTTP da entrada de NF-e (mooduo/web/entrada_web.py).

Usam uma empresa isolada com dados confirmados (tests/qa_helpers.py): lista, iniciar, nota, opções, confirmar,
estornar, fatura adiada, itens, conferência e consultas. Cada rota é exercitada no caminho feliz e no erro
esperado (mensagem de toast + redirecionamento). Casos em docs/qa/entrada.md.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_dfe import servico as S
from mooduo.addons.mooduo_entrada.models import ESTADOS_NOTA
from mooduo.addons.mooduo_dfe.sefaz import resposta
from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)
from tests.test_dfe import res_nfe
from tests.test_qa_entrada_financeiro import DUP2, ITENS_1000, nfe

CHAVE_W = "35260912345678000195550010000077771000012345"
ROTULO = dict(ESTADOS_NOTA)                      # rótulos de situação da nota na tela


def _doc(cid, xml=None, nsu="000000000000101", schema="procNFe_v4.00.xsd"):
    xml = xml if xml is not None else nfe(ITENS_1000, DUP2, chave=CHAVE_W, vnf="1000.00")
    with env_commit(cid) as env:
        S.gravar_documento(env, "nfe", resposta.Documento(nsu, schema, xml.encode() if isinstance(xml, str) else xml))
        # a mesma chave não grava duas vezes (o documento repetido é ignorado): devolve o que já existe
        row = (env.conn.execute("SELECT id FROM dfe_documento WHERE nsu = %s", (nsu,)).fetchone()
               or env.conn.execute("SELECT id FROM dfe_documento ORDER BY nsu LIMIT 1").fetchone())
        return row[0]


def _iniciar(web, doc_id):
    r = web.post("/entrada/iniciar", data={"documento_id": str(doc_id)}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


def _nota_aberta(web, **kw):
    """Documento + entrada iniciada pelo HTTP. Devolve (url da nota, id da nota)."""
    url = _iniciar(web, _doc(web.empresa.id, **kw))
    return url, uuid.UUID(url.rsplit("/", 1)[1])


def _toast(resp) -> str:
    m = re.search(r'class="toast-text">(.*?)</span>', resp.text, re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def _post(web, url, data=None):
    """POST que segue o redirecionamento e devolve a página com o toast da resposta."""
    return web.post(url, data=data or {}, follow_redirects=True)


def _estado(cid, nid) -> str:
    with env_commit(cid) as env:
        return env["entrada.nota"].browse([nid]).estado


def _cadastrar_e_confirmar(web, url):
    _post(web, f"{url}/produtos/cadastrar-todos")
    return _post(web, f"{url}/confirmar")


# ------------------------------------------------------------------ acesso
@pytest.mark.parametrize("metodo,rota", [
    ("get", "/entrada"), ("get", "/entrada/conferencias/lista"), ("get", "/entrada/parcelas/lista"),
    ("get", f"/entrada/{uuid.uuid4()}"), ("post", "/entrada/iniciar"), ("post", f"/entrada/{uuid.uuid4()}/confirmar"),
    ("post", f"/entrada/{uuid.uuid4()}/estornar"), ("post", f"/entrada/{uuid.uuid4()}/opcoes"),
    ("post", f"/entrada/{uuid.uuid4()}/fatura"), ("get", f"/entrada/{uuid.uuid4()}/item/1"),
])
def test_deve_exigir_login_nas_rotas_da_entrada(metodo, rota):
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = getattr(anonimo, metodo)(rota, follow_redirects=False)
        assert r.status_code == 303 and "/login" in r.headers["location"]


# ------------------------------------------------------------------ lista e consultas
def test_deve_abrir_lista_vazia_com_atalho_para_notas_recebidas(web_qa):
    r = web_qa.get("/entrada")
    assert r.status_code == 200 and "Nenhuma entrada ainda" in r.text and "/dfe?aba=nfe" in r.text


def test_deve_listar_filtrar_agrupar_e_buscar_entradas(web_qa):
    _nota_aberta(web_qa)
    r = web_qa.get("/entrada")
    corpo = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))
    for esperado in ("FORNECEDOR LTDA", "777", ROTULO["rascunho"], "1.000,00"):
        assert esperado in corpo, (esperado, corpo[-600:])
    assert "FORNECEDOR" in web_qa.get("/entrada?q=fornecedor").text
    assert "Nenhum registro encontrado" in web_qa.get("/entrada?q=nao-existe-xyz").text   # busca sem resultado
    # filtros por situação, agrupamentos e período
    assert "FORNECEDOR LTDA" in web_qa.get("/entrada?f=est_rascunho").text
    assert "FORNECEDOR LTDA" not in web_qa.get("/entrada?f=est_confirmada").text
    for g, rotulo in (("fornecedor", "FORNECEDOR LTDA"), ("estado", ROTULO["rascunho"]), ("mes", "09/2026")):
        agrupada = web_qa.get(f"/entrada?g={g}")
        assert agrupada.status_code == 200 and rotulo in agrupada.text and CHAVE_W in agrupada.text, g
    assert "FORNECEDOR LTDA" in web_qa.get("/entrada?desde=2026-09-01&ate=2026-09-30").text
    assert "FORNECEDOR LTDA" not in web_qa.get("/entrada?desde=2026-10-01").text
    assert "FORNECEDOR LTDA" not in web_qa.get("/entrada?ate=2026-08-31").text


def test_deve_abrir_consultas_de_conferencia_e_contas_a_pagar_vazias_e_com_dados(web_qa):
    assert web_qa.get("/entrada/conferencias/lista").status_code == 200
    assert "Nenhuma parcela ainda" in web_qa.get("/entrada/parcelas/lista").text
    url, nid = _nota_aberta(web_qa)
    _cadastrar_e_confirmar(web_qa, url)
    parcelas = web_qa.get("/entrada/parcelas/lista").text
    assert "R$ 500,00" in parcelas and "Aberta" in parcelas and CHAVE_W in parcelas and "FORNECEDOR LTDA" in parcelas
    assert "FORNECEDOR LTDA" in web_qa.get("/entrada/parcelas/lista?q=fornecedor").text
    assert "Aberta" in web_qa.get("/entrada/parcelas/lista?f=s_aberta").text
    assert CHAVE_W not in web_qa.get("/entrada/parcelas/lista?f=s_paga").text
    assert web_qa.get("/entrada/parcelas/lista?g=situacao").status_code == 200
    conf = web_qa.get("/entrada/conferencias/lista").text
    assert "FORNECEDOR LTDA" in conf and CHAVE_W in conf
    assert web_qa.get("/entrada/conferencias/lista?f=est_aberta").status_code == 200
    assert CHAVE_W not in web_qa.get("/entrada/conferencias/lista?f=est_cancelada").text


# ------------------------------------------------------------------ iniciar
def test_deve_voltar_para_notas_recebidas_com_erro_quando_documento_e_invalido(web_qa):
    r = web_qa.post("/entrada/iniciar", data={}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/dfe?aba=nfe"
    r = web_qa.post("/entrada/iniciar", data={"documento_id": "nao-e-uuid"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/dfe?aba=nfe"
    r = web_qa.post("/entrada/iniciar", data={"documento_id": str(uuid.uuid4())}, follow_redirects=True)
    assert "Documento não encontrado" in _toast(r)


def test_deve_recusar_entrada_de_resumo_pois_nao_tem_itens(web_qa):
    did = _doc(web_qa.empresa.id, res_nfe(5), nsu="000000000000102", schema="resNFe_v1.01.xsd")
    r = web_qa.post("/entrada/iniciar", data={"documento_id": str(did)}, follow_redirects=True)
    assert "Só a NF-e completa" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        assert env["entrada.nota"].search_count(Filter.TRUE) == 0


def test_deve_reabrir_o_rascunho_e_avisar_quando_a_chave_ja_foi_lancada(web_qa):
    url, nid = _nota_aberta(web_qa)
    assert _iniciar(web_qa, _doc(web_qa.empresa.id)) == url                       # rascunho: mesma nota
    _cadastrar_e_confirmar(web_qa, url)
    r = web_qa.post("/entrada/iniciar", data={"documento_id": str(_doc(web_qa.empresa.id))}, follow_redirects=True)
    assert "já foi lançada" in _toast(r) and r.url.path == url


def test_deve_recusar_xml_de_nfe_invalido_no_documento_baixado(web_qa):
    did = _doc(web_qa.empresa.id, "<nfeProc><lixo/></nfeProc>", nsu="000000000000103")
    r = web_qa.post("/entrada/iniciar", data={"documento_id": str(did)}, follow_redirects=True)
    assert _toast(r)                                                              # mensagem amigável, sem 500
    assert r.status_code == 200


# ------------------------------------------------------------------ a nota
def test_deve_mostrar_a_nota_com_itens_pendencias_e_totais(web_qa):
    url, nid = _nota_aberta(web_qa)
    r = web_qa.get(url)
    assert r.status_code == 200
    for esperado in ("NF-e 777", "FORNECEDOR LTDA", CHAVE_W, "Item A", "Item B", "Sem produto", "Falta resolver para confirmar"):
        assert esperado in r.text, esperado


def test_deve_redirecionar_para_a_lista_quando_a_nota_nao_existe(web_qa):
    r = web_qa.get(f"/entrada/{uuid.uuid4()}", follow_redirects=True)
    assert r.url.path == "/entrada" and "Entrada não encontrada" in _toast(r)


def test_deve_devolver_422_quando_id_da_nota_nao_e_uuid(web_qa):
    assert web_qa.get("/entrada/abc").status_code == 422


def test_deve_salvar_opcoes_da_entrada_e_recalcular(web_qa):
    url, nid = _nota_aberta(web_qa)
    r = _post(web_qa, f"{url}/opcoes", {"_completo": "1", "rateio_frete": "20,50", "rateio_frete_modo": "valor",
                                       "rateio_outras": "5", "atualizar_precos": "on", "cfop_entrada": "1102",
                                       "natureza_entrada": "Compra para revenda", "tipo_nota": "Uso e Consumo",
                                       "grupo_despesa": "Mercadorias"})
    assert "Opções salvas" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        n = env["entrada.nota"].browse([nid])
        assert (n.rateio_frete, n.rateio_outras, n.atualizar_precos, n.tipo_nota) == (D("20.50"), D("5"), True, "uso_consumo")
        assert n.natureza_entrada == "Compra para revenda" and n.grupo_despesa == "Mercadorias"
        assert n.atualizar_ncm is False and n.fatura_adiada is False


def test_deve_tratar_numero_invalido_nas_opcoes_como_zero(web_qa):
    url, nid = _nota_aberta(web_qa)
    _post(web_qa, f"{url}/opcoes", {"_completo": "1", "rateio_frete": "abc", "rateio_outras": ""})
    with env_commit(web_qa.empresa.id) as env:
        n = env["entrada.nota"].browse([nid])
        assert n.rateio_frete == D("0") and n.rateio_outras == D("0")


def test_deve_manter_campos_ausentes_ao_salvar_so_o_responsavel(web_qa):
    url, nid = _nota_aberta(web_qa)
    _post(web_qa, f"{url}/opcoes", {"cfop_entrada": "1102", "grupo_despesa": "Mercadorias"})
    _post(web_qa, f"{url}/opcoes", {"responsavel": "Ana"})
    with env_commit(web_qa.empresa.id) as env:
        n = env["entrada.nota"].browse([nid])
        assert n.responsavel == "Ana" and n.cfop_entrada == "1102" and n.grupo_despesa == "Mercadorias"


@pytest.mark.parametrize("dados,msg", [
    ({"tipo_nota": "Qualquer coisa"}, "Tipo da NF-e"),
    ({"responsavel_id": str(uuid.uuid4())}, "Comprador não encontrado"),
    ({"ponto_id": "nao-uuid"}, "Escolha o ponto de estoque"),
    ({"responsavel_id": "nao-uuid"}, "Escolha o ponto de estoque"),
])
def test_deve_mostrar_erro_ao_salvar_opcoes_invalidas(web_qa, dados, msg):
    url, nid = _nota_aberta(web_qa)
    r = _post(web_qa, f"{url}/opcoes", dados)
    assert r.status_code == 200 and "Opções salvas" not in _toast(r) and msg in _toast(r)


def test_deve_mostrar_erro_ao_salvar_opcoes_de_nota_inexistente(web_qa):
    r = _post(web_qa, f"/entrada/{uuid.uuid4()}/opcoes", {"cfop_entrada": "1102"})
    assert r.status_code == 200 and _toast(r)


# ------------------------------------------------------------------ confirmar
def test_deve_bloquear_confirmacao_com_pendencias_e_nao_gravar_nada(web_qa):
    url, nid = _nota_aberta(web_qa)
    r = _post(web_qa, f"{url}/confirmar")
    assert "Falta resolver antes de confirmar" in _toast(r)
    assert _estado(web_qa.empresa.id, nid) == "rascunho"
    with env_commit(web_qa.empresa.id) as env:
        assert env["estoque.movimento"].search_count(Filter.TRUE) == 0 and env["fin.movimento"].search_count(Filter.TRUE) == 0


def test_deve_cadastrar_produtos_confirmar_e_gerar_fatura_pelo_http(web_qa):
    url, nid = _nota_aberta(web_qa)
    r = _post(web_qa, f"{url}/produtos/cadastrar-todos")
    assert "2 produtos cadastrados" in _toast(r)
    r = _post(web_qa, f"{url}/produtos/cadastrar-todos")                              # repetir não duplica
    assert "Nenhum item sem produto" in _toast(r)
    r = _post(web_qa, f"{url}/confirmar")
    assert "fatura do fornecedor foi lançada" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        n = env["entrada.nota"].browse([nid])
        fat = env["fin.movimento"].browse([n.movimento_id])
        assert n.estado == "confirmada" and fat.estado == "lancado" and fat.valor_total == D("1000.00")
        assert env["entrada.parcela"].search_count(Filter.eq("nota_id", nid)) == 2
        assert env["core.produto"].search_count(Filter.eq("company_id", web_qa.empresa.id)) == 2
    assert ROTULO["confirmada"] in web_qa.get(url).text


def test_deve_recusar_confirmar_duas_vezes_pelo_http(web_qa):
    url, nid = _nota_aberta(web_qa)
    _cadastrar_e_confirmar(web_qa, url)
    r = _post(web_qa, f"{url}/confirmar")
    assert "já foi confirmada" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        assert env["fin.movimento"].search_count(Filter.eq("tipo", "compra")) == 1
        assert env["estoque.movimento"].search_count(Filter.eq("origem_id", nid)) == 2


def test_deve_mostrar_erro_ao_confirmar_nota_inexistente(web_qa):
    r = _post(web_qa, f"/entrada/{uuid.uuid4()}/confirmar")
    assert r.status_code == 200 and _toast(r)


def test_deve_voltar_com_erro_quando_duplicatas_nao_fecham_com_os_itens(web_qa):
    xml = nfe(ITENS_1000, (("001", "2026-10-14", "1.00"),), chave=CHAVE_W, vnf="1.00")
    url, nid = _nota_aberta(web_qa, xml=xml)
    r = _cadastrar_e_confirmar(web_qa, url)
    assert "não fecha com as duplicatas" in _toast(r)
    # a transação é desfeita por inteiro: nem estoque, nem fatura, e a nota segue em rascunho
    assert _estado(web_qa.empresa.id, nid) == "rascunho"
    with env_commit(web_qa.empresa.id) as env:
        assert env["estoque.movimento"].search_count(Filter.TRUE) == 0 and env["fin.movimento"].search_count(Filter.TRUE) == 0
        assert env["compra.pedido"].search_count(Filter.TRUE) == 0 and env["entrada.parcela"].search_count(Filter.TRUE) == 0


# ------------------------------------------------------------------ fatura adiada e estorno
def test_deve_gerar_fatura_adiada_pelo_http_uma_unica_vez(web_qa):
    url, nid = _nota_aberta(web_qa)
    _post(web_qa, f"{url}/produtos/cadastrar-todos")
    _post(web_qa, f"{url}/opcoes", {"_completo": "1", "fatura_adiada": "on", "cfop_entrada": "1102"})
    r = _post(web_qa, f"{url}/confirmar")
    assert "ficou para depois" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        assert env["fin.movimento"].search_count(Filter.eq("tipo", "compra")) == 0
    r = _post(web_qa, f"{url}/fatura")
    assert "Fatura gerada: 2 parcelas" in _toast(r)
    _post(web_qa, f"{url}/fatura")                                                   # repetição: sem fatura duplicada
    with env_commit(web_qa.empresa.id) as env:
        assert env["fin.movimento"].search_count(Filter.eq("tipo", "compra")) == 1


def test_deve_recusar_gerar_fatura_de_nota_em_rascunho_pelo_http(web_qa):
    url, nid = _nota_aberta(web_qa)
    assert "Só uma nota confirmada gera a fatura" in _toast(_post(web_qa, f"{url}/fatura"))


def test_deve_estornar_pelo_http_cancelar_parcelas_e_liberar_a_chave(web_qa):
    url, nid = _nota_aberta(web_qa)
    _cadastrar_e_confirmar(web_qa, url)
    r = _post(web_qa, f"{url}/estornar")
    assert "Entrada estornada" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        assert env["entrada.nota"].browse([nid]).estado == "estornada"
        assert {p.situacao for p in env["entrada.parcela"].search(Filter.eq("nota_id", nid))} == {"cancelada"}
        fat = env["fin.movimento"].search(Filter.and_(Filter.eq("tipo", "compra"), Filter.is_null("estorno_de")), limit=1)
        assert fat.estornado is True
        assert {p.situacao for p in env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))} == {"cancelada"}
    assert ROTULO["estornada"] in web_qa.get(url).text and "Cancelada" in web_qa.get("/entrada/parcelas/lista").text
    r = _post(web_qa, f"{url}/estornar")
    assert "Só uma nota confirmada" in _toast(r)
    # a chave volta a poder entrar: uma nova entrada nasce em rascunho
    novo = _iniciar(web_qa, _doc(web_qa.empresa.id, nsu="000000000000104"))
    assert novo != url


def test_deve_recusar_estornar_rascunho_pelo_http(web_qa):
    url, nid = _nota_aberta(web_qa)
    assert "Só uma nota confirmada" in _toast(_post(web_qa, f"{url}/estornar"))
    assert _estado(web_qa.empresa.id, nid) == "rascunho"


# ------------------------------------------------------------------ fornecedor
def test_deve_cadastrar_e_vincular_fornecedor_pelo_http(web_qa):
    url, nid = _nota_aberta(web_qa)
    with env_commit(web_qa.empresa.id) as env:
        forn = env["entrada.nota"].browse([nid]).fornecedor_id
        assert forn                                                                  # abrir a nota já cadastra o emitente
    assert "Fornecedor cadastrado e vinculado" in _toast(_post(web_qa, f"{url}/fornecedor/cadastrar"))
    with env_commit(web_qa.empresa.id) as env:
        outro = env["core.parceiro"].create({"nome": "Outro fornecedor", "tipo_pessoa": "juridica", "eh_fornecedor": True})
    r = _post(web_qa, f"{url}/fornecedor/vincular", {"parceiro_id": str(outro.id)})
    assert "Fornecedor vinculado" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        assert env["entrada.nota"].browse([nid]).fornecedor_id == outro.id
    assert "Fornecedor não encontrado" in _toast(_post(web_qa, f"{url}/fornecedor/vincular", {"parceiro_id": str(uuid.uuid4())}))
    assert _toast(_post(web_qa, f"{url}/fornecedor/vincular", {"parceiro_id": ""}))   # sem escolha: erro, não 500


# ------------------------------------------------------------------ itens
def test_deve_abrir_telas_do_item_e_voltar_com_erro_quando_nao_existe(web_qa):
    url, nid = _nota_aberta(web_qa)
    assert web_qa.get(f"{url}/item/1").status_code == 200
    assert web_qa.get(f"{url}/item/1?q=zzz").status_code == 200
    r = web_qa.get(f"{url}/item/99", follow_redirects=True)
    assert r.url.path == url and "Item não encontrado" in _toast(r)
    for sub in ("converter", "preco"):
        assert web_qa.get(f"{url}/item/1/{sub}?modal=1").status_code == 200
        assert web_qa.get(f"{url}/item/99/{sub}").status_code == 404


def test_deve_vincular_desvincular_e_cadastrar_produto_do_item(web_qa):
    url, nid = _nota_aberta(web_qa)
    with env_commit(web_qa.empresa.id) as env:
        prod = env["core.produto"].create({"sku": "QW-1", "nome": "Produto da nota", "preco_base": D("5")})
    assert "Produto vinculado" in _toast(_post(web_qa, f"{url}/item/1/vincular", {"produto_id": str(prod.id)}))
    with env_commit(web_qa.empresa.id) as env:
        it = env["entrada.item"].search(Filter.and_(Filter.eq("nota_id", nid), Filter.eq("n", 1)), limit=1)
        assert it.produto_id == prod.id
    assert "Produto da nota" in web_qa.get(f"{url}/item/1").text
    assert "Vínculo desfeito" in _toast(_post(web_qa, f"{url}/item/1/desvincular"))
    assert "Produto cadastrado a partir do item" in _toast(_post(web_qa, f"{url}/item/1/cadastrar", {"sku": "QW-NOVO"}))
    with env_commit(web_qa.empresa.id) as env:
        assert env["core.produto"].search_count(Filter.eq("sku", "QW-NOVO")) == 1


def test_deve_recusar_vinculo_com_produto_inexistente_ou_id_invalido(web_qa):
    url, nid = _nota_aberta(web_qa)
    assert _toast(_post(web_qa, f"{url}/item/1/vincular", {"produto_id": str(uuid.uuid4())}))
    assert _toast(_post(web_qa, f"{url}/item/1/vincular", {"produto_id": "xyz"}))
    assert _toast(_post(web_qa, f"{url}/item/1/vincular", {}))
    with env_commit(web_qa.empresa.id) as env:
        assert not env["entrada.item"].search(Filter.and_(Filter.eq("nota_id", nid), Filter.eq("n", 1)), limit=1).produto_id


def test_deve_converter_unidade_e_formar_preco_pelo_http(web_qa):
    url, nid = _nota_aberta(web_qa)
    _post(web_qa, f"{url}/produtos/cadastrar-todos")
    assert "Conversão aplicada" in _toast(_post(web_qa, f"{url}/item/1/converter", {"qtd_embalagem": "12"}))
    with env_commit(web_qa.empresa.id) as env:
        it = env["entrada.item"].search(Filter.and_(Filter.eq("nota_id", nid), Filter.eq("n", 1)), limit=1)
        assert it.conversao == "multiplicar" and it.qtd_estoque == it.qtd_comprada * 12
    # embalagem inválida (negativa/vazia/texto) volta a "sem conversão"
    for ruim in ("-3", "", "abc", "0"):
        _post(web_qa, f"{url}/item/1/converter", {"qtd_embalagem": ruim})
        with env_commit(web_qa.empresa.id) as env:
            it = env["entrada.item"].search(Filter.and_(Filter.eq("nota_id", nid), Filter.eq("n", 1)), limit=1)
            assert it.conversao == "nenhuma" and it.qtd_estoque == it.qtd_comprada
    assert "Preço formado" in _toast(_post(web_qa, f"{url}/item/1/preco", {"margem_varejo": "30"}))


def test_deve_salvar_dados_e_adicionais_do_item(web_qa):
    url, nid = _nota_aberta(web_qa)
    r = _post(web_qa, f"{url}/item/1/dados", {"cfop_entrada": "1102", "gtin": "7891000100103", "ncm": "23091000", "cest": ""})
    assert "Dados do item salvos" in _toast(r)
    r = _post(web_qa, f"{url}/item/1/adicionais", {"lote": "L9", "fabricacao": "2026-01-01", "validade": "2027-01-01"})
    assert "Dados adicionais salvos" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        it = env["entrada.item"].search(Filter.and_(Filter.eq("nota_id", nid), Filter.eq("n", 1)), limit=1)
        assert it.gtin == "7891000100103" and it.ncm == "23091000" and it.adicionais["lote"] == "L9"


def test_deve_recusar_edicao_de_item_depois_de_confirmar(web_qa):
    url, nid = _nota_aberta(web_qa)
    _cadastrar_e_confirmar(web_qa, url)
    for acao, dados in (("dados", {"ncm": "11111111"}), ("converter", {"qtd_embalagem": "2"}), ("desvincular", {}),
                        ("cadastrar", {}), ("preco", {"margem_varejo": "10"}), ("adicionais", {"lote": "X"})):
        assert "já foi confirmada" in _toast(_post(web_qa, f"{url}/item/1/{acao}", dados)), acao
    r = web_qa.get(f"{url}/item/1?modal=1")
    assert r.status_code == 200 and "<html" not in r.text


def test_deve_voltar_com_erro_ao_editar_item_inexistente(web_qa):
    url, nid = _nota_aberta(web_qa)
    for acao in ("vincular", "desvincular", "cadastrar", "converter", "preco", "dados", "adicionais"):
        r = _post(web_qa, f"{url}/item/99/{acao}", {"produto_id": str(uuid.uuid4())})
        assert r.status_code == 200 and _toast(r) and "Dados do item salvos" not in _toast(r), acao


def test_deve_voltar_para_a_nota_quando_a_edicao_veio_da_tela_da_nota(web_qa):
    url, nid = _nota_aberta(web_qa)
    r = web_qa.post(f"{url}/item/1/dados", data={"cfop_entrada": "1102", "_volta": "nota"}, follow_redirects=False)
    assert r.headers["location"] == url
    r = web_qa.post(f"{url}/item/1/dados", data={"cfop_entrada": "1102"}, follow_redirects=False)
    assert r.headers["location"] == f"{url}?item=1"


# ------------------------------------------------------------------ conferência
def _conferencia_itens(cid, nid):
    with env_commit(cid) as env:
        conf = env["entrada.conferencia"].search(Filter.eq("nota_id", nid), limit=1)
        itens = list(env["entrada.conferencia_item"].search(Filter.eq("conferencia_id", conf.id), order="codigo"))
        return conf.id, [(i.id, i.qtd_nota) for i in itens]


def test_deve_contar_devolver_e_cancelar_conferencia_pelo_http(web_qa):
    url, nid = _nota_aberta(web_qa)
    _cadastrar_e_confirmar(web_qa, url)
    cid, itens = _conferencia_itens(web_qa.empresa.id, nid)
    assert len(itens) == 2
    # contagem parcial: continua aberta
    r = _post(web_qa, f"{url}/conferencia/contar", {f"c_{itens[0][0]}": "10", "responsavel": "Ana"})
    assert "Contagem salva" in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        c = env["entrada.conferencia"].browse([cid])
        assert c.estado == "aberta" and c.responsavel == "Ana"
    # contagem completa com vírgula decimal: conferida
    dados = {f"c_{itens[0][0]}": "10", f"c_{itens[1][0]}": "4,5"}
    _post(web_qa, f"{url}/conferencia/contar", dados)
    with env_commit(web_qa.empresa.id) as env:
        assert env["entrada.conferencia"].browse([cid]).estado == "conferida"
    assert "Conferência devolvida" in _toast(_post(web_qa, f"{url}/conferencia/devolver"))
    with env_commit(web_qa.empresa.id) as env:
        assert env["entrada.conferencia"].browse([cid]).estado == "devolvida"
    assert "Ação desconhecida" in _toast(_post(web_qa, f"{url}/conferencia/explodir"))
    assert "Conferência cancelada" in _toast(_post(web_qa, f"{url}/conferencia/cancelar"))
    assert "cancelada" in _toast(_post(web_qa, f"{url}/conferencia/contar", {f"c_{itens[0][0]}": "1"}))


def test_deve_recusar_contagem_de_item_de_outra_conferencia_e_ids_invalidos(web_qa):
    url, nid = _nota_aberta(web_qa)
    _cadastrar_e_confirmar(web_qa, url)
    r = _post(web_qa, f"{url}/conferencia/contar", {f"c_{uuid.uuid4()}": "3"})
    assert _toast(r) and "Contagem salva" not in _toast(r)
    r = _post(web_qa, f"{url}/conferencia/contar", {"c_nao-uuid": "3"})
    assert _toast(r) and "Contagem salva" not in _toast(r)
    # valor não numérico não vira contagem
    cid, itens = _conferencia_itens(web_qa.empresa.id, nid)
    r = _post(web_qa, f"{url}/conferencia/contar", {f"c_{itens[0][0]}": "abc"})
    assert "Contagem salva" not in _toast(r)
    with env_commit(web_qa.empresa.id) as env:
        assert env["entrada.conferencia_item"].browse([itens[0][0]]).qtd_contada is None


def test_deve_redirecionar_a_rota_get_da_conferencia_para_a_nota(web_qa):
    url, nid = _nota_aberta(web_qa)
    r = web_qa.get(f"{url}/conferencia", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"{url}#conferencia"


def test_deve_errar_na_conferencia_quando_nota_nao_foi_confirmada(web_qa):
    url, nid = _nota_aberta(web_qa)                                                   # rascunho: não tem conferência
    for rota in ("conferencia/devolver", "conferencia/cancelar", "conferencia/contar"):
        r = _post(web_qa, f"{url}/{rota}", {})
        assert r.status_code == 200 and _toast(r) and "Contagem salva" not in _toast(r) and "devolvida" not in _toast(r)


# ------------------------------------------------------------------ isolamento entre empresas
def test_nao_deve_deixar_outra_empresa_ver_nem_alterar_a_entrada(web_qa):
    url, nid = _nota_aberta(web_qa)
    from mooduo.web.app import app

    with TestClient(app) as ana:                                                      # usuária da empresa A (demonstração)
        ana.post("/login", data={"login": "ana", "senha": "mooduo"})
        r = ana.get(url, follow_redirects=True)
        assert r.url.path == "/entrada" and "Entrada não encontrada" in _toast(r)
        assert "FORNECEDOR LTDA" not in ana.get("/entrada").text
        assert "FORNECEDOR LTDA" not in ana.get("/entrada/parcelas/lista").text
        r = ana.post(f"{url}/confirmar", follow_redirects=True)
        assert _toast(r)
        r = ana.post(f"{url}/opcoes", data={"cfop_entrada": "9999"}, follow_redirects=True)
        assert _toast(r)
        assert ana.get(f"{url}/item/1", follow_redirects=False).status_code == 303
    with env_commit(web_qa.empresa.id) as env:
        n = env["entrada.nota"].browse([nid])
        assert n.estado == "rascunho" and n.cfop_entrada != "9999"

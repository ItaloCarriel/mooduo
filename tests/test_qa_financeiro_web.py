"""QA — telas e rotas HTTP do financeiro (pagamento/recebimento, boleto, comissão, pedidos, carrinho).

Usam uma empresa isolada com dados confirmados (veja tests/qa_helpers.py); nada vaza para as empresas de demonstração.
Casos listados em docs/qa/financeiro.md.
"""

from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)


def _fatura(cid, preco="150", sku="W-1", vendedor=False, condicao=False):
    """Fatura de venda lançada na empresa isolada. Devolve ids (movimento, linha a receber, parcela, pedido, diário)."""
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": f"Cliente {sku}", "tipo_pessoa": "fisica", "eh_cliente": True})
        prod = env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", "preco_base": D("10")})
        extra = {}
        if vendedor:
            v = env["core.parceiro"].create({"nome": f"Vend {sku}", "tipo_pessoa": "fisica", "eh_funcionario": True,
                                             "eh_vendedor": True})
            extra = {"vendedor_id": v.id, "comissao_percentual": D("10")}
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, **extra, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D(preco)})]})
        ped = F.confirmar_venda(env, ped)
        fat = F.lancar(env, F.faturar_venda(env, ped))
        contra = list(env["fin.movimento_linha"].search(Filter.and_(
            Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "contrapartida"))))[0]
        dia = F.diarios_de_pagamento(env)[0]
        return {"mov": fat.id, "linha": contra.id, "parcela": contra.parcela_id, "pedido": ped.id, "diario": dia.id,
                "nome": fat.nome}


def _parcela(cid, pid):
    with env_commit(cid) as env:
        p = env["fin.parcela"].browse([pid])
        return p.situacao, p.pago, p.saldo


# ------------------------------------------------------------------ acesso
def test_rotas_financeiras_exigem_login():
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        for rota in ("/financeiro/painel", f"/financeiro/lancamentos/{uuid.uuid4()}/pagamento",
                     f"/financeiro/lancamentos/{uuid.uuid4()}/boleto", "/financeiro/movimentos"):
            r = anonimo.get(rota, follow_redirects=False)
            assert r.status_code == 303 and "/login" in r.headers["location"], rota
        r = anonimo.post(f"/financeiro/lancamentos/{uuid.uuid4()}/pagamento", data={}, follow_redirects=False)
        assert r.status_code == 303 and "/login" in r.headers["location"]


def test_painel_deve_mostrar_contas_a_pagar_e_a_receber_da_empresa(web_qa):
    _fatura(web_qa.empresa.id, "150", "W-PAINEL")
    r = web_qa.get("/financeiro/painel")
    assert r.status_code == 200 and "150,00" in r.text


def test_fatura_e_listas_do_financeiro_abrem_para_a_empresa(web_qa):
    d = _fatura(web_qa.empresa.id, "99", "W-LISTA")
    assert d["nome"] in web_qa.get(f"/financeiro/movimentos/{d['mov']}").text
    for rota in ("/financeiro/movimentos", "/financeiro/movimentos?f=faturas", "/financeiro/lancamentos",
                 "/financeiro/parcelas", "/financeiro/diarios", "/financeiro/bancos", "/financeiro/contas-bancarias",
                 "/financeiro/contas", "/financeiro/movimentos/novo", "/financeiro/diarios/novo"):
        assert web_qa.get(rota).status_code == 200, rota


def test_usuario_de_outra_empresa_nao_deve_ver_o_pagamento_alheio(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-ISOLA")
    from mooduo.web.app import app

    with TestClient(app) as ana:
        ana.post("/login", data={"login": "ana", "senha": "mooduo"})
        r = ana.get(f"/financeiro/lancamentos/{d['linha']}/pagamento", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/financeiro/movimentos"
        r = ana.post(f"/financeiro/lancamentos/{d['linha']}/pagamento",
                     data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "10"}, follow_redirects=False)
        assert r.status_code in (303, 422)
    assert _parcela(web_qa.empresa.id, d["parcela"])[1] == D("0")          # nada foi baixado


# ------------------------------------------------------------------ formulário de pagamento
def test_formulario_de_recebimento_deve_trazer_residual_diarios_e_data(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-FORM")
    r = web_qa.get(f"/financeiro/lancamentos/{d['linha']}/pagamento")
    assert r.status_code == 200 and "Receber" in r.text and "150,00" in r.text and d["nome"] in r.text
    modal = web_qa.get(f"/financeiro/lancamentos/{d['linha']}/pagamento?modal=1")
    assert modal.status_code == 200 and "<html" not in modal.text.lower()[:200]      # fragmento, sem a página inteira


def test_formulario_de_pagamento_de_linha_que_nao_e_contrapartida_deve_redirecionar(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-NC")
    with env_commit(web_qa.empresa.id) as env:
        item = list(env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", d["mov"]),
                                                                  Filter.eq("tipo_linha", "produto"))))[0].id
    r = web_qa.get(f"/financeiro/lancamentos/{item}/pagamento", follow_redirects=True)
    assert r.status_code == 200 and "Só a linha a pagar ou a receber" in r.text


@pytest.mark.parametrize("valor,trecho", [("abc", "Valor inválido"), ("0", "maior que zero"), ("-5", "maior que zero")])
def test_post_de_pagamento_com_valor_invalido_deve_responder_422_com_a_mensagem(web_qa, valor, trecho):
    d = _fatura(web_qa.empresa.id, "150", f"W-V{valor}")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento",
                    data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": valor})
    assert r.status_code == 422 and trecho in r.text
    assert _parcela(web_qa.empresa.id, d["parcela"]) == ("aberta", D("0"), D("150.00"))


def test_post_de_pagamento_sem_diario_ou_com_data_invalida_deve_responder_422(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-DD")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento", data={"data": "2026-05-01", "valor": "10"})
    assert r.status_code == 422
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento",
                    data={"diario_id": str(d["diario"]), "data": "31/02/2026", "valor": "10"})
    assert r.status_code == 422
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento",
                    data={"diario_id": str(d["diario"]), "data": "2026-02-30", "valor": "10"})
    assert r.status_code == 422
    assert _parcela(web_qa.empresa.id, d["parcela"])[1] == D("0")


def test_post_de_recebimento_parcial_deve_baixar_e_redirecionar_para_a_fatura(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-PARC")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento", follow_redirects=False,
                    data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "50,00", "diferenca": "aberto"})
    assert r.status_code == 303 and r.headers["location"] == f"/financeiro/movimentos/{d['mov']}"
    assert _parcela(web_qa.empresa.id, d["parcela"]) == ("aberta", D("50.00"), D("100.00"))


def test_post_de_recebimento_em_formato_brasileiro_de_milhar_deve_ser_aceito(web_qa):
    d = _fatura(web_qa.empresa.id, "1500", "W-MIL")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento", follow_redirects=False,
                    data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "1.234,56"})
    assert r.status_code == 303
    assert _parcela(web_qa.empresa.id, d["parcela"])[1] == D("1234.56")


def test_post_de_pagamento_em_modal_deve_devolver_json_ok(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-MODAL")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento?modal=1",
                    data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "150"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert _parcela(web_qa.empresa.id, d["parcela"])[0] == "paga"


def test_post_de_baixa_com_desconto_sem_conta_deve_pedir_a_conta_da_diferenca(web_qa):
    from mooduo.addons.mooduo_settings.models import set_values

    with env_commit(web_qa.empresa.id) as env:     # a empresa nasce com a conta do desconto preenchida: aqui ela sai
        set_values(env, {"financeiro.conta_desconto_concedido": None})
    d = _fatura(web_qa.empresa.id, "150", "W-DIF")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento",
                    data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "100", "diferenca": "baixar"})
    assert r.status_code == 422 and "conta da diferença" in r.text
    assert _parcela(web_qa.empresa.id, d["parcela"])[1] == D("0")


def test_post_de_baixa_com_desconto_e_conta_deve_quitar_a_parcela(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-DIF2")
    with env_commit(web_qa.empresa.id) as env:
        conta = F.conta(env, "despesa_comissao").id
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento", follow_redirects=False,
                    data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "100", "diferenca": "baixar",
                          "conta_diferenca_id": str(conta)})
    assert r.status_code == 303 and _parcela(web_qa.empresa.id, d["parcela"])[0] == "paga"


def test_post_de_pagamento_repetido_deve_responder_422_ja_baixada(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-REP")
    dados = {"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "150"}
    assert web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento", data=dados, follow_redirects=False).status_code == 303
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento", data=dados)
    assert r.status_code == 422 and "já foi baixada" in r.text


# ------------------------------------------------------------------ boleto
def test_boleto_form_e_post_com_codigo_devem_gravar_na_parcela(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-BOL")
    assert web_qa.get(f"/financeiro/lancamentos/{d['linha']}/boleto").status_code == 200
    assert web_qa.get(f"/financeiro/lancamentos/{d['linha']}/boleto?modal=1").status_code == 200
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/boleto", data={"boleto_codigo": "23790 12345"},
                    follow_redirects=False)
    assert r.status_code == 303
    with env_commit(web_qa.empresa.id) as env:
        assert F.boleto_da_parcela(env, d["parcela"])["codigo"] == "23790 12345"


def test_boleto_com_arquivo_que_nao_e_pdf_deve_responder_422(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-BOL2")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/boleto", data={"boleto_codigo": "1"},
                    files={"boleto_pdf": ("virus.pdf", b"MZ nao e pdf", "application/pdf")})
    assert r.status_code == 422 and "PDF" in r.text


def test_boleto_pdf_deve_ser_baixado_inline_e_404_quando_nao_existe(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-BOL3")
    assert web_qa.get(f"/financeiro/parcelas/{d['parcela']}/boleto").status_code == 404
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/boleto", data={"boleto_codigo": "9"},
                    files={"boleto_pdf": ('b"x".pdf', b"%PDF-1.4 corpo", "application/pdf")}, follow_redirects=False)
    assert r.status_code == 303
    pdf = web_qa.get(f"/financeiro/parcelas/{d['parcela']}/boleto")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content == b"%PDF-1.4 corpo"
    assert "inline" in pdf.headers["content-disposition"] and '"x"' not in pdf.headers["content-disposition"].split("filename=")[1]


def test_boleto_de_linha_sem_parcela_deve_redirecionar(web_qa):
    _fatura(web_qa.empresa.id, "150", "W-BOL4")
    r = web_qa.get(f"/financeiro/lancamentos/{uuid.uuid4()}/boleto", follow_redirects=False)
    assert r.status_code == 303
    r = web_qa.post(f"/financeiro/lancamentos/{uuid.uuid4()}/boleto", data={"boleto_codigo": "1"}, follow_redirects=False)
    assert r.status_code in (303, 422)


def test_pagamento_com_boleto_junto_deve_salvar_o_boleto_mesmo_se_a_baixa_falhar(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-BOL5")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento",
                    data={"diario_id": str(d["diario"]), "data": "2026-05-01", "valor": "0", "boleto_codigo": "777"})
    assert r.status_code == 422
    with env_commit(web_qa.empresa.id) as env:
        assert F.boleto_da_parcela(env, d["parcela"])["codigo"] == "777"


def test_pagamento_com_acao_boleto_nao_deve_baixar_a_parcela(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-BOL6")
    r = web_qa.post(f"/financeiro/lancamentos/{d['linha']}/pagamento", follow_redirects=False,
                    data={"acao": "boleto", "boleto_codigo": "555"})
    assert r.status_code == 303 and _parcela(web_qa.empresa.id, d["parcela"])[1] == D("0")


# ------------------------------------------------------------------ comissão
def test_gerar_comissao_sem_selecao_deve_avisar_e_voltar(web_qa):
    r = web_qa.post("/financeiro/lancamentos/gerar-comissao", data={"back": "/financeiro/lancamentos"}, follow_redirects=True)
    assert r.status_code == 200 and "Escolha as comissões" in r.text


def test_gerar_comissao_com_linha_invalida_deve_mostrar_o_erro(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-COM1")
    r = web_qa.post("/financeiro/lancamentos/gerar-comissao", data={"ids": [str(d["linha"])]}, follow_redirects=True)
    assert "Selecione só as provisões" in r.text


def test_gerar_comissao_valida_deve_criar_fatura_em_rascunho_e_abri_la(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-COM2", vendedor=True)
    with env_commit(web_qa.empresa.id) as env:
        prov = list(env["fin.movimento_linha"].search(Filter.and_(
            Filter.eq("movimento_id", d["mov"]), Filter.eq("tipo_linha", "comissao"), Filter.gt("credito", 0))))[0].id
    r = web_qa.post("/financeiro/lancamentos/gerar-comissao", data={"ids": [str(prov)]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/financeiro/movimentos/")
    r2 = web_qa.post("/financeiro/lancamentos/gerar-comissao", data={"ids": [str(prov)]}, follow_redirects=True)
    assert "já foi faturada" in r2.text                                  # a mesma provisão não fatura duas vezes


# ------------------------------------------------------------------ pedidos e carrinho
def _pedido_rascunho(cid, sku, uid=None, *, informar_forma=True):
    from mooduo.addons.mooduo_settings.pagamento import garantir_padroes

    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": f"Cli {sku}", "tipo_pessoa": "fisica", "eh_cliente": True})
        if uid:
            v = env["core.parceiro"].create({"nome": f"Vendedor {sku}", "tipo_pessoa": "fisica",
                                              "eh_funcionario": True, "eh_vendedor": True})
            env.conn.execute("UPDATE core_user SET parceiro_id = %s WHERE id = %s", (v.id, uid))
        garantir_padroes(env)
        forma = env["pgto.forma"].search(Filter.eq("company_id", cid), limit=1)
        ped = env["venda.pedido"].create({"parceiro_id": cli.id,
                                         "forma_pagamento_id": forma.id if informar_forma else None,
                                         "item_ids": [("create", {
            "descricao": "Serviço", "quantidade": D("2"), "preco_unitario": D("30")})]})
        return ped.id


def test_confirmar_pedido_exige_parceiro_do_operador_e_forma_de_pagamento(web_qa):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        env.conn.execute("UPDATE core_user SET parceiro_id = NULL WHERE id = %s", (uid,))
    sem_operador = _pedido_rascunho(cid, "W-SEM-OPERADOR")
    r = web_qa.post(f"/vendas/{sem_operador}/confirmar", follow_redirects=True)
    assert "vinculado a um parceiro" in r.text
    sem_forma = _pedido_rascunho(cid, "W-SEM-FORMA", uid, informar_forma=False)
    r = web_qa.post(f"/vendas/{sem_forma}/confirmar-faturar", follow_redirects=True)
    assert "Informe a forma de pagamento" in r.text
    with env_commit(cid) as env:
        assert env["venda.pedido"].browse([sem_operador]).estado == "rascunho"
        assert env["venda.pedido"].browse([sem_forma]).estado == "rascunho"


def test_lancar_fatura_de_cliente_exige_condicao_sem_alterar_rascunho(web_qa):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    pid = _pedido_rascunho(cid, "W-SEM-CONDICAO", uid)
    with env_commit(cid) as env:
        fat = F.faturar_venda(env, F.confirmar_venda(env, env["venda.pedido"].browse([pid])))
        fid, = fat.ids
        assert not fat.condicao_id
    r = web_qa.post(f"/financeiro/movimentos/{fid}/lancar", follow_redirects=True)
    assert "Informe a condição de pagamento" in r.text
    with env_commit(cid) as env:
        fat = env["fin.movimento"].browse([fid])
        assert fat.estado == "rascunho"
        cond = env["pgto.condicao"].search(Filter.eq("company_id", cid), limit=1)
        fat.write({"condicao_id": cond.id})
        # A baixa também consulta OS para não movimentar estoque duas vezes.
        env.conn.execute("UPDATE core_user SET is_admin = TRUE WHERE id = %s", (uid,))
    r = web_qa.post(f"/financeiro/movimentos/{fid}/lancar", follow_redirects=True)
    assert "Lançamento confirmado" in r.text
    with env_commit(cid) as env:
        assert env["fin.movimento"].browse([fid]).estado == "lancado"


def test_confirmar_pedido_pela_rota_deve_mudar_o_estado_e_gerar_carrinho(web_qa):
    pid = _pedido_rascunho(web_qa.empresa.id, "W-PED1", web_qa.empresa.user_id)
    r = web_qa.post(f"/vendas/{pid}/confirmar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/vendas/{pid}"
    with env_commit(web_qa.empresa.id) as env:
        ped = env["venda.pedido"].browse([pid])
        assert ped.estado == "confirmado"
        assert ped.vendedor_id == env.conn.execute(
            "SELECT parceiro_id FROM core_user WHERE id = %s", (web_qa.empresa.user_id,)).fetchone()[0]
        assert env["ped.carrinho"].search_count(Filter.eq("venda_id", pid)) == 1
    r2 = web_qa.post(f"/vendas/{pid}/confirmar", follow_redirects=True)
    assert "em rascunho" in r2.text                                            # segunda confirmação mostra o erro


def test_confirmar_e_faturar_deve_abrir_a_fatura_em_rascunho(web_qa):
    pid = _pedido_rascunho(web_qa.empresa.id, "W-PED2", web_qa.empresa.user_id)
    r = web_qa.post(f"/vendas/{pid}/confirmar-faturar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/financeiro/movimentos/")
    with env_commit(web_qa.empresa.id) as env:
        fat = list(env["fin.movimento"].search(Filter.eq("venda_id", pid)))[0]
        assert fat.estado == "rascunho" and fat.valor_total == D("60.00")
        assert fat.forma_pagamento_id == env["venda.pedido"].browse([pid]).forma_pagamento_id


def test_confirmar_e_faturar_pedido_inexistente_deve_voltar_com_erro(web_qa):
    falso = uuid.uuid4()
    r = web_qa.post(f"/vendas/{falso}/confirmar-faturar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/vendas/{falso}"          # volta, sem erro 500
    assert web_qa.get(r.headers["location"], follow_redirects=True).status_code == 200


def test_botao_faturas_do_pedido_sem_fatura_avisa_e_com_uma_abre_direto(web_qa):
    pid = _pedido_rascunho(web_qa.empresa.id, "W-PED3", web_qa.empresa.user_id)
    r = web_qa.get(f"/vendas/{pid}/faturas", follow_redirects=True)  # em rascunho ainda não há fatura
    assert "ainda não tem fatura" in r.text
    web_qa.post(f"/vendas/{pid}/confirmar")                             # a venda confirmada já nasce com a fatura em rascunho
    r = web_qa.get(f"/vendas/{pid}/faturas", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/financeiro/movimentos/")
    web_qa.post(f"/vendas/{pid}/confirmar-faturar")                    # já confirmado: a rota recusa e não cria outra fatura
    assert web_qa.get(f"/vendas/{pid}/faturas", follow_redirects=False).headers["location"] == r.headers["location"]
    outro = _pedido_rascunho(web_qa.empresa.id, "W-PED3B", web_qa.empresa.user_id)
    web_qa.post(f"/vendas/{outro}/confirmar-faturar")
    r = web_qa.get(f"/vendas/{outro}/faturas", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/financeiro/movimentos/")


def test_imprimir_e_pdf_do_pedido_devem_responder(web_qa):
    pid = _pedido_rascunho(web_qa.empresa.id, "W-PED4", web_qa.empresa.user_id)
    web_qa.post(f"/vendas/{pid}/confirmar")
    imp = web_qa.get(f"/vendas/{pid}/imprimir")
    assert imp.status_code == 200 and "60,00" in imp.text
    pdf = web_qa.get(f"/vendas/{pid}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_carrinho_pelas_rotas_conclui_cancela_e_reabre(web_qa):
    # com o app Entregas instalado (nos testes vem tudo instalado), cancelar e reabrir são do Administrador dele
    from mooduo import db

    with db.init_pool().connection() as conn, conn.transaction():
        conn.execute("""INSERT INTO acesso_usuario_grupo (grupo_id, user_id)
                        SELECT id, %s FROM acesso_grupo WHERE categoria = 'entregas' AND nome = 'Administrador'
                        ON CONFLICT DO NOTHING""", (web_qa.empresa.user_id,))
    pid = _pedido_rascunho(web_qa.empresa.id, "W-CAR", web_qa.empresa.user_id)
    web_qa.post(f"/vendas/{pid}/confirmar")
    with env_commit(web_qa.empresa.id) as env:
        cid = list(env["ped.carrinho"].search(Filter.eq("venda_id", pid)))[0].id
    estados = []
    for acao in ("concluir", "cancelar", "reabrir"):
        r = web_qa.post(f"/carrinhos/{cid}/{acao}", follow_redirects=False)
        assert r.status_code == 303, acao
        with env_commit(web_qa.empresa.id) as env:
            estados.append(env["ped.carrinho"].browse([cid]).estado)
    # reabrir um carrinho cujos itens já foram todos entregues volta como concluído (o estado segue as quantidades)
    assert estados == ["concluido", "cancelado", "concluido"]
    assert web_qa.get(f"/vendas/{pid}/carrinho", follow_redirects=False).status_code == 303


def test_nfe_abre_fiscal_mas_cupom_sem_habilitacao_volta_para_fatura(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-NFE")
    r = web_qa.post(f"/financeiro/movimentos/{d['mov']}/emitir-nfe", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fiscal/fatura/{d['mov']}"
    r = web_qa.post(f"/financeiro/movimentos/{d['mov']}/emitir-nfce", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/financeiro/movimentos/{d['mov']}"
    assert "A emissão de NFC-e não está habilitada" in web_qa.get(r.headers["location"]).text

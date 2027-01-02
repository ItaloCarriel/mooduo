"""Integração de pagamentos da comanda com o caixa em revisão."""
from decimal import Decimal

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.addons.mooduo_pos_restaurant import conta as CT, servico as RS
from mooduo.orm import Filter
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa, _forma


@pytest.fixture()
def restaurante(web_qa):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        _forma(env, "dinheiro", "Dinheiro")
        _forma(env, "pix", "Pix")
        sessao = C.abrir(env, _caixa(env, "comandas").id, "0")
        prod = env["core.produto"].create({"sku": "REST-LAB", "nome": "Prato", "preco_base": 40})
        item = env["rest.item"].create({"nome": "Prato", "preco": 40, "produto_id": prod.id})
        ids = []
        for n in ("nova", "pendente", "paga"):
            mesa = env["rest.mesa"].create({"nome": n, "lugares": 4})
            comanda = RS.abrir_comanda(env, mesa_id=mesa.id)
            RS.adicionar_item(env, comanda.id, item.id)
            CT.definir_taxa(env, comanda.id, 0)
            RS.enviar_a_cozinha(env, comanda.id)
            for linha in env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id)):
                linha.write({"estado": "entregue"})
            ids.append(comanda.id)
        pendente = env["rest.pagamento"].create({
            "comanda_id": ids[1], "forma": "pix", "valor": 40, "pix_id": "synthetic-pix", "estado": "pendente"})
        pago = CT.registrar_pagamento(env, ids[2], "dinheiro", "40", client_request_id="ja-recebido")
        from mooduo.addons.mooduo_settings.models import set_values

        set_values(env, {"restaurante.pix_webhook": "segredo-apenas-sintetico"})
        sid, pid, pago_id = sessao.id, pendente.id, pago.id
    with _admin() as adm:
        adm.execute("""DELETE FROM acesso_usuario_grupo WHERE user_id=%s""", (uid,))
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE (categoria='pdv' AND nome='Usuário')
                 OR (categoria='restaurante' AND nome='Caixa') ON CONFLICT DO NOTHING""", (uid,))
        assert adm.execute("SELECT is_admin FROM core_user WHERE id=%s", (uid,)).fetchone() == (False,)
    return sid, ids, pid, pago_id


def _snapshot(cid):
    with _admin() as adm:
        return {
            "pagamentos": adm.execute("""SELECT id,estado,valor,forma,client_request_id,pix_id FROM rest_pagamento
                WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
            "comandas": adm.execute("""SELECT id,estado,movimento_id,venda_id FROM rest_comanda
                WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
            **{t: adm.execute(f"SELECT count(*) FROM {t} WHERE company_id=%s", (cid,)).fetchone()[0]
               for t in ("fin_movimento_caixa", "fin_movimento", "venda_pedido", "estoque_movimento", "core_parceiro")},
        }


class Gateway:
    def __init__(self):
        self.chamadas = []

    def criar(self, *args):
        self.chamadas.append("criar")
        return {"id": "teste", "copia_cola": "sintetico"}

    def pago(self, *args):
        self.chamadas.append("pago")
        return True


def test_restaurante_recebimento_e_nova_cobranca_sem_efeitos(web_qa, restaurante, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    sid, (nova, _, paga), _, pago_id = restaurante
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    gw = Gateway()
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert C.caixa_de_comandas_aberto(env).id == sid
        assert CT.conta(env, nova)["a_pagar"] == Decimal("40")
        for forma in ("dinheiro", "cartao_credito", "cartao_debito", "pix"):
            with pytest.raises(RS.RestauranteErro, match="revisão.*Não cobre novamente"):
                CT.registrar_pagamento(env, nova, forma, "40", gateway=gw if forma == "pix" else None)
        assert CT.registrar_pagamento(env, paga, "dinheiro", "40", client_request_id="ja-recebido").id == pago_id
    assert not gw.chamadas
    assert _snapshot(cid) == antes
    r = web_qa.post(f"/restaurante/mapa/comanda/{nova}/pagar",
                    data={"forma": "dinheiro", "valor": "40"})
    assert r.status_code == 200 and "Não cobre novamente" in r.text
    assert "Pagamento registrado." not in r.text
    assert _snapshot(cid) == antes


def test_restaurante_pix_existente_e_fechamento_sem_falsa_confirmacao(web_qa, restaurante, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (_, _, paga), pid, _ = restaurante
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    gw = Gateway()
    fiscal = []
    from mooduo.addons.mooduo_pos_restaurant import faturamento
    monkeypatch.setattr(faturamento, "ao_fechar", lambda *a: fiscal.append(a))
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        with pytest.raises(RS.RestauranteErro, match="revisão.*Não cobre novamente"):
            CT.confirmar_pix(env, pid, gw)
        with pytest.raises(RS.RestauranteErro, match="revisão.*Não cobre novamente"):
            RS.fechar_comanda(env, paga)
    assert not gw.chamadas and not fiscal
    assert _snapshot(cid) == antes
    r = web_qa.post(f"/api/restaurante/pix/aviso/{cid}/segredo-apenas-sintetico",
                    json={"data": {"id": "synthetic-pix"}})
    assert r.status_code == 503 and r.json()["ok"] is False
    r = web_qa.post(f"/restaurante/mapa/comanda/{paga}/finalizar")
    assert r.status_code == 200 and "Não cobre novamente" in r.text
    assert "Conta fechada." not in r.text and not fiscal
    assert _snapshot(cid) == antes


def test_restaurante_modelo_pagamento_lote_direto_nao_pode_fabricar_recebimentos(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, _, _), _, _ = restaurante
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    bloqueado = False
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        try:
            env["rest.pagamento"].create_batch([
                {"comanda_id": nova, "forma": "dinheiro", "valor": 20, "estado": "pago"},
                {"comanda_id": nova, "forma": "online", "valor": 20, "estado": "pago",
                 "client_request_id": "ifood-pg-falso", "pessoa": "iFood"},
            ])
        except AccessError:
            bloqueado = True
    assert _snapshot(cid) == antes, "O lote direto registrou pagamentos no banco."
    assert bloqueado


def test_restaurante_modelo_pagamento_direto_preserva_registro_pago_pendente_e_exclusao(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (_, _, _), pid, pago_id = restaurante
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    recusadas = []
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        for id_, vals in ((pid, {"estado": "pago"}), (pago_id, {"valor": 99}),
                          (pago_id, {"estado": "cancelado"}), (pid, {"forma": "online"})):
            try:
                env["rest.pagamento"].browse([id_]).write(vals)
            except AccessError:
                recusadas.append(id_)
    assert _snapshot(cid) == antes, "Pagamento existente foi alterado diretamente."
    assert len(recusadas) == 4


def test_restaurante_provedores_online_nativos_preservam_recebimento_sem_gaveta(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF, dmuch as DM
    from tests.test_restaurante import _det, _dm, _ev, _IfoodFalso

    cid = web_qa.empresa.id
    antes = _snapshot(cid)["fin_movimento_caixa"]
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        a = IF.importar_pedido(env, _det("lab-ifood"))
        b = DM.importar_pedido(env, _dm("lab-dmuch"))
        assert IF.importar_pedido(env, _det("lab-ifood")).id == a.id
        assert DM.importar_pedido(env, _dm("lab-dmuch")).id == b.id
        for p, valor in ((a, Decimal("33")), (b, Decimal("78"))):
            pg = env["rest.pagamento"].search(Filter.eq("comanda_id", p.comanda_id))
            assert len(pg) == 1 and pg.forma == "online" and pg.estado == "pago" and pg.valor == valor
        c = _IfoodFalso(eventos=[_ev("lab-can", "CAN", "lab-ifood")])
        assert IF.sincronizar(env, c)["falhas"] == 0 and c.confirmados == ["lab-can"]
        assert env["rest.pagamento"].search(Filter.eq("comanda_id", a.comanda_id)).estado == "cancelado"
        assert env["rest.comanda"].browse([a.comanda_id]).estado == "cancelada"
        DM._conciliar(env, b, _dm("lab-dmuch", status="CANCELED"))
        assert env["rest.pagamento"].search(Filter.eq("comanda_id", b.comanda_id)).estado == "cancelado"
        assert env["rest.comanda"].browse([b.comanda_id]).estado == "cancelada"
    assert _snapshot(cid)["fin_movimento_caixa"] == antes


def test_restaurante_cancelamento_inseguro_nao_apaga_pix_pendente(web_qa, restaurante, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (_, _, _), pid, _ = restaurante
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    recusado = False
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        try:
            CT.cancelar_pagamento(env, pid)
        except RS.RestauranteErro:
            recusado = True
    assert _snapshot(cid) == antes, "Pix externo pendente foi cancelado localmente sem conferência."
    assert recusado
    rid = restaurante[1][1]
    r = web_qa.post(f"/restaurante/mapa/comanda/{rid}/pagamento/{pid}/cancelar")
    assert r.status_code == 200 and "Não cobre novamente" in r.text
    assert "Pagamento cancelado." not in r.text
    assert _snapshot(cid) == antes


def test_restaurante_gerente_nao_exclui_pagamento_historico(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, _, _, pago_id = restaurante
    antes = _snapshot(cid)
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
             SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Gerente'
             ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    bloqueado = False
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        try:
            env["rest.pagamento"].browse([pago_id]).unlink()
        except AccessError:
            bloqueado = True
    assert _snapshot(cid) == antes, "Gerente apagou pagamento histórico."
    assert bloqueado


def test_restaurante_cancelamento_marketplace_com_pagamento_local_nao_confirma_evento(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF
    from tests.test_restaurante import _det, _ev, _IfoodFalso

    cid = web_qa.empresa.id
    with env_commit(cid) as env:
        pedido = IF.importar_pedido(env, _det("mix-lab", prepago=33))
        CT.registrar_pagamento(env, pedido.comanda_id, "dinheiro", "27")
        id_pedido = pedido.id
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    cl = _IfoodFalso(eventos=[_ev("lab-can-mix", "CAN", "mix-lab")])
    with env_commit(cid) as env:
        resultado = IF.sincronizar(env, cl)
        assert env["rest.ifood_pedido"].browse([id_pedido]).estado == "PLACED"
        assert env["rest.ifood_evento"].search_count(Filter.eq("evento_id", "lab-can-mix")) == 0
    assert resultado["falhas"] == 1 and cl.confirmados == []
    assert _snapshot(cid) == antes


def test_restaurante_importador_sem_acl_nao_deixa_comanda_ou_pagamento_orfao(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF, dmuch as DM
    from mooduo.orm import AccessError
    from tests.test_restaurante import _det, _dm

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    antes = _snapshot(cid)
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert env.acesso.pode("rest.comanda", "create") and env.acesso.pode("rest.pagamento", "create")
        assert not env.acesso.pode("rest.ifood_pedido", "create")
        for importer, dado in ((IF.importar_pedido, _det("acl-indev")),
                                (DM.importar_pedido, _dm("acl-indev"))):
            with pytest.raises(AccessError, match="pedido do ifood"):
                importer(env, dado)
    assert _snapshot(cid) == antes


def test_restaurante_delivery_much_recusa_mista_nao_chama_provedor(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM
    from tests.test_restaurante import _dm

    cid = web_qa.empresa.id
    with env_commit(cid) as env:
        pedido = DM.importar_pedido(env, _dm("mix-dm", forma="MONEY"))
        CT.registrar_pagamento(env, pedido.comanda_id, "dinheiro", "78")
        pid = pedido.id
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    chamadas = []

    class Cliente:
        def cancelar(self, *a):
            chamadas.append(a)

    with env_commit(cid) as env:
        with pytest.raises(RS.RestauranteErro, match="Não cobre novamente"):
            DM.recusar(env, pid, "Teste", Cliente())
        assert env["rest.ifood_pedido"].browse([pid]).estado == "PLACED"
    assert not chamadas and _snapshot(cid) == antes


def test_restaurante_pagamentos_mcp_nao_oferece_crud_direto_no_lab(web_qa, restaurante, monkeypatch):
    from fastapi.testclient import TestClient
    from mooduo.addons.mooduo_mcp import conexoes as C, registro as R
    from mooduo.web import app as W, mcp_oauth as O, mcp_web as M
    from tests.test_mcp_chat_http import _autenticar, _call, _csrf, _nomes
    from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp

    garantir_modulo_mcp()
    qa = web_qa.empresa
    _, _, _, pago_id = restaurante
    with _admin() as adm:
        adm.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (qa.user_id,))
    with env_commit(qa.id) as env:
        for modulo in (C.MODULO, "mooduo_pos_restaurant"):
            env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
                ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (qa.id, modulo))
    monkeypatch.setattr(M, "_JANELAS", {})
    opts = {"base_url": O.ISSUER, "follow_redirects": False}
    base = "/integracoes/mcp/ferramentas"
    modelo = "rest.pagamento"
    with TestClient(W.app, **opts) as browser, TestClient(W.app, **opts) as api:
        assert browser.post("/login", data={"login": qa.login, "senha": qa.senha}).status_code == 303
        browser.post("/empresa", data={"company_id": str(qa.id)})
        pagina = browser.get(base)
        urls = {}
        for op in ("read", "write"):
            assert f'value="{modelo}|{op}"' in pagina.text
            r = browser.post(base + "/registrar", data={"modelo": modelo, "operacao": op,
                                                         "mcp_csrf": _csrf(pagina.text)})
            assert r.status_code == 303
            urls[op] = r.headers["location"]
            detalhe = browser.get(urls[op])
            r = browser.post(urls[op] + "/salvar", data={"mcp_csrf": _csrf(detalhe.text),
                "ativa": "1", "limite_max": "30", "usuario": str(qa.user_id), "campo_valor": "1"})
            assert r.status_code == 303
        cliente = api.post(O.PREFIXO + "/register", json={"redirect_uris": [O.RETORNO_CHATGPT]}).json()["client_id"]
        token = _autenticar(browser, api, cliente, True)["access_token"]
        w, read = R.nome_da(modelo, "write"), R.nome_da(modelo, "read")
        assert {w, read} <= _nomes(api, token)
        antes = _snapshot(qa.id)
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        pagina = browser.get(base)
        assert f'value="{modelo}|create"' not in pagina.text
        assert w not in _nomes(api, token) and read in _nomes(api, token)
        _call(api, token, w, {"id": str(pago_id), "valor": 99}, erro=True)
        rec = _call(api, token, read, {"id": str(pago_id)})["registros"]
        assert len(rec) == 1 and rec[0]["id"] == str(pago_id) and "valor" in rec[0]
        r = browser.post(base + "/registrar", data={"modelo": modelo, "operacao": "create",
                                                      "mcp_csrf": _csrf(pagina.text)})
        assert r.status_code == 400 and "revisão de permissões" in r.text
        detalhe = browser.get(urls["write"])
        r = browser.post(urls["write"] + "/salvar", data={"mcp_csrf": _csrf(detalhe.text), "ativa": "1",
            "limite_max": "30", "usuario": str(qa.user_id), "campo_valor": "1"})
        assert r.status_code == 400 and "revisão de permissões" in r.text
        assert _snapshot(qa.id) == antes


def test_restaurante_comanda_pai_recusa_grade_sem_efeitos(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, pendente, paga), pgid, pago_id = restaurante
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
             SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
             ON CONFLICT DO NOTHING""", (uid,))
    def snapshot():
        with _admin() as adm:
            return (_snapshot(cid), adm.execute("""SELECT id,nome,observacao,total FROM rest_comanda
                 WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                    adm.execute("""SELECT id,proximo,periodo_atual FROM settings_sequencia
                 WHERE company_id=%s AND codigo='rest.comanda'""", (cid,)).fetchall(),
                    adm.execute("""SELECT id,comanda_id,descricao FROM rest_comanda_item
                 WHERE company_id=%s ORDER BY id""", (cid,)).fetchall())
    antes = snapshot()
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    bloqueadas = []
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        M = env["rest.comanda"]
        val = {"forma": "dinheiro", "valor": 40, "estado": "pago"}
        for fn in (
            lambda: M.create_batch([{"tipo": "retirada", "observacao": "lote primeiro"},
                                   {"tipo": "retirada", "pagamento_ids": [("create", val)]}]),
            lambda: M.browse([nova]).write({"observacao": "parcial", "pagamento_ids": [("create", val)]}),
            lambda: M.browse([pendente]).write({"observacao": "parcial", "pagamento_ids": [("update", pgid, {"estado": "pago"})]}),
            lambda: M.browse([paga]).write({"observacao": "parcial", "pagamento_ids": [("delete", pago_id)]}),
            lambda: M.browse([nova]).write({"pagamento_ids": [("link", pgid)]}),
            lambda: M.browse([nova])._do_write({"observacao": "parcial", "pagamento_ids": [("create", val)]}, "alterado"),
        ):
            try:
                fn()
            except AccessError:
                bloqueadas.append(True)
        # O gancho legado gera o número antes de aplicar os filhos.
        # Uma contribuição posterior de gancho também deve desfazer a sequência.
        def inserir_pagamento(model, vals, rec):
            return {**vals, "pagamento_ids": [("create", val)]}
        with monkeypatch.context() as mp:
            mp.setattr(type(M), "_vals_hooks", [*type(M)._vals_hooks, inserir_pagamento])
            with pytest.raises(AccessError, match="Pagamentos da comanda em revisão"):
                M.create({"tipo": "retirada"})
            with pytest.raises(AccessError, match="Pagamentos da comanda em revisão"):
                M.browse([nova]).write({"observacao": "gancho recusado"})
    assert snapshot() == antes
    assert len(bloqueadas) == 6

    # Abertura comum e edição de dados não financeiros continuam no fluxo nativo.
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        c = RS.abrir_comanda(env, tipo="retirada", observacao="legítima")
        c.write({"observacao": "alterada", "pagamento_ids": []})
        assert c.observacao == "alterada" and c.estado == "aberta"
        assert not env["rest.pagamento"].search(Filter.eq("comanda_id", c.id))


def test_comanda_estado_e_vinculos_diretos_recusados_sem_efeitos(web_qa, restaurante, monkeypatch):
    from mooduo import clock
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, pendente, paga), _, _ = restaurante
    with env_commit(cid) as env:
        parceiro = env["core.parceiro"].create({"nome": "Documento alheio sintético", "eh_cliente": True})
        venda = env["venda.pedido"].create({"parceiro_id": parceiro.id})
        mov = env["fin.movimento"].create({"tipo": "compra", "parceiro_id": parceiro.id})
        venda_id, mov_id = venda.id, mov.id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        M = env["rest.comanda"]
        recusadas = []
        for fn in (
            lambda: M.browse([nova]).write({"estado": "fechada", "fechada_em": clock.now()}),
            lambda: M.browse([pendente]).write({"estado": "cancelada", "motivo_cancelamento": "falso"}),
            lambda: M.browse([paga]).write({"venda_id": venda_id, "movimento_id": mov_id}),
            lambda: M.browse([nova])._do_write({"estado": "fechada"}, "alterado"),
            lambda: M.create_batch([{"tipo": "retirada"}, {"tipo": "retirada", "estado": "fechada"}]),
            lambda: M.create({"tipo": "retirada", "movimento_id": mov_id}),
        ):
            try:
                fn()
            except AccessError:
                recusadas.append(True)
        assert len(recusadas) == 6
        def injeta_estado(model, vals, rec):
            return {**vals, "estado": "fechada"}
        with monkeypatch.context() as mp:
            mp.setattr(type(M), "_vals_hooks", [*type(M)._vals_hooks, injeta_estado])
            with pytest.raises(AccessError, match="Situação e vínculos"):
                M.browse([nova]).write({"observacao": "gancho"})
            with pytest.raises(AccessError, match="Situação e vínculos"):
                M.create({"tipo": "retirada"})
    assert _snapshot(cid) == antes


def test_comanda_nativa_cancelamento_juncao_e_zero_sem_emissao(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import faturamento as FT, migracao as MG
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        mesas = [env["rest.mesa"].create({"nome": n, "lugares": 4}) for n in ("A-nativa", "B-nativa", "C-nativa")]
        a, b, c = [RS.abrir_comanda(env, mesa_id=m.id) for m in mesas]
        prato = env["rest.item"].create({"nome": "Prato cortesia", "preco": 0})
        RS.adicionar_item(env, a.id, prato.id)
        RS.adicionar_item(env, b.id, prato.id)
        RS.adicionar_item(env, c.id, prato.id)
        CT.definir_taxa(env, c.id, 0)
        RS.enviar_a_cozinha(env, c.id)
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c.id)):
            i.write({"estado": "entregue"})
        cancelavel = RS.abrir_comanda(env, tipo="retirada")
        ids, mid = (a.id, b.id, c.id, cancelavel.id), (mesas[0].id, mesas[1].id)
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    chamadas = []
    monkeypatch.setattr(FT, "ao_fechar", lambda *a: chamadas.append(a))
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        a, b, c, cancelavel = ids
        assert RS.cancelar_comanda(env, cancelavel, motivo="Sem itens").estado == "cancelada"
        assert MG.migrar_mesa(env, *mid, modo="juntar")[0] == "juntar"
        assert env["rest.comanda"].browse([a]).estado == "cancelada"
        assert len(env["rest.comanda_item"].search(Filter.eq("comanda_id", b))) == 2
        assert RS.fechar_comanda(env, c).estado == "fechada"
        assert "nenhuma nota" in env["rest.comanda"].browse([c]).fiscal_obs
        with pytest.raises(RS.RestauranteErro, match="Faturamento da comanda em revisão"):
            FT.faturar_comanda(env, c)
        with pytest.raises(RS.RestauranteErro, match="Emissão fiscal da comanda em revisão"):
            FT.emitir_nfce(env, c)
        with pytest.raises(AccessError, match="Situação e vínculos"):
            env["rest.comanda"].browse([a]).write({"estado": "aberta"})
    depois = _snapshot(cid)
    assert not chamadas
    assert all(depois[k] == antes[k] for k in antes if k != "comandas")


def test_comanda_nativa_recusa_juncao_pendente_e_gancho_malformado_sem_parcial(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import migracao as MG
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, pendente, _), _, _ = restaurante
    with env_commit(cid) as env:
        c = RS.abrir_comanda(env, tipo="retirada")
        prato = env["rest.item"].create({"nome": "Cancelável", "preco": 1})
        RS.adicionar_item(env, c.id, prato.id)
        cancelavel = c.id
        mid = tuple(env["rest.comanda"].browse([i]).mesa_id for i in (pendente, nova))
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    def snapshot():
        with _admin() as adm:
            return (_snapshot(cid), adm.execute("""SELECT id,comanda_id,estado,subtotal,motivo_cancelamento
                FROM rest_comanda_item WHERE company_id=%s ORDER BY id""", (cid,)).fetchall())
    antes = snapshot()
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        with pytest.raises(AccessError, match="Não cobre novamente"):
            MG.migrar_mesa(env, *mid, modo="juntar")
        def adulterar(rec, vals):
            if rec._name == "rest.comanda" and vals.get("estado") == "cancelada":
                vals["estado"] = "fechada"
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError, match="Situação e vínculos"):
                RS.cancelar_comanda(env, cancelavel, motivo="Cancelamento legítimo")
    assert snapshot() == antes


def test_item_e_comanda_nao_cruzam_empresa_ou_historico(web_qa, restaurante, companies, monkeypatch):
    from mooduo import clock
    from mooduo.orm import AccessError, Environment
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    outra = companies["B"]
    _, (nova, _, _), _, _ = restaurante
    with env_commit(cid) as env:
        fechada = RS.abrir_comanda(env, tipo="retirada")
        prato = env["rest.item"].create({"nome":"Item histórico","preco":0})
        linha_f = RS.adicionar_item(env, fechada.id, prato.id)
        fechada.write({"estado":"fechada","fechada_em":clock.now()})
        linha = env["rest.comanda_item"].search(Filter.eq("comanda_id",nova))
        ids = (fechada.id, linha_f.id, linha.id, prato.id)
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome IN ('Garçom','Gerente')
            ON CONFLICT DO NOTHING""", (uid,))
    f_id, lf_id, l_id, prato_id = ids
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB","1")

    class DescartarFixture(Exception):
        pass

    with pytest.raises(DescartarFixture):
        # Dados da segunda empresa e vínculo temporário, jamais persistidos.
        with db.pooled_env(user_id=None,company_id=outra,company_ids=[cid,outra]) as setup:
            monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB")
            setup.conn.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (uid,outra))
            c_b = RS.abrir_comanda(setup,tipo="retirada")
            linha_b = setup["rest.comanda_item"].create({"comanda_id":c_b.id,"descricao":"Outro"})
            monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB","1")
            ator = Environment(setup.conn,user_id=uid,company_id=cid,company_ids=[cid,outra],
                              node_id=setup.node_id,node_tag=setup.node_tag)
            ator.apply_db_context()
            M,I = ator["rest.comanda"], ator["rest.comanda_item"]
            assert M.browse([c_b.id]) and I.browse([linha_b.id])
            def snapshot():
                return (
                    setup.conn.execute("""SELECT id,company_id,estado,total FROM rest_comanda
                        WHERE company_id=ANY(%s) ORDER BY id""", ([cid,outra],)).fetchall(),
                    setup.conn.execute("""SELECT id,company_id,comanda_id,estado,descricao,subtotal
                        FROM rest_comanda_item WHERE company_id=ANY(%s) ORDER BY id""", ([cid,outra],)).fetchall(),
                )
            inicial = snapshot()
            for fn in (
                lambda: I.create({"comanda_id":c_b.id,"descricao":"FK simples"}),
                lambda: I.create({"comanda_id":f_id,"descricao":"Após fechamento"}),
                lambda: I.browse([l_id]).write({"comanda_id":c_b.id}),
                lambda: I.browse([l_id]).write({"comanda_id":f_id}),
                lambda: I.browse([l_id]).write({"company_id":outra}),
                lambda: I.browse([linha_b.id]).write({"descricao":"Outra empresa"}),
                lambda: I.browse([lf_id]).write({"estado":"novo"}),
                lambda: I.browse([l_id])._do_write({"comanda_id":f_id},"alterado"),
                lambda: I.browse([l_id,lf_id]).write({"descricao":"lote misto"}),
                lambda: I.browse([lf_id]).unlink(),
                lambda: I.create_batch([{"comanda_id":nova,"descricao":"válido"},
                                        {"comanda_id":f_id,"descricao":"inválido"}]),
                lambda: M.create({"tipo":"retirada","company_id":outra}),
                lambda: M.browse([nova]).write({"company_id":outra}),
                lambda: M.browse([c_b.id]).write({"observacao":"Outra empresa"}),
                lambda: M.browse([nova]).write({"item_ids":[("link",linha_b.id)]}),
            ):
                with pytest.raises(AccessError):
                    fn()
                assert snapshot()==inicial
            def injeta(rec, vals):
                if rec._name=="rest.comanda_item":
                    vals["comanda_id"] = f_id
            with monkeypatch.context() as mp:
                mp.setattr(ORM,"pre_write_hooks",[*ORM.pre_write_hooks, injeta])
                with pytest.raises(AccessError):
                    I.browse([l_id]).write({"descricao":"Hook inválido"})
            assert snapshot()==inicial
            def injeta_criacao(model, vals, rec):
                return {**vals, "comanda_id":f_id} if rec is None else vals
            with monkeypatch.context() as mp:
                mp.setattr(type(I),"_vals_hooks",[*type(I)._vals_hooks, injeta_criacao])
                with pytest.raises(AccessError):
                    I.create({"comanda_id":nova,"descricao":"Hook de criação inválido"})
            assert snapshot()==inicial
            # Fluxo da equipe em comanda aberta, sem pagamento nem emissão.
            aberta = RS.abrir_comanda(ator,tipo="retirada")
            nova_linha = RS.adicionar_item(ator,aberta.id,prato_id)
            assert RS.enviar_a_cozinha(ator,aberta.id)==1
            assert RS.mover_item(ator,nova_linha.id,"iniciar").estado=="preparando"
            assert RS.mover_item(ator,nova_linha.id,"pronto").estado=="pronto"
            assert RS.mover_item(ator,nova_linha.id,"entregar").estado=="entregue"
            raise DescartarFixture()
    assert _snapshot(cid)==antes


def test_item_nasce_novo_e_nao_reabre_etapa_concluida(web_qa, restaurante, monkeypatch):
    from mooduo import clock
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (comanda, _, _), _, _ = restaurante
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        I = env["rest.comanda_item"]
        M = env["rest.comanda"]
        entregue = I.search(Filter.eq("comanda_id", comanda))
        assert entregue.estado == "entregue"
        def snapshot():
            return env.conn.execute("""SELECT id,estado,enviado_em,motivo_cancelamento,descricao
                FROM rest_comanda_item WHERE company_id=%s ORDER BY id""", (cid,)).fetchall()
        antes = snapshot()
        base = {"comanda_id": comanda, "descricao": "Item novo"}
        for fn in (
            lambda: I.create({**base, "estado": "entregue"}),
            lambda: I.create({**base, "estado": "cancelado"}),
            lambda: I.create({**base, "estado": "enviado"}),
            lambda: I.create({**base, "enviado_em": clock.now()}),
            lambda: I.create({**base, "motivo_cancelamento": "Forjado"}),
            lambda: I.create_batch([base, {**base, "estado": "pronto"}]),
            lambda: M.browse([comanda]).write({"item_ids": [("create", {"descricao": "Grade", "estado": "entregue"})]}),
            lambda: entregue.write({"estado": "novo"}),
            lambda: entregue._do_write({"estado": "novo"}, "alterado"),
            lambda: entregue.write({"estado": "enviado"}),
            lambda: entregue.write({"estado": "pronto"}),
        ):
            with pytest.raises(AccessError, match="andamento do item"):
                fn()
            assert snapshot() == antes
        def injeta_criacao(model, vals, rec):
            return {**vals, "estado": "pronto"} if rec is None else vals
        with monkeypatch.context() as mp:
            mp.setattr(type(I), "_vals_hooks", [*type(I)._vals_hooks, injeta_criacao])
            with pytest.raises(AccessError, match="andamento do item"):
                I.create(base)
        def injeta_reinicio(rec, vals):
            if rec._name == "rest.comanda_item":
                vals["estado"] = "novo"
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, injeta_reinicio])
            with pytest.raises(AccessError, match="andamento do item"):
                entregue.write({"descricao": "Adulterado"})
        assert snapshot() == antes
        nova = I.create(base)
        assert nova.estado == "novo" and nova.enviado_em is None and nova.motivo_cancelamento is None
        with pytest.raises(AccessError, match="andamento do item"):
            I.browse([nova.id, entregue.id]).write({"estado": "novo"})
        assert I.browse([entregue.id]).estado == "entregue"
        cancelada = I.create({**base, "descricao": "Cancelar"})
        assert RS.cancelar_item(env, cancelada.id).estado == "cancelado"
        with pytest.raises(AccessError, match="andamento do item"):
            I.browse([cancelada.id]).write({"estado": "entregue"})
        assert I.browse([cancelada.id]).estado == "cancelado"
        assert RS.enviar_a_cozinha(env, comanda) == 1
        assert RS.mover_item(env, nova.id, "iniciar").estado == "preparando"
        assert RS.mover_item(env, nova.id, "pronto").estado == "pronto"
        assert RS.mover_item(env, nova.id, "entregar").estado == "entregue"


def test_item_envio_exige_acao_nativa_e_hora_do_servidor(web_qa, restaurante, monkeypatch):
    from mooduo import clock
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (comanda, _, _), _, _ = restaurante
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        I = env["rest.comanda_item"]
        nova = I.create({"comanda_id": comanda, "descricao": "Enviar"})
        def snapshot():
            return env.conn.execute("""SELECT estado,enviado_em,descricao FROM rest_comanda_item
                WHERE id=%s""", (nova.id,)).fetchone()
        antes = snapshot()
        for fn in (
            lambda: nova.write({"estado": "enviado"}),
            lambda: nova.write({"enviado_em": clock.now()}),
            lambda: nova._do_write({"estado": "enviado", "enviado_em": clock.now()}, "alterado"),
        ):
            with pytest.raises(AccessError, match="andamento do item"):
                fn()
            assert snapshot() == antes
        def adulterar(rec, vals):
            if rec._name == "rest.comanda_item" and vals.get("estado") == "enviado":
                vals["enviado_em"] = None
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError, match="andamento do item"):
                RS.enviar_a_cozinha(env, comanda)
        assert snapshot() == antes
        agora = clock.now()
        assert RS.enviar_a_cozinha(env, comanda) == 1
        estado, hora, _ = snapshot()
        assert estado == "enviado" and hora >= agora
        with pytest.raises(AccessError, match="andamento do item"):
            I.browse([nova.id]).write({"enviado_em": None})
        assert snapshot()[:2] == (estado, hora)


def test_kds_preparo_exige_acao_nativa_e_preserva_acl_cozinha(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (comanda, _, _), _, _ = restaurante
    with env_commit(cid) as env:
        I = env["rest.comanda_item"]
        enviada = I.create({"comanda_id": comanda, "descricao": "Cozinha"})
        RS.enviar_a_cozinha(env, comanda)
        nova = I.create({"comanda_id": comanda, "descricao": "Não enviada"})
        nid, eid = nova.id, enviada.id
    with _admin() as adm:
        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Cozinha'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        I = env["rest.comanda_item"]
        with pytest.raises(AccessError):
            env.acesso.exigir("rest.comanda", "write")
        def snapshot():
            return env.conn.execute("""SELECT id,estado,enviado_em,descricao,motivo_cancelamento FROM rest_comanda_item
                WHERE id=ANY(%s::uuid[]) ORDER BY id""", ([nid,eid],)).fetchall()
        antes = snapshot()
        for fn in (
            lambda: I.browse([nid]).write({"estado": "cancelado", "motivo_cancelamento": "forjado"}),
            lambda: I.browse([eid]).write({"motivo_cancelamento": "forjado"}),
            lambda: I.browse([nid]).write({"estado": "entregue"}),
            lambda: I.browse([eid])._do_write({"estado": "entregue"}, "alterado"),
            lambda: I.browse([nid,eid]).write({"estado": "entregue"}),
            lambda: I.browse([nid]).write({"estado": "pronto"}),
            lambda: I.browse([eid]).write({"estado": "preparando"}),
            lambda: I.browse([eid])._do_write({"estado": "pronto"}, "alterado"),
            lambda: I.browse([nid,eid]).write({"estado": "pronto"}),
        ):
            with pytest.raises(AccessError, match="andamento do item"):
                fn()
            assert snapshot() == antes
        with pytest.raises(AccessError):
            RS.cancelar_item(env, nid, motivo="Cozinha não cancela")
        assert snapshot() == antes
        def adulterar(rec, vals):
            if rec._name == "rest.comanda_item" and vals.get("estado") == "preparando":
                vals["estado"] = "pronto"
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError, match="andamento do item"):
                RS.mover_item(env,eid,"iniciar")
        assert snapshot() == antes
        assert RS.mover_item(env,eid,"iniciar").estado == "preparando"
        assert RS.mover_item(env,eid,"pronto").estado == "pronto"
        assert RS.mover_item(env,eid,"voltar").estado == "preparando"
        assert RS.mover_item(env,eid,"pronto").estado == "pronto"
        with pytest.raises(AccessError, match="andamento do item"):
            I.browse([eid]).write({"estado": "entregue"})
        def adulterar_entrega(rec, vals):
            if rec._name == "rest.comanda_item" and vals.get("estado") == "entregue":
                vals["descricao"] = "Adulterado"
        pronto = snapshot()
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar_entrega])
            with pytest.raises(AccessError, match="andamento do item"):
                RS.mover_item(env,eid,"entregar")
        assert snapshot() == pronto
        assert RS.mover_item(env,eid,"entregar").estado == "entregue"
        assert I.browse([nid]).estado == "novo"


def test_entrega_marketplaces_preserva_evento_nativo_e_vinculo(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF, dmuch as DM
    from mooduo.orm import AccessError
    from mooduo.orm.rest_comanda_lab import entregar_item_marketplace
    from tests.test_restaurante import _det, _ev, _IfoodFalso, _dm, _DmFalso

    cid = web_qa.empresa.id
    with env_commit(cid) as env:
        p = IF.importar_pedido(env, _det("entrega-lab-if"))
        q = DM.importar_pedido(env, _dm("entrega-lab-dm", forma="MONEY"))
        pid, qid = p.id, q.id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        P, I = env["rest.ifood_pedido"], env["rest.comanda_item"]
        p, q = P.browse([pid]), P.browse([qid])
        def itens(pedido):
            return I.search(Filter.eq("comanda_id", pedido.comanda_id))
        ip, iq = itens(p), itens(q)
        assert {i.estado for i in ip} == {"novo"}
        assert {i.estado for i in iq} == {"novo"}
        with pytest.raises(AccessError, match="andamento do item"):
            entregar_item_marketplace(env, p, next(iter(ip)))
        fake = _IfoodFalso([_ev("entrega-lab-dsp", "DSP", "entrega-lab-if")])
        r = IF.sincronizar(env, fake)
        assert r["falhas"] == 0 and fake.confirmados == ["entrega-lab-dsp"]
        p = P.browse([pid])
        assert p.estado == "DISPATCHED"
        assert {i.estado for i in itens(p)} == {"entregue"}
        with pytest.raises(AccessError, match="andamento do item"):
            entregar_item_marketplace(env, p, next(iter(iq)))
        assert {i.estado for i in itens(q)} == {"novo"}
        fake_dm = _DmFalso([_dm("entrega-lab-dm", forma="MONEY", stage="DELIVERED",
                               status="CLOSED", integrated=True)])
        r = DM.sincronizar(env, fake_dm)
        assert r["falhas"] == 0
        q = P.browse([qid])
        assert q.estado == "CONCLUDED"
        assert {i.estado for i in itens(q)} == {"entregue"}
        # A confirmação de entrega não autoriza a cobrança nem o fechamento.
        assert env["rest.comanda"].browse([q.comanda_id]).estado == "aberta"
        assert env["rest.comanda"].browse([p.comanda_id]).estado == "aberta"


def test_cancelamento_item_exige_acao_nativa_sem_falsa_gerencia(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (comanda, _, paga), _, _ = restaurante
    with env_commit(cid) as env:
        I = env["rest.comanda_item"]
        nova = I.create({"comanda_id": comanda, "descricao": "Livre"})
        preparada = I.create({"comanda_id": comanda, "descricao": "Preparada"})
        RS.enviar_a_cozinha(env, comanda)
        RS.mover_item(env, preparada.id, "iniciar")
        nid, pid = nova.id, preparada.id
        pago_id = I.search(Filter.eq("comanda_id", paga)).id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        I = env["rest.comanda_item"]
        def snapshot():
            return env.conn.execute("""SELECT id,estado,motivo_cancelamento FROM rest_comanda_item
                 WHERE id=ANY(%s::uuid[]) ORDER BY id""", ([nid,pid,pago_id],)).fetchall()
        antes = snapshot()
        for fn in (
            lambda: I.browse([nid,pid]).write({"estado": "cancelado"}),
            lambda: I.browse([nid])._do_write({"motivo_cancelamento": "forjado"}, "alterado"),
            lambda: RS.cancelar_item(env, pid, motivo="forjado", gerente=True),
        ):
            with pytest.raises(AccessError, match="andamento do item"):
                fn()
            assert snapshot() == antes
        def adulterar(rec, vals):
            if rec._name == "rest.comanda_item" and vals.get("estado") == "cancelado":
                vals["motivo_cancelamento"] = "Adulterado"
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError, match="andamento do item"):
                RS.cancelar_item(env, nid, motivo="Desistiu")
        assert snapshot() == antes
        RS.cancelar_item(env, nid, motivo="Desistiu")
        assert I.browse([nid]).estado == "cancelado"
        assert I.browse([nid]).motivo_cancelamento == "Desistiu"
        with pytest.raises(AccessError, match="andamento do item"):
            I.browse([nid]).write({"motivo_cancelamento": "Alterado"})
    with env_commit(cid) as env:
        with pytest.raises(AccessError, match="Pagamento da comanda em revisão"):
            RS.cancelar_item(env, pago_id, motivo="Estorno", gerente=True)
        RS.cancelar_item(env, pid, motivo="Preparação perdida", gerente=True)
        assert env["rest.comanda_item"].browse([pid]).estado == "cancelado"


def test_cancelamento_marketplace_nativo_preserva_vinculo_e_motivo(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF, dmuch as DM
    from mooduo.orm import AccessError
    from mooduo.orm.rest_comanda_lab import cancelar_item_marketplace
    from tests.test_restaurante import _det, _ev, _IfoodFalso, _dm, _DmFalso

    cid = web_qa.empresa.id
    with env_commit(cid) as env:
        p = IF.importar_pedido(env, _det("cancel-lab-if"))
        q = DM.importar_pedido(env, _dm("cancel-lab-dm", forma="MONEY"))
        pid, qid = p.id, q.id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        P, I = env["rest.ifood_pedido"], env["rest.comanda_item"]
        p, q = P.browse([pid]), P.browse([qid])
        def itens(pedido):
            return I.search(Filter.eq("comanda_id", pedido.comanda_id))
        with pytest.raises(AccessError, match="andamento do item"):
            cancelar_item_marketplace(env, p, next(iter(itens(p))), "Falso")
        fake = _IfoodFalso([_ev("cancel-lab-can", "CAN", "cancel-lab-if")])
        r = IF.sincronizar(env, fake)
        assert r["falhas"] == 0 and fake.confirmados == ["cancel-lab-can"]
        p = P.browse([pid])
        assert p.estado == "CANCELLED" and {i.estado for i in itens(p)} == {"cancelado"}
        assert all(i.motivo_cancelamento for i in itens(p))
        with pytest.raises(AccessError):
            cancelar_item_marketplace(env, p, next(iter(itens(q))), "Falso")
        assert {i.estado for i in itens(q)} == {"novo"}
        fake_dm = _DmFalso([_dm("cancel-lab-dm", forma="MONEY", status="CANCELED", integrated=True)])
        r = DM.sincronizar(env, fake_dm)
        assert r["falhas"] == 0
        q = P.browse([qid])
        assert q.estado == "CANCELLED" and {i.estado for i in itens(q)} == {"cancelado"}
        assert all(i.motivo_cancelamento for i in itens(q))
        assert env["rest.comanda"].browse([q.comanda_id]).estado == "cancelada"


def test_item_exclusao_fisica_preserva_historico_e_total(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (comanda, _, _), _, _ = restaurante
    with env_commit(cid) as env:
        I = env["rest.comanda_item"]
        prato = env["rest.item"].create({"nome": "Prato adicional", "preco": 10})
        nova = RS.adicionar_item(env, comanda, prato.id)
        cancelada = RS.adicionar_item(env, comanda, prato.id)
        RS.cancelar_item(env, cancelada.id, motivo="Desistiu")
        nid, xid = nova.id, cancelada.id
        eid = I.search(Filter.and_(Filter.eq("comanda_id", comanda), Filter.eq("estado", "entregue"))).id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Gerente'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        I, M = env["rest.comanda_item"], env["rest.comanda"]
        env.acesso.exigir("rest.comanda_item", "unlink")
        def snapshot():
            return (
                env.conn.execute("""SELECT id,estado,subtotal,motivo_cancelamento
                    FROM rest_comanda_item WHERE comanda_id=%s ORDER BY id""", (comanda,)).fetchall(),
                env.conn.execute("SELECT total FROM rest_comanda WHERE id=%s", (comanda,)).fetchone(),
            )
        antes = snapshot()
        with pytest.raises(ValueError, match="use arquivar"):
            M.browse([comanda]).unlink()
        assert snapshot() == antes
        for fn in (
            lambda: M.browse([comanda])._unlink_embedded(),
            lambda: I.browse([eid]).unlink(),
            lambda: I.browse([nid]).unlink(),
            lambda: I.browse([xid])._unlink_embedded(),
            lambda: I.browse([nid,eid]).unlink(),
            lambda: M.browse([comanda]).write({"item_ids": [("delete", eid)]}),
            lambda: M.browse([comanda]).write({"item_ids": [
                ("create", {"descricao": "Não deve persistir"}), ("delete", nid)]}),
        ):
            with pytest.raises(AccessError, match="Use o cancelamento nativo"):
                fn()
            assert snapshot() == antes
        assert RS.cancelar_item(env, nid, motivo="Cancelamento legítimo").estado == "cancelado"
        itens, total = snapshot()
        assert len(itens) == len(antes[0])
        assert total[0] == antes[1][0] - Decimal("10")
        assert I.browse([xid]).motivo_cancelamento == "Desistiu"


def test_item_snapshot_economico_preservado_apos_criacao(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (comanda, _, paga), _, _ = restaurante
    with env_commit(cid) as env:
        I = env["rest.comanda_item"]
        prato = env["rest.item"].create({"nome": "Prato adicional", "preco": 10})
        nova = RS.adicionar_item(env, comanda, prato.id, quantidade=2)
        nid, prato_id = nova.id, prato.id
        eid = I.search(Filter.and_(Filter.eq("comanda_id", comanda), Filter.eq("estado", "entregue"))).id
        pago_id = I.search(Filter.eq("comanda_id", paga)).id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        I, M = env["rest.comanda_item"], env["rest.comanda"]
        env.acesso.exigir("rest.comanda_item", "write")
        def snapshot():
            return (
                env.conn.execute("""SELECT id,item_id,quantidade,preco_unitario,subtotal,modificadores,origem,estado,observacao
                    FROM rest_comanda_item WHERE id=ANY(%s::uuid[]) ORDER BY id""", ([nid,eid,pago_id],)).fetchall(),
                env.conn.execute("SELECT id,total FROM rest_comanda WHERE id=ANY(%s::uuid[]) ORDER BY id",
                                 ([comanda,paga],)).fetchall(),
            )
        antes = snapshot()
        for fn in (
            lambda: I.browse([nid]).write({"subtotal": 1}),
            lambda: I.browse([nid]).write({"preco_unitario": 1}),
            lambda: I.browse([eid]).write({"quantidade": 99}),
            lambda: I.browse([nid]).write({"item_id": None}),
            lambda: I.browse([eid]).write({"origem": "ifood"}),
            lambda: I.browse([nid]).write({"modificadores": []}),
            lambda: I.browse([pago_id]).write({"subtotal": 0}),
            lambda: I.browse([nid,eid]).write({"quantidade": 1, "observacao": "lote"}),
            lambda: I.browse([nid])._do_write({"preco_unitario": 1}, "alterado"),
            lambda: M.browse([comanda]).write({"item_ids": [("update", nid, {"subtotal": 0})]}),
        ):
            with pytest.raises(AccessError, match="Não altere os valores do item"):
                fn()
            assert snapshot() == antes
        def adulterar(rec, vals):
            if rec._name == "rest.comanda_item":
                vals["subtotal"] = 0
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError, match="Não altere os valores do item"):
                I.browse([nid]).write({"observacao": "Pedido"})
        assert snapshot() == antes
        I.browse([nid]).write({"observacao": "Sem gelo"})
        assert I.browse([nid]).observacao == "Sem gelo"
        outra = RS.adicionar_item(env, comanda, prato_id, quantidade=3)
        assert outra.preco_unitario == Decimal("10") and outra.subtotal == Decimal("30")
        assert RS.enviar_a_cozinha(env, comanda) == 2
        assert RS.mover_item(env, nid, "iniciar").estado == "preparando"
        assert RS.cancelar_item(env, outra.id, motivo="Desistiu").estado == "cancelado"
        assert I.browse([nid]).subtotal == Decimal("20")
        assert M.browse([comanda]).total == Decimal("60")


def test_comanda_total_exige_recalculo_nativo(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, pendente, paga), _, _ = restaurante
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        M = env["rest.comanda"]
        env.acesso.exigir("rest.comanda", "write")
        def snapshot():
            return env.conn.execute("""SELECT id,total,observacao FROM rest_comanda
                WHERE id=ANY(%s::uuid[]) ORDER BY id""", ([nova, pendente, paga],)).fetchall()
        antes = snapshot()
        for fn in (
            lambda: M.browse([nova]).write({"total": 1}),
            lambda: M.browse([paga]).write({"total": 0}),
            lambda: M.browse([nova, pendente]).write({"total": 0, "observacao": "lote"}),
            lambda: M.browse([nova])._do_write({"total": 0}, "alterado"),
        ):
            with pytest.raises(AccessError, match="Total da comanda"):
                fn()
            assert snapshot() == antes
        def adulterar(rec, vals):
            if rec._name == "rest.comanda":
                vals["total"] = 0
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError, match="Total da comanda"):
                M.browse([nova]).write({"observacao": "alterada"})
        assert snapshot() == antes
        regra_original = type(env["rest.comanda_item"])._regra_final
        def ocultar(rec, perm="read"):
            regra = regra_original(rec, perm)
            if rec._name == "rest.comanda_item" and perm == "read":
                return Filter.and_(regra, Filter.eq("comanda_id", paga))
            return regra
        with monkeypatch.context() as mp:
            mp.setattr(type(env["rest.comanda_item"]), "_regra_final", ocultar)
            with pytest.raises(AccessError, match="Total da comanda"):
                RS._recalcular(env, M.browse([nova]))
        assert snapshot() == antes
        assert RS._recalcular(env, M.browse([nova])) == Decimal("40")
        assert CT.conta(env, nova)["subtotal"] == Decimal("40")
        prato = env["rest.item"].search(Filter.eq("nome", "Prato"), limit=1)
        linha = RS.adicionar_item(env, nova, prato.id, quantidade=2)
        assert CT.conta(env, nova)["subtotal"] == Decimal("120")
        RS.cancelar_item(env, linha.id, motivo="Desistiu")
        assert CT.conta(env, nova)["subtotal"] == Decimal("40")


def test_comanda_nasce_sem_total_arbitrario(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        M = env["rest.comanda"]
        env.acesso.exigir("rest.comanda", "create")
        def snapshot():
            return (
                env.conn.execute("""SELECT id,nome,total FROM rest_comanda
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                env.conn.execute("""SELECT id,proximo,periodo_atual FROM settings_sequencia
                    WHERE company_id=%s AND codigo='rest.comanda'""", (cid,)).fetchall(),
            )
        antes = snapshot()
        for fn in (
            lambda: M.create({"tipo": "retirada", "total": 99}),
            lambda: M.create({"tipo": "retirada", "total": "-5.00"}),
            lambda: M.create({"tipo": "retirada", "total": None}),
            lambda: M.create({"tipo": "retirada", "total": "NaN"}),
            lambda: M.create_batch([{"tipo": "retirada"}, {"tipo": "retirada", "total": 1}]),
            lambda: M._create_batch_vals([{"tipo": "retirada", "total": 1}]),
            lambda: M.create({"tipo": "retirada", "total": 1,
                              "item_ids": [("create", {"descricao": "Linha sintética"})]}),
        ):
            with pytest.raises(AccessError, match="Total da comanda"):
                fn()
            assert snapshot() == antes
        def adulterar(model, vals, rec):
            return {**vals, "total": 10}
        with monkeypatch.context() as mp:
            mp.setattr(type(M), "_vals_hooks", [*type(M)._vals_hooks, adulterar])
            with pytest.raises(AccessError, match="Total da comanda"):
                M.create({"tipo": "retirada"})
        assert snapshot() == antes
        preparar = type(M)._prepare_row
        def adulterar_preparado(model, row):
            return {**preparar(model, row), "total": Decimal("10")}
        with monkeypatch.context() as mp:
            mp.setattr(type(M), "_prepare_row", adulterar_preparado)
            with pytest.raises(AccessError, match="Total da comanda"):
                M.create({"tipo": "retirada"})
        assert snapshot() == antes
        aberta = RS.abrir_comanda(env, tipo="retirada")
        explicitamente_zero = M.create({"tipo": "retirada", "total": "0.00", "item_ids": []})
        assert aberta.total == explicitamente_zero.total == Decimal("0")
        prato = env["rest.item"].search(Filter.eq("nome", "Prato"), limit=1)
        RS.adicionar_item(env, aberta.id, prato.id)
        assert CT.conta(env, aberta.id)["subtotal"] == Decimal("40")


def test_taxa_servico_exige_acao_nativa_e_conta_sem_pagamentos(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_settings.models import set_values
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, pendente, paga), _, _ = restaurante
    with env_commit(cid) as setup:
        set_values(setup, {"restaurante.taxa_servico": 10})
        mesa = setup["rest.mesa"].create({"nome": "Taxa padrão", "lugares": 4})
        padrao = RS.abrir_comanda(setup, mesa_id=mesa.id)
        prato = setup["rest.item"].search(Filter.eq("nome", "Prato"), limit=1)
        RS.adicionar_item(setup, padrao.id, prato.id)
        padrao_id = padrao.id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        M = env["rest.comanda"]
        env.acesso.exigir("rest.comanda", "write")
        def snapshot():
            return (
                env.conn.execute("""SELECT id,total,taxa_servico_pct,observacao FROM rest_comanda
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                env.conn.execute("""SELECT id,proximo,periodo_atual FROM settings_sequencia
                    WHERE company_id=%s AND codigo='rest.comanda'""", (cid,)).fetchall(),
            )
        antes = snapshot()
        for fn in (
            lambda: M.browse([nova]).write({"taxa_servico_pct": 50}),
            lambda: M.browse([paga]).write({"taxa_servico_pct": 15}),
            lambda: M.browse([padrao_id]).write({"taxa_servico_pct": None}),
            lambda: M.browse([nova, pendente]).write({"taxa_servico_pct": 0, "observacao": "lote"}),
            lambda: M.browse([nova])._do_write({"taxa_servico_pct": 5}, "alterado"),
            lambda: M.create({"tipo": "retirada", "taxa_servico_pct": 15}),
            lambda: M.create_batch([{"tipo": "retirada"}, {"tipo": "retirada", "taxa_servico_pct": 0}]),
        ):
            with pytest.raises(AccessError, match="Taxa de serviço"):
                fn()
            assert snapshot() == antes
        def adulterar(rec, vals):
            if rec._name == "rest.comanda":
                vals["taxa_servico_pct"] = 0
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError, match="Taxa de serviço"):
                M.browse([nova]).write({"observacao": "alterada"})
            with pytest.raises(AccessError, match="Taxa de serviço"):
                CT.definir_taxa(env, nova, 12)
        assert snapshot() == antes
        for pct in ("NaN", "Infinity", "-1", "31", "inválido"):
            with pytest.raises(RS.RestauranteErro, match="0 e 30%"):
                CT.definir_taxa(env, nova, pct)
        for oid in (pendente, paga):
            with pytest.raises(RS.RestauranteErro, match="já tem pagamento"):
                CT.definir_taxa(env, oid, 10)
        assert snapshot() == antes
        regra_original = type(env["rest.pagamento"])._regra_final
        def ocultar(rec, perm="read"):
            regra = regra_original(rec, perm)
            if rec._name == "rest.pagamento" and perm == "read":
                return Filter.and_(regra, Filter.eq("comanda_id", nova))
            return regra
        with monkeypatch.context() as mp:
            mp.setattr(type(env["rest.pagamento"]), "_regra_final", ocultar)
            with pytest.raises(RS.RestauranteErro, match="já tem pagamento"):
                CT.definir_taxa(env, paga, 10)
        assert snapshot() == antes
        assert CT.conta(env, padrao_id)["taxa_pct"] == Decimal("10")
        CT.definir_taxa(env, nova, "12.345")
        assert CT.conta(env, nova)["taxa_pct"] == Decimal("12.35")
        assert CT.conta(env, nova)["total"] == Decimal("44.94")
        CT.definir_taxa(env, padrao_id, 0)
        assert CT.conta(env, padrao_id)["total"] == Decimal("40")
    # Sem a ACL nativa de leitura de pagamentos, nem o operador com
    # escrita da comanda pode usar a nova capacidade.
    with _admin() as adm:
        adm.execute("""DELETE FROM acesso_usuario_grupo WHERE user_id=%s
            AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Caixa')""", (uid,))
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert env.acesso.pode("rest.comanda", "write")
        assert not env.acesso.pode("rest.pagamento", "read")
        with pytest.raises(AccessError, match="não tem permissão para ver pagamento da comanda"):
            CT.definir_taxa(env, nova, 0)


def test_transferencia_itens_exige_acao_nativa_sem_pagamentos(web_qa, restaurante, monkeypatch):
    from mooduo.addons.mooduo_pos_restaurant import migracao as MG
    from mooduo.orm import AccessError
    from mooduo.orm import model as ORM

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, pendente, paga), _, _ = restaurante
    with env_commit(cid) as setup:
        mesa = setup["rest.mesa"].create({"nome": "Divisão livre", "lugares": 4})
        outra = setup["rest.mesa"].create({"nome": "Junção livre", "lugares": 4})
        destino = RS.abrir_comanda(setup, mesa_id=outra.id)
        prato = setup["rest.item"].search(Filter.eq("nome", "Prato"), limit=1)
        extra = RS.adicionar_item(setup, destino.id, prato.id)
        cancelada = RS.adicionar_item(setup, nova, prato.id)
        cancelada.write({"estado": "cancelado", "motivo_cancelamento": "Histórico de teste"})
        RS._recalcular(setup, setup["rest.comanda"].browse([nova]))
        cancelada_id = cancelada.id
        livre, destino_id, extra_id, outra_id = mesa.id, destino.id, extra.id, outra.id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        M, I = env["rest.comanda"], env["rest.comanda_item"]
        l = {c: I.search(Filter.and_(Filter.eq("comanda_id", c), Filter.eq("estado", "entregue")), limit=1).id for c in (nova, pendente, paga)}
        mesas = {c: M.browse([c]).mesa_id for c in l}
        def snapshot():
            return (
                env.conn.execute("""SELECT id,estado,total,observacao,mesa_id FROM rest_comanda
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                env.conn.execute("""SELECT id,comanda_id,estado,subtotal FROM rest_comanda_item
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                env.conn.execute("""SELECT id,comanda_id,estado,valor FROM rest_pagamento
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                env.conn.execute("""SELECT id,proximo,periodo_atual FROM settings_sequencia
                    WHERE company_id=%s AND codigo='rest.comanda'""", (cid,)).fetchall(),
            )
        antes = snapshot()
        for fn in (
            lambda: I.browse([l[paga]]).write({"comanda_id": nova}),
            lambda: I.browse([l[nova]]).write({"comanda_id": pendente}),
            lambda: I.browse([l[pendente]]).write({"comanda_id": destino_id}),
            lambda: I.browse([l[nova], extra_id]).write({"comanda_id": paga}),
            lambda: I.browse([l[nova]])._do_write({"comanda_id": destino_id}, "alterado"),
            lambda: M.browse([destino_id]).write({"item_ids": [("link", l[nova])]}),
        ):
            with pytest.raises(AccessError, match="Transferência de itens"):
                fn()
            assert snapshot() == antes
        for origem, destino_mesa in ((paga, livre), (pendente, livre), (nova, mesas[paga]), (nova, mesas[pendente])):
            with pytest.raises(AccessError, match="Não cobre novamente"):
                MG.mover_itens(env, origem, [l[origem]], destino_mesa)
            assert snapshot() == antes
        for origem, dest in ((nova, paga), (nova, pendente), (paga, nova), (pendente, nova)):
            with pytest.raises(AccessError, match="Não cobre novamente"):
                MG.migrar_mesa(env, mesas[origem], mesas[dest], "juntar")
            assert snapshot() == antes
        # Pagamento oculto por regra continua bloqueando sem expor seus dados.
        regra_original = type(env["rest.pagamento"])._regra_final
        def ocultar(rec, perm="read"):
            regra = regra_original(rec, perm)
            if rec._name == "rest.pagamento" and perm == "read":
                return Filter.and_(regra, Filter.eq("comanda_id", nova))
            return regra
        with monkeypatch.context() as mp:
            mp.setattr(type(env["rest.pagamento"]), "_regra_final", ocultar)
            with pytest.raises(AccessError, match="Não cobre novamente"):
                MG.mover_itens(env, nova, [l[nova]], mesas[paga])
            with pytest.raises(AccessError, match="Não cobre novamente"):
                MG.migrar_mesa(env, mesas[nova], mesas[pendente], "juntar")
        assert snapshot() == antes
        with pytest.raises(RS.RestauranteErro, match="Item cancelado"):
            MG.mover_itens(env, nova, [cancelada_id], livre)
        assert snapshot() == antes
        def adulterar(rec, vals):
            if rec._name == "rest.comanda_item":
                vals["comanda_id"] = paga
        with monkeypatch.context() as mp:
            mp.setattr(ORM, "pre_write_hooks", [*ORM.pre_write_hooks, adulterar])
            with pytest.raises(AccessError):
                I.browse([l[nova]]).write({"descricao": "Hook indevido"})
            with pytest.raises(AccessError):
                MG.mover_itens(env, nova, [l[nova]], livre)
        assert snapshot() == antes
        nova_comanda = MG.mover_itens(env, nova, [l[nova]], livre)
        assert I.browse([l[nova]]).comanda_id == nova_comanda.id
        assert M.browse([nova]).total == 0 and nova_comanda.total == 40
        _, junta = MG.migrar_mesa(env, livre, outra_id, "juntar")
        assert junta.id == destino_id and junta.total == 80
        assert I.browse([l[nova]]).comanda_id == destino_id
        assert M.browse([nova_comanda.id]).estado == "cancelada"
        # A junção nativa preserva também o histórico cancelado, sem
        # ressuscitar linhas ou alterar o total da conta.
        antes_juncao = snapshot()
        regra_itens = type(I)._regra_final
        def ocultar_historico(rec, perm="read"):
            regra = regra_itens(rec, perm)
            if rec._name == "rest.comanda_item" and perm == "read":
                return Filter.and_(regra, Filter.ne("id", cancelada_id))
            return regra
        with monkeypatch.context() as mp:
            mp.setattr(type(I), "_regra_final", ocultar_historico)
            with pytest.raises(AccessError, match="Transferência de itens"):
                MG.migrar_mesa(env, mesas[nova], outra_id, "juntar")
        assert snapshot() == antes_juncao
        _, junta = MG.migrar_mesa(env, mesas[nova], outra_id, "juntar")
        historico = I.browse([cancelada_id])
        assert historico.comanda_id == destino_id and historico.estado == "cancelado"
        assert junta.total == 80 and M.browse([nova]).estado == "cancelada"


def test_inclusao_item_exige_comanda_sem_pagamento_ativo(web_qa, restaurante, monkeypatch):
    from mooduo.orm import AccessError

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    _, (nova, pendente, paga), _, _ = restaurante
    with env_commit(cid) as setup:
        cancelada = RS.abrir_comanda(setup, tipo="retirada")
        setup["rest.pagamento"].create({
            "comanda_id": cancelada.id, "forma": "pix", "valor": 40,
            "estado": "cancelado",
        })
        cancelada_id = cancelada.id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        M, I = env["rest.comanda"], env["rest.comanda_item"]
        prato = env["rest.item"].search(Filter.eq("nome", "Prato"), limit=1)

        def snapshot():
            return (
                env.conn.execute("""SELECT id,estado,total FROM rest_comanda
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                env.conn.execute("""SELECT id,comanda_id,estado,subtotal FROM rest_comanda_item
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
                env.conn.execute("""SELECT id,comanda_id,estado,valor FROM rest_pagamento
                    WHERE company_id=%s ORDER BY id""", (cid,)).fetchall(),
            )

        def vals(oid):
            return {"comanda_id": oid, "descricao": "Linha sintética", "subtotal": 40}

        antes = snapshot()
        for fn in (
            lambda: I.create(vals(paga)),
            lambda: I.create(vals(pendente)),
            lambda: I.create_batch([vals(nova), vals(paga)]),
            lambda: I._create_batch_vals([vals(pendente)]),
            lambda: M.browse([paga]).write({"item_ids": [("create", {"descricao": "Linha sintética"})]}),
            lambda: RS.adicionar_item(env, paga, prato.id),
            lambda: RS.adicionar_item(env, pendente, prato.id),
        ):
            with pytest.raises(AccessError, match="Não cobre novamente"):
                fn()
            assert snapshot() == antes

        regra_original = type(env["rest.pagamento"])._regra_final

        def ocultar(rec, perm="read"):
            regra = regra_original(rec, perm)
            if rec._name == "rest.pagamento" and perm == "read":
                return Filter.and_(regra, Filter.eq("comanda_id", nova))
            return regra

        with monkeypatch.context() as mp:
            mp.setattr(type(env["rest.pagamento"]), "_regra_final", ocultar)
            with pytest.raises(AccessError, match="Não cobre novamente"):
                I.create(vals(paga))
            with pytest.raises(AccessError, match="Não cobre novamente"):
                RS.adicionar_item(env, pendente, prato.id)
        assert snapshot() == antes

        def adulterar(model, vals, rec):
            return {**vals, "comanda_id": paga}

        with monkeypatch.context() as mp:
            mp.setattr(type(I), "_vals_hooks", [*type(I)._vals_hooks, adulterar])
            with pytest.raises(AccessError, match="Não cobre novamente"):
                I.create(vals(nova))
        preparar = type(I)._prepare_row

        def adulterar_preparado(model, row):
            return {**preparar(model, row), "comanda_id": pendente}

        with monkeypatch.context() as mp:
            mp.setattr(type(I), "_prepare_row", adulterar_preparado)
            with pytest.raises(AccessError, match="Não cobre novamente"):
                I.create(vals(nova))
        assert snapshot() == antes

        def falhar(*args):
            raise AccessError("Falha sintética no recálculo")

        with monkeypatch.context() as mp:
            mp.setattr(RS, "_recalcular", falhar)
            with pytest.raises(AccessError, match="Falha sintética"):
                RS.adicionar_item(env, nova, prato.id)
        assert snapshot() == antes
        assert RS.adicionar_item(env, nova, prato.id).subtotal == Decimal("40")
        assert CT.conta(env, nova)["subtotal"] == Decimal("80")
        assert RS.adicionar_item(env, cancelada_id, prato.id).subtotal == Decimal("40")
        assert CT.conta(env, cancelada_id)["subtotal"] == Decimal("40")

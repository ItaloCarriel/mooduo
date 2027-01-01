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
            "pagamentos": adm.execute("""SELECT id,estado,valor FROM rest_pagamento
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

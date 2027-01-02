"""Bugs vistos na demonstração de 18/12/2026 (Lanchonete Show Coxinha):

1. Pix na comanda falhava com o erro genérico ("Não foi possível salvar. Código ...") e a
   seleção voltava para Dinheiro.
2. "Abrir uma" em Balcão e delivery abria Nova comanda em Salão, sem poder trocar o tipo
   nem escolher mesa (os dois campos eram somente leitura no formulário).
3. "Finalizar e fechar" do modal dependia do confirm() nativo do navegador, que pode ser
   dispensado sem o operador ver (e aí nada acontece, sem mensagem).
"""

from __future__ import annotations

import datetime as dt
import io
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_pos_restaurant import conta as CT
from mooduo.addons.mooduo_pos_restaurant import gateways as GW
from mooduo.addons.mooduo_pos_restaurant import servico as R
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        yield c


def _empresa_admin():
    with db.init_pool().connection() as conn:
        return conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]


def _comanda_de_50(env, nome):
    item = env["rest.item"].create({"nome": f"Coxinha {nome}", "preco": "25"})
    cmd = R.abrir_comanda(env, tipo="retirada", cliente_nome=nome)
    R.adicionar_item(env, cmd.id, item.id, quantidade=2)
    return cmd


# ------------------------------------------------------------------ bug 1: Pix
def test_pix_com_gateway_sem_token_ou_email_da_erro_claro(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        cmd = _comanda_de_50(env, "Pix sem token")
        pix = CT.registrar_pagamento(env, cmd.id, "pix", "10", gateway=GW.Mock(), client_request_id="bug-pix-1")
        # gateway escolhido, mas sem token/e-mail: é o estado da base de demonstração
        set_values(env, {"restaurante.pix_gateway": "mercadopago"})
        with pytest.raises(R.RestauranteErro, match="token do Mercado Pago"):
            CT.registrar_pagamento(env, cmd.id, "pix", "10")
        with pytest.raises(R.RestauranteErro, match="token do Mercado Pago"):
            CT.confirmar_pix(env, pix.id)
        set_values(env, {"restaurante.pix_token": "TOKEN-DE-TESTE"})
        with pytest.raises(R.RestauranteErro, match="e-mail do pagador"):
            CT.registrar_pagamento(env, cmd.id, "pix", "10")
        assert CT.conta(env, cmd.id)["pago"] == D("0")          # nada foi registrado pela metade


def test_mercado_pago_com_resposta_invalida_vira_erro_do_gateway():
    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    for corpo in (b"<html>fora do ar</html>", b"[1, 2]"):
        mp = GW.MercadoPago("T", "loja@exemplo.com", abrir=lambda req, timeout, c=corpo: Resp(c))
        with pytest.raises(GW.GatewayErro, match="resposta inválida"):
            mp.criar(D("10"), "Comanda C1", "ref-invalida")
        with pytest.raises(GW.GatewayErro, match="resposta inválida"):
            mp.pago("123")


def test_modal_mantem_pix_escolhido_e_mostra_o_motivo_quando_o_pix_falha(web):
    from mooduo.addons.mooduo_settings.models import set_values

    cid = _empresa_admin()
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        cmd = _comanda_de_50(env, f"Modal Pix {suf}")
        rid = cmd.id
        # O modal usa o catálogo ativo quando há formas cadastradas. O gateway
        # sozinho não habilita Pix nesse catálogo; prepare as duas opções
        # explicitamente, sem depender dos outros testes do shard.
        formas = env["pgto.forma"].create_batch([
            {"nome": f"000 Dinheiro modal {suf}", "tipo": "dinheiro", "ativo": True},
            {"nome": f"000 Pix modal {suf}", "tipo": "pix", "ativo": True},
        ])
        ids_formas = formas.ids
        set_values(env, {"restaurante.pix_gateway": "mercadopago", "restaurante.pix_token": "",
                         "restaurante.pix_email": ""})
    try:
        inicial = web.get(f"/restaurante/mapa/comanda/{rid}/fechar")
        assert inicial.status_code == 200
        assert 'value="dinheiro" checked' in inicial.text
        assert 'value="pix"' in inicial.text
        r = web.post(f"/restaurante/mapa/comanda/{rid}/pagar",
                     data={"forma": "pix", "valor": "50,00", "chave": f"bug-pix-{suf}"}).text
        assert "Informe o token do Mercado Pago" in r
        assert "Não foi possível salvar" not in r
        assert 'value="pix" checked' in r                        # a seleção não volta para Dinheiro
        assert 'value="dinheiro" checked' not in r
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            assert CT.conta(env, rid)["pago"] == D("0")
            assert not CT._pagamentos(env, rid)
    finally:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            env["pgto.forma"].browse(ids_formas).write({"ativo": False})
            set_values(env, {"restaurante.pix_gateway": "nenhum"})


# ------------------------------------------------------------------ bug 2: balcão
def test_abrir_uma_do_balcao_abre_nova_comanda_em_retirada(web):
    mapa = web.get("/restaurante/mapa").text
    if "Nenhuma comanda de balcão ou delivery aberta" in mapa:   # o atalho só aparece sem comandas soltas
        assert '/restaurante/novo?tipo=retirada' in mapa
    form = web.get("/restaurante/novo?tipo=retirada").text
    assert 'value="retirada" selected' in form or 'value="retirada"selected' in form
    suf = dt.datetime.now().strftime("%H%M%S%f")
    r = web.post("/restaurante", data={"tipo": "retirada", "cliente_nome": f"Balcão {suf}"},
                 follow_redirects=False)
    assert r.status_code == 303, r.text[:500]
    rid = r.headers["location"].rstrip("/").rsplit("/", 1)[-1]
    with db.pooled_env(user_id=None, company_id=_empresa_admin(), company_ids=[_empresa_admin()]) as env:
        cmd = env["rest.comanda"].browse([rid])
        assert cmd and cmd.tipo == "retirada" and cmd.mesa_id is None


def test_nova_comanda_de_salao_escolhe_a_mesa_no_formulario(web):
    cid = _empresa_admin()
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        mesa = env["rest.mesa"].create({"nome": f"MB{suf}", "lugares": 4})
        mesa_id = str(mesa.id)
    r = web.post("/restaurante", data={"tipo": "salao", "mesa_id": mesa_id, "cliente_nome": f"Salão {suf}"},
                 follow_redirects=False)
    assert r.status_code == 303, r.text[:500]
    rid = r.headers["location"].rstrip("/").rsplit("/", 1)[-1]
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        cmd = env["rest.comanda"].browse([rid])
        assert cmd and cmd.tipo == "salao" and str(cmd.mesa_id) == mesa_id


def test_tipo_da_comanda_aberta_nao_muda_e_mesa_so_pelo_mover(make_env):
    from mooduo.addons.mooduo_pos_restaurant import migracao as MG

    with make_env("A") as env:
        mesa = env["rest.mesa"].create({"nome": "M-bug2", "lugares": 4})
        cmd = R.abrir_comanda(env, mesa_id=mesa.id)
        with pytest.raises(R.RestauranteErro, match="não muda"):
            env["rest.comanda"].browse([cmd.id]).write({"tipo": "retirada", "mesa_id": None})
        with pytest.raises(R.RestauranteErro, match="precisa de uma mesa"):
            env["rest.comanda"].browse([cmd.id]).write({"mesa_id": None})
        livre = env["rest.mesa"].create({"nome": "M-bug2c", "lugares": 2})
        modo, movida = MG.migrar_mesa(env, mesa.id, livre.id)    # o caminho legítimo continua funcionando
        assert modo == "mover" and movida.mesa_id == livre.id


# ------------------------------------------------------------------ bug 3: finalizar
def test_finalizar_do_modal_confirma_na_propria_tela_sem_confirm_nativo(web):
    cid = _empresa_admin()
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        cmd = _comanda_de_50(env, f"Finalizar {suf}")
        rid = cmd.id
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", rid), limit=10):
            i.write({"estado": "entregue"})
        CT.registrar_pagamento(env, rid, "dinheiro", "50", client_request_id=f"bug-fin-{suf}")
    modal = web.get(f"/restaurante/mapa/comanda/{rid}/fechar").text
    assert "Finalizar e fechar" in modal and "data-confirmar-finalizar" in modal
    assert "window.confirm" not in web.get("/static/restaurante_mapa.js").text


# ------------------------------------------------------------------ Pix manual
def test_pix_manual_entra_recebido_sem_gateway(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        cmd = _comanda_de_50(env, "Pix manual")
        set_values(env, {"restaurante.pix_gateway": "manual", "restaurante.pix_token": "",
                         "restaurante.pix_email": ""})
        pix = CT.registrar_pagamento(env, cmd.id, "pix", "50", client_request_id="pix-manual-1")
        assert pix.estado == "pago" and pix.pago_em is not None and not pix.pix_id
        resumo = CT.conta(env, cmd.id)
        assert resumo["pago"] == D("50") and resumo["pendente"] == D("0") and resumo["restante"] == D("0")
        assert CT.confirmar_pix(env, pix.id) is True       # confirmar de novo não paga duas vezes
        de_novo = CT.registrar_pagamento(env, cmd.id, "pix", "50", client_request_id="pix-manual-1")
        assert de_novo.id == pix.id
        for linha in env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd.id)):
            linha.write({"estado": "entregue"})
        R.fechar_comanda(env, cmd.id)
        assert env["rest.comanda"].browse([cmd.id]).estado == "fechada"


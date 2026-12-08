"""SM-39: fuso da empresa nas datas, nome do pacote vendido, aviso no feminino e o Receber da OS."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo import clock
from mooduo.addons.mooduo_service import servico as S
from mooduo.orm import Filter

# 01/12/2026 00:42 em UTC = 30/11/2026 20:42 em Porto Velho e Manaus (UTC-4)
UTC_DEPOIS_DAS_20H = dt.datetime(2026, 12, 1, 0, 42, tzinfo=dt.timezone.utc)


class _EnvFalso:
    company_id = "empresa"


def test_hoje_e_local_usam_o_fuso_da_empresa(monkeypatch):
    from mooduo.addons.mooduo_settings import models as ST

    monkeypatch.setattr(clock, "now", lambda: UTC_DEPOIS_DAS_20H)
    monkeypatch.setattr(ST, "get_value", lambda env, chave: "America/Porto_Velho")
    env = _EnvFalso()
    assert clock.fuso(env).key == "America/Porto_Velho"
    assert clock.hoje(env) == dt.date(2026, 11, 30)          # em UTC já seria 01/12
    assert clock.local(UTC_DEPOIS_DAS_20H, env).strftime("%d/%m/%Y %H:%M") == "30/11/2026 20:42"
    assert clock.local(dt.date(2026, 11, 30), env) == dt.date(2026, 11, 30)   # data sem hora fica como está
    assert clock.local(None, env) is None
    monkeypatch.setattr(ST, "get_value", lambda env, chave: "Asia/Tokyo")
    assert clock.hoje(env) == dt.date(2026, 12, 1)             # o fuso vem mesmo da configuração da empresa
    monkeypatch.setattr(ST, "get_value", lambda env, chave: "Fuso/Inexistente")
    assert clock.hoje(env) == dt.date(2026, 11, 30)            # inválido: cai no fuso do processo ou no padrão


def test_vacina_aplicada_e_pacote_vendido_depois_das_20h_ficam_no_dia_local(make_env, monkeypatch):
    from mooduo.addons.mooduo_petshop import atendimentos as AT
    from tests.test_petshop import _pacote, _pet
    from tests.test_servico import _cliente, _produto

    with make_env("A") as env:
        monkeypatch.setattr(clock, "now", lambda: UTC_DEPOIS_DAS_20H)
        S._criar_preset(env, "petshop")
        pet = _pet(env, "FusoRex")
        tutor = _cliente(env, "Tutor fuso")
        pet.write({"cliente_id": tutor.id})
        ordem = AT.registrar(env, env["svc.ativo"].browse([pet.id]), "consulta")
        vacina = _produto(env, f"VAC-{ordem.id.hex[:6]}", preco_base=D("60"))
        env["core.produto"].browse([vacina.id]).write({"farmaco": "vacina"})
        env["svc.item"].create({"ordem_id": ordem.id, "produto_id": vacina.id, "tipo": "peca",
                                "quantidade": D("1"), "preco_unitario": D("60")})
        v = env["petshop.vacina"].search(Filter.eq("ativo_id", pet.id), limit=1)
        assert v and v.aplicada_em == dt.date(2026, 11, 30)
        p = _pacote(env, sessoes=4, validade=30)
        venda = env["petshop.pacote_venda"].create({"pacote_id": p.id, "ativo_id": pet.id})
        venda = env["petshop.pacote_venda"].browse([venda.id])
        assert venda.vendido_em == dt.date(2026, 11, 30)
        assert venda.validade_ate == dt.date(2026, 12, 30)


def test_termo_assinado_mostra_a_hora_local(make_env):
    import mooduo.web.app  # noqa: F401 - carrega as rotas na ordem certa
    from mooduo.web.petshop_web import _folha

    class _Doc:
        nome, texto, estado = "Termo", "", "assinado"
        criado_em = assinado_em = UTC_DEPOIS_DAS_20H
        assinado_nome, assinado_cpf, assinatura_hash, hash_texto = "Tutor", "", "", ""

    with make_env("A") as env:
        dados = _folha(env, env.company_id, _Doc(), "x")
        assert dados["emitido"] == "30/11/2026"
        assert dados["doc"]["assinado_em"].strftime("%d/%m/%Y %H:%M") == "30/11/2026 20:42"


def test_pacote_vendido_mostra_o_nome_no_aviso(make_env):
    from tests.test_petshop import _pacote, _pet

    with make_env("A") as env:
        pet = _pet(env, "NomeRex")
        p = _pacote(env, sessoes=4, validade=30)
        venda = env["petshop.pacote_venda"].create({"pacote_id": p.id, "ativo_id": pet.id})
        nome = env["petshop.pacote_venda"].browse([venda.id]).display_name
        assert nome == f"{p.nome} — NomeRex"
        assert str(p.id) not in nome


def test_aviso_de_salvo_no_feminino(make_env, monkeypatch):
    import re
    import uuid

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from tests.test_petshop_ramo_telas import _com_ramo

    with make_env("A") as env:
        W = _com_ramo(monkeypatch, env, "petshop")
        nome = f"Marca Fem {uuid.uuid4().hex[:6]}"
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            r = c.post("/catalogo/marcas", data={"nome": nome})
            aviso = re.search(r'class="toast-text">(.*?)</span>', r.text, re.S)
            assert aviso and aviso.group(1).strip() == f"Marca {nome} salva.", aviso and aviso.group(1)


def test_receber_so_aparece_quando_o_tipo_nao_exige_mais_nada(make_env, monkeypatch):
    from mooduo.addons.mooduo_service import execucao as EX
    from mooduo.web import servico_web as SW
    from tests.test_os_botoes import _rotulos
    from tests.test_petshop import _png
    from tests.test_servico import _cliente, _os, _produto

    monkeypatch.setattr(SW, "_mostra_receber", lambda rec: True)     # a situação não importa aqui: só a exigência
    with make_env("A") as env:
        tipo = env["svc.tipo"].create({"codigo": "sm39assin", "nome": "Exige assinatura SM39", "exige_assinatura": True,
                                       "exige_aprovacao": False, "exige_checklist": False, "exige_anexo": False})
        cli = _cliente(env, "Cliente SM39 receber")
        ordem = _os(env, cli, tipo_id=tipo.id)
        mao = _produto(env, f"SM39-{ordem.id.hex[:6]}", mao_de_obra=True, preco_base=D("50"))
        env["svc.item"].create({"ordem_id": ordem.id, "produto_id": mao.id, "tipo": "servico",
                                "quantidade": D("1"), "preco_unitario": D("50")})
        ordem = env["svc.ordem"].browse([ordem.id])
        falta = S.falta_para_receber(env, ordem)
        assert falta and falta["aba"] == "anexos" and "assinatura" in falta["mensagem"]
        labels = _rotulos(ordem)
        assert "Receber" not in labels and "Receber: falta a assinatura do cliente" in labels
        from mooduo.web.records import CONFIG

        aviso = [b for b in CONFIG["svc.ordem"]["flow_buttons"](ordem) if b["label"].startswith("Receber:")][0]
        assert aviso["method"] == "get" and aviso["url"].endswith("?tab=anexos") and not aviso.get("primary")
        EX.adicionar_anexo(env, ordem, _png(20), nome="assinatura.png", tipo="assinatura", legenda="Assinatura")
        ordem = env["svc.ordem"].browse([ordem.id])
        assert S.falta_para_receber(env, ordem) is None
        assert "Receber" in _rotulos(ordem)

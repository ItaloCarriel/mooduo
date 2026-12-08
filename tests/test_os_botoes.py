"""Matriz de visibilidade dos botões no topo da ficha da OS."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo.addons.mooduo_service import servico as S
from mooduo.orm import Filter
from tests.test_servico import _cliente, _os, _produto


ESCONDIDOS = ("Lançar comissão", "Receber no caixa", "Mensagens", "Anexos e assinatura", "Crédito")


def _rotulos(rec):
    import mooduo.web.app  # noqa: F401 — liga flow_buttons do pet shop
    from mooduo.web.records import CONFIG

    return [b["label"] for b in CONFIG["svc.ordem"]["flow_buttons"](rec)]


def _principal(rec):
    import mooduo.web.app  # noqa: F401
    from mooduo.web.records import CONFIG

    return [b["label"] for b in CONFIG["svc.ordem"]["flow_buttons"](rec) if b.get("primary")]


def _ir_para(env, ordem, curto: str):
    tipo = env["svc.tipo"].browse([ordem.tipo_id])
    sit = env["svc.situacao"].search(Filter.eq("codigo", f"{tipo.codigo}_{curto}"), limit=1)
    assert sit, f"situação {tipo.codigo}_{curto} não cadastrada"
    with S._transicao_livre():
        env["svc.ordem"].browse([ordem.id]).write({"situacao_id": sit.id})
    return env["svc.ordem"].browse([ordem.id])


def _banho(env, com_valor=False):
    from mooduo.addons.mooduo_petshop import atendimentos as AT
    from tests.test_petshop import _pet

    S._criar_preset(env, "petshop")
    pet = _pet(env, "ThorBotoes")
    tutor = _cliente(env, "Tutor botoes OS")
    pet.write({"cliente_id": tutor.id})
    ordem = AT.registrar(env, env["svc.ativo"].browse([pet.id]), "banho")
    ordem = env["svc.ordem"].browse([ordem.id])
    if com_valor:
        mao = _produto(env, f"BANHO-{ordem.id.hex[:6]}", mao_de_obra=True, preco_base=D("80"))
        env["svc.item"].create({"ordem_id": ordem.id, "produto_id": mao.id, "tipo": "servico",
                                      "quantidade": D("1"), "preco_unitario": D("80")})
        ordem = env["svc.ordem"].browse([ordem.id])
    return ordem


def _oficina(env, com_valor=False):
    S._criar_preset(env, "oficina")
    tipo = env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=1)
    cli = _cliente(env, "Cliente oficina botoes")
    veiculo = env["svc.veiculo"].create({
        "nome": "Civic teste botoes", "placa": "OSB1D23",
        "modelo": "G10", "cliente_id": cli.id,
    })
    ordem = _os(env, cli, atende="veiculo", tipo_id=tipo.id, veiculo_id=veiculo.id)
    if com_valor:
        mao = _produto(env, f"OF-{ordem.id.hex[:6]}", mao_de_obra=True, preco_base=D("150"))
        env["svc.item"].create({"ordem_id": ordem.id, "produto_id": mao.id, "tipo": "servico",
                                      "quantidade": D("1"), "preco_unitario": D("150")})
        ordem = env["svc.ordem"].browse([ordem.id])
    return ordem


def test_matriz_petshop_agendado_chegou_pronto_e_cancelada(make_env):
    with make_env("A") as env:
        ordem = _banho(env, com_valor=True)
        if _curto(env, ordem) != "agendado":
            ordem = _ir_para(env, ordem, "agendado")
        labels = _rotulos(ordem)
        assert "→ Chegou" in labels and "Emitir termo" in labels
        assert "Enviar OS" in labels and "Cancelar" in labels and "Imprimir" in labels
        assert "Receber" not in labels and "Abrir checklist" not in labels
        assert all(x not in labels for x in ESCONDIDOS)
        assert _principal(ordem) == ["→ Chegou"]
        assert len(labels) <= 5

        ordem = _ir_para(env, ordem, "chegou")
        labels = _rotulos(ordem)
        assert any(x.startswith("→ ") for x in labels) and "Abrir checklist" in labels
        assert "Receber" not in labels and "Enviar OS" not in labels
        assert "Emitir termo" in labels and "Cancelar" in labels and "Imprimir" in labels
        assert all(x not in labels for x in ESCONDIDOS)
        assert len(labels) <= 5

        ordem = _ir_para(env, ordem, "atendimento")
        labels = _rotulos(ordem)
        assert "Abrir checklist" in labels and "Receber" not in labels
        assert all(x not in labels for x in ESCONDIDOS)
        assert len(labels) <= 5

        ordem = _ir_para(env, ordem, "pronto")
        labels = _rotulos(ordem)
        assert "Receber" in labels and "Abrir checklist" not in labels
        assert "→ Chegou" not in labels
        assert "Emitir termo" in labels and "Cancelar" in labels and "Imprimir" in labels
        assert _principal(ordem) == ["Receber"]
        assert all(x not in labels for x in ESCONDIDOS)
        assert len(labels) <= 5

        S.cancelar(env, ordem, justificativa="teste matriz")
        ordem = env["svc.ordem"].browse([ordem.id])
        labels = _rotulos(ordem)
        assert labels[0] == "Reabrir" or "Reabrir" in labels
        assert "Imprimir" in labels
        assert "Emitir termo" not in labels and "Cancelar" not in labels and "Receber" not in labels
        assert all(x not in labels for x in ESCONDIDOS)
        assert _principal(ordem) == ["Reabrir"]


def _curto(env, ordem):
    import mooduo.web.app  # noqa: F401
    from mooduo.web.servico_web import situacao_curta

    return situacao_curta(ordem)


def test_matriz_petshop_fechada_mostra_estornar_e_esconde_os_cinco(make_env):
    with make_env("A") as env:
        ordem = _banho(env, com_valor=True)
        ordem = _ir_para(env, ordem, "pronto")
        S.receber(env, ordem)
        ordem = env["svc.ordem"].browse([ordem.id])
        assert ordem.estado == "fechada"
        labels = _rotulos(ordem)
        assert "Estornar" in labels and "Imprimir" in labels
        assert "Receber" not in labels and "Cancelar" not in labels
        assert "Emitir termo" in labels
        assert all(x not in labels for x in ESCONDIDOS)
        assert "Estornar" in _principal(ordem)
        assert len(labels) <= 5


def test_matriz_oficina_orcamento_execucao_e_pronta(make_env):
    with make_env("A") as env:
        ordem = _oficina(env, com_valor=True)
        curto = _curto(env, ordem)
        if curto != "orcamento":
            ordem = _ir_para(env, ordem, "orcamento")
        labels = _rotulos(ordem)
        assert "Receber" not in labels and "Abrir checklist" not in labels
        assert "Cancelar" in labels and "Imprimir" in labels
        assert "Enviar OS" in labels or "Pedir aprovação" in labels
        assert any(x.startswith("→ ") for x in labels)
        assert "Emitir termo" not in labels
        assert all(x not in labels for x in ESCONDIDOS)
        assert len(labels) <= 5

        ordem = _ir_para(env, ordem, "execucao")
        labels = _rotulos(ordem)
        assert "Abrir checklist" in labels and "Receber" not in labels
        assert "Enviar OS" not in labels
        assert "Cancelar" in labels and "Imprimir" in labels
        assert all(x not in labels for x in ESCONDIDOS)

        ordem = _ir_para(env, ordem, "pronta")
        labels = _rotulos(ordem)
        # a oficina exige aprovação do cliente: sem ela, o Receber vira o aviso do que falta (SM-39)
        assert "Receber: falta a aprovação do cliente" in labels and "Receber" not in labels
        assert "Abrir checklist" not in labels
        assert all(x not in labels for x in ESCONDIDOS)
        assert len(labels) <= 5


def test_os_generica_com_valor_mostra_receber(make_env):
    with make_env("A") as env:
        cli = _cliente(env, "Cliente generico botoes")
        mao = _produto(env, "GEN-OS-BTN", mao_de_obra=True, preco_base=D("40"))
        ordem = _os(env, cli, atende="nenhum", item_ids=[
            ("create", {"produto_id": mao.id, "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("40")}),
        ])
        # Sem tipo de fluxo, Receber aparece se houver valor (situação genérica ou vazia, não de um preset).
        from mooduo.web.servico_web import situacao_curta, _mostra_receber

        curto = situacao_curta(ordem)
        if curto in {"pronto", "pronta", "concluida", "", "aberta"} or not ordem.tipo_id:
            assert _mostra_receber(ordem)
            labels = _rotulos(ordem)
            if _mostra_receber(ordem):
                assert "Receber" in labels
        assert "Imprimir" in _rotulos(ordem)
        assert all(x not in _rotulos(ordem) for x in ESCONDIDOS)


def test_rotas_escondidas_continuam_registradas(database):
    import mooduo.web.app  # noqa: F401
    from mooduo.web import caixa_controle_web, execucao_web, mensagens_web, servico_web

    def paths(mod):
        return " ".join(getattr(r, "path", "") or "" for r in mod.router.routes)

    assert "/servicos/{rid}/comissao" in paths(servico_web)
    assert "/servicos/{rid}/credito" in paths(servico_web)
    assert "/servicos/{rid}/mensagens" in paths(mensagens_web)
    assert "/servicos/{rid}/anexos" in paths(execucao_web)
    assert "/os/{ordem_id}" in paths(caixa_controle_web)

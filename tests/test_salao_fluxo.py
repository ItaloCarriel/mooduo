"""SM-43: o dia de trabalho de ponta a ponta no salão e na barbearia.

Agendar, iniciar, finalizar, cobrar (dividido, com troco), baixar no financeiro e pagar a comissão do profissional.
O mesmo código atende as duas empresas; cada teste roda uma vez em cada.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_service import agenda as AG
from mooduo.addons.mooduo_service import balcao as BL
from mooduo.addons.mooduo_service import relatorio_profissional as RP
from mooduo.addons.mooduo_service.servico import OsErro
from mooduo.orm import Filter
from tests.test_salao_pagamento import _forma

RAMOS = {"salao": "salao_escova", "barbearia": "barbearia_corte"}


def _usuario_do_ramo(env, ramo, login, grupo):
    u = env["core.user"].create({"login": login, "nome": login.title(), "company_ids": [env.company_id],
                                 "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
    env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (u.id,))
    gid = env.conn.execute("SELECT id FROM acesso_grupo WHERE categoria = %s AND nome = %s", (ramo, grupo)).fetchone()[0]
    env.conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s, %s)", (gid, u.id))
    return u


@pytest.fixture(params=["salao", "barbearia"])
def loja(request, make_env):
    from mooduo.addons.mooduo_settings import acesso_padrao as AP
    from mooduo.addons.mooduo_settings.models import set_values

    ramo = request.param
    if ramo == "salao":
        from mooduo.addons.mooduo_salao import acesso as AC
        from mooduo.addons.mooduo_salao import servicos as SV
    else:
        from mooduo.addons.mooduo_barbearia import acesso as AC
        from mooduo.addons.mooduo_barbearia import servicos as SV
    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": ramo})
        AP.garantir(env.conn, [("servicos", "Serviços")])
        AC.garantir(env.conn)
        SV.garantir_servicos(env)
        env.ramo_teste = ramo
        yield env


def _cena(env, preco="100.00", comissao="40"):
    tipo = env["svc.tipo"].search(Filter.eq("codigo", RAMOS[env.ramo_teste]), limit=1)
    tipo.write({"preco": D(preco), "comissao_percentual": D(comissao)})
    pro = env["core.parceiro"].create({"nome": "Profissional Teste", "tipo_pessoa": "fisica", "eh_funcionario": True})
    cli = env["core.parceiro"].create({"nome": "Cliente Teste", "tipo_pessoa": "fisica", "eh_cliente": True})
    rec = _usuario_do_ramo(env, env.ramo_teste, "rec.fluxo", "Recepção")
    ini = dt.datetime(2031, 3, 10, 14, 0)
    ag = env["svc.agendamento"].create({"titulo": "Atendimento", "inicio": ini, "fim": ini + dt.timedelta(minutes=45),
                                        "tecnico_id": pro.id, "cliente_id": cli.id, "tipo_id": tipo.id})
    return {"tipo": tipo, "pro": pro, "cli": cli, "rec": rec.id, "ag": ag}


def test_fluxo_completo_agenda_comanda_pagamento_dividido_baixa_e_comissao(loja):
    env = loja
    c = _cena(env)
    ag = c["ag"]
    # 1-2. a cliente chega: o atendimento começa e a comanda abre com o serviço, o preço e a comissão do cadastro
    ordem = AG.iniciar(env, ag)
    ag = env["svc.agendamento"].browse([ag.id])
    assert ag.estado == "chegou" and ag.ordem_id == ordem.id
    itens = list(env["svc.item"].search(Filter.eq("ordem_id", ordem.id)))
    assert [i.subtotal for i in itens] == [D("100.00")] and itens[0].comissao_percentual == D("40")
    # 3. finaliza: o horário conclui e a mesma comanda segue para cobrança
    assert AG.finalizar(env, ag).id == ordem.id
    assert env["svc.agendamento"].browse([ag.id]).estado == "concluido"
    # 4. cobra: dinheiro (com troco) + PIX + cartão, no caixa da recepção
    BL.abrir_caixa(env, c["rec"], 50)
    din, pix = _forma(env, "dinheiro", "Dinheiro"), _forma(env, "pix", "PIX")
    cartao = _forma(env, "cartao_credito", "Cartão de crédito")
    st = BL.receber_no_balcao(env, ordem.id, [(din.id, "30.00"), (pix.id, "50.00")], c["rec"], "f1", recebido="50.00")
    assert st["troco"] == D("20.00") and st["saldo"] == D("20.00")
    st = BL.receber_no_balcao(env, ordem.id, [(cartao.id, "20.00")], c["rec"], "f2")
    assert st["saldo"] == D("0.00") and st["pago"] == D("100.00") and st["troco"] == D("0")
    # 5. financeiro: parcelas baixadas, uma entrada no caixa por forma, e a comissão do profissional
    ordem = env["svc.ordem"].browse([ordem.id])
    assert ordem.estado == "fechada"
    parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", ordem.movimento_id)))
    assert parcelas and all(p.situacao != "aberta" for p in parcelas)
    mov = list(env["fin.movimento_caixa"].search(Filter.eq("tipo", "recebimento")))
    assert sorted((m.forma_id, m.valor) for m in mov) == sorted([(din.id, D("30.00")), (pix.id, D("50.00")),
                                                                 (cartao.id, D("20.00"))])
    assert all(m.baixa_id for m in mov)
    linhas = {g["profissional"]: g for g in RP.por_profissional(env, [ordem])}
    pro = linhas["Profissional Teste"]
    assert pro["faturamento"] == D("100.00") and pro["comissao"] == D("40.00") and pro["pagas"] == 1
    # recibo e histórico
    r = BL.recibo(env, ordem)
    assert r["total"] == D("100.00") and r["saldo"] == D("0.00") and len(r["pagamentos"]) == 3
    assert r["cliente"] and r["itens"][0]["subtotal"] == D("100.00")
    eventos = " ".join((e.descricao or "") for e in env["svc.evento"].search(Filter.eq("ordem_id", ordem.id)))
    assert "troco R$ 20.00" in eventos


def test_finalizar_sem_ter_iniciado_cria_a_comanda_e_conclui(loja):
    env = loja
    c = _cena(env)
    ordem = AG.finalizar(env, c["ag"])
    ag = env["svc.agendamento"].browse([c["ag"].id])
    assert ag.estado == "concluido" and ag.ordem_id == ordem.id and ordem.estado == "aberta"
    with pytest.raises(OsErro):
        AG.finalizar(env, _cancelado(env, c))


def _cancelado(env, c):
    ini = dt.datetime(2031, 3, 11, 10, 0)
    ag = env["svc.agendamento"].create({"titulo": "x", "inicio": ini, "fim": ini + dt.timedelta(minutes=30),
                                        "tecnico_id": c["pro"].id, "cliente_id": c["cli"].id,
                                        "tipo_id": c["tipo"].id})
    AG.mudar_estado(env, ag, "cancelado")
    return ag


def test_pagar_antes_de_finalizar_conclui_o_horario_e_troco_so_com_dinheiro(loja):
    env = loja
    c = _cena(env)
    ordem = AG.iniciar(env, c["ag"])
    BL.abrir_caixa(env, c["rec"], 0)
    din, pix = _forma(env, "dinheiro", "Dinheiro"), _forma(env, "pix", "PIX")
    with pytest.raises(OsErro, match="só vale quando há pagamento em dinheiro"):
        BL.receber_no_balcao(env, ordem.id, [(pix.id, "100.00")], c["rec"], "t1", recebido="100.00")
    with pytest.raises(OsErro, match="menos que"):
        BL.receber_no_balcao(env, ordem.id, [(din.id, "100.00")], c["rec"], "t2", recebido="90.00")
    assert env["svc.ordem"].browse([ordem.id]).estado == "aberta"          # nada foi recebido nas tentativas
    BL.receber_no_balcao(env, ordem.id, [(din.id, "100.00")], c["rec"], "t3", recebido="150.00")
    assert env["svc.agendamento"].browse([c["ag"].id]).estado == "concluido"


def test_botoes_do_horario_e_da_comanda_no_fluxo_curto(loja):
    import mooduo.web.app  # noqa: F401
    from mooduo.web import agenda_web as AW
    from mooduo.web import servico_web as SW

    env = loja
    c = _cena(env)
    ag = env["svc.agendamento"].browse([c["ag"].id])
    rotulos = [b["label"] for b in AW.botoes(ag)]
    assert "Iniciar atendimento" in rotulos and "Faltou" in rotulos and "Cancelar" in rotulos
    assert not {"Gerar OS", "Gerar atendimento", "Chegou", "Concluir"} & set(rotulos)
    ordem = AG.iniciar(env, ag)
    ag = env["svc.agendamento"].browse([ag.id])
    rotulos = [b["label"] for b in AW.botoes(ag)]
    assert "Finalizar e cobrar" in rotulos and "Iniciar atendimento" not in rotulos
    botoes = SW._botao_pagamento(
        env["svc.ordem"].browse([ordem.id]), [{"url": f"/servicos/{ordem.id}/receber", "label": "Receber"}])
    assert [b["label"] for b in botoes] == ["Finalizar e cobrar"]


def test_fechar_o_caixa_do_balcao_confere_forma_a_forma(loja):
    env = loja
    c = _cena(env)
    ordem = AG.iniciar(env, c["ag"])
    with pytest.raises(OsErro, match="não tem caixa aberto"):
        BL.turno_para_fechar(env, c["rec"])
    BL.abrir_caixa(env, c["rec"], 50)
    din, pix = _forma(env, "dinheiro", "Dinheiro"), _forma(env, "pix", "PIX")
    BL.receber_no_balcao(env, ordem.id, [(din.id, "40.00"), (pix.id, "60.00")], c["rec"], "z1")
    t = BL.turno_para_fechar(env, c["rec"])
    esperado = {l["nome"]: l["valor_sistema"] for l in t["linhas"]}
    assert esperado == {"Dinheiro": D("90.00"), "PIX": D("60.00")} and t["esperado"] == D("150.00")   # 50 de fundo + 40
    with pytest.raises(OsErro, match="Informe o valor contado em"):
        BL.fechar_turno(env, c["rec"], {din.id: D("90.00")})
    linhas = BL.fechar_turno(env, c["rec"], {din.id: D("85.00"), pix.id: D("60.00")})
    assert {l["diferenca"] for l in linhas} == {D("-5.00"), D("0.00")}
    with pytest.raises(OsErro, match="não tem caixa aberto"):                    # o turno fechou
        BL.turno_para_fechar(env, c["rec"])
    sessao = list(env["fin.sessao_caixa"].search(Filter.eq("aberta_por", c["rec"]), limit=5))[0]
    assert sessao.estado == "fechada"


def test_rotas_do_fluxo_do_balcao_estao_no_app():
    import mooduo.web.app  # noqa: F401
    from mooduo.web import salao_balcao_web as W

    caminhos = {getattr(r, "path", "") for r in W.router.routes}
    for p in ("/servicos/agendamentos/{rid}/iniciar", "/servicos/agendamentos/{rid}/finalizar",
              "/servicos/{rid}/recibo", "/servicos/caixa-balcao/fechar"):
        assert p in caminhos, p

"""Controle de caixa, fase 2: taxa de serviço da comanda com receita própria, juros e multa no recebimento de título
vencido pelo caixa (com desconto/isenção só com permissão e estorno que desfaz tudo) e o atalho "Receber no caixa" da
ordem de serviço (também a do pet shop)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.orm import Filter
from tests.test_caixa_controle import _caixa, _entrar, _forma, _lancamento, _titulo


def _vencer(env, parcela, dias):
    """Põe o vencimento da parcela ``dias`` atrás (direto no banco: a parcela de fatura lançada não se edita)."""
    env.conn.execute("UPDATE fin_parcela SET vencimento = %s WHERE id = %s",
                     (F._hoje(env) - dt.timedelta(days=dias), parcela.id))
    return env["fin.parcela"].browse([parcela.id])


def _config(env, **valores):
    from mooduo.addons.mooduo_settings.models import set_values

    set_values(env, {f"financeiro.{k}": v for k, v in valores.items()})
    if F.conta_padrao_da_diferenca(env, True, True) is None:     # banco de teste sem a subida da aplicação
        set_values(env, {"financeiro.conta_juros_recebidos": str(F.conta(env, "receita").id)})


def _linhas(env, mov_id):
    out = {}
    for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov_id), limit=50):
        conta = env["fin.conta"].browse([ln.conta_id])
        out.setdefault(conta.codigo, [D("0"), D("0")])
        out[conta.codigo][0] += D(str(ln.debito or 0))
        out[conta.codigo][1] += D(str(ln.credito or 0))
    return out


def _admin_id(env):
    return env.conn.execute("SELECT id FROM core_user WHERE login = 'admin'").fetchone()[0]


# ------------------------------------------------------------------ 1. taxa de serviço da comanda
def test_taxa_de_servico_da_comanda_lanca_receita_propria_e_separa_no_relatorio(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento as FB
    from mooduo.addons.mooduo_financeiro import regras_contabeis as R
    from mooduo.addons.mooduo_pos_base import impressao as IMP
    from mooduo.addons.mooduo_pos_restaurant import servico as RS
    from tests.test_restaurante import _comanda_paga

    class _Res:
        situacao = "autorizada"

    monkeypatch.setattr(FB, "emitir_fatura", lambda *a, **k: _Res())     # nunca emite NFC-e de verdade
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        s = C.abrir(env, _caixa(env, "comandas").id, "0")
        comanda, _ = _comanda_paga(env, "TX1", preco="40", taxa=10)    # 2 x 40 = 80 + 10% = 88 em dinheiro
        RS.fechar_comanda(env, comanda.id)
        movs = list(env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("sessao_id", s.id),
                                                                  Filter.eq("tipo", "venda"))))
        assert len(movs) == 1 and movs[0].valor == D("88.00") and movs[0].taxa_servico == D("8.00")
        assert movs[0].baixa_id                                           # o consumo baixou a fatura
        ref = f"auto:taxa_servico_comanda:{comanda.id}"
        lanc = _lancamento(env, ref)
        assert lanc
        receita = L.contas(env, "taxa_servico_comanda")[1]
        assert receita.codigo == "3.1.01.001.011"                         # receita própria, fora da venda
        gaveta = L.contas(env, "pdv_recebimento_dinheiro")[0]
        partidas = _linhas(env, lanc.id)
        assert partidas[receita.codigo] == [D("0"), D("8.00")]
        assert partidas[gaveta.codigo] == [D("8.00"), D("0")]
        # idempotente: um segundo gatilho não lança de novo
        assert C.registrar_taxa_servico(env, env["rest.comanda"].browse([comanda.id])).id == lanc.id
        assert env["fin.movimento"].search_count(Filter.and_(Filter.eq("ref", ref), Filter.eq("origem", L.ORIGEM))) == 1
        # a regra é configurável (Financeiro › Regras contábeis)
        assert any(r.codigo == "taxa_servico_comanda" for r in R.REGRAS)
        rel = C.relatorio(env, s.id)
        assert rel["totais"]["taxa_servico"] == D("8.00") and rel["totais"]["venda_sem_taxa"] == D("80.00")
        assert din.id in C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([s.id]))
        assert "Taxa de servico R$" in IMP.texto_relatorio(env, s.id)


def test_comanda_sem_taxa_nao_lanca_receita_de_taxa(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento as FB
    from mooduo.addons.mooduo_pos_restaurant import servico as RS
    from tests.test_restaurante import _comanda_paga

    class _Res:
        situacao = "autorizada"

    monkeypatch.setattr(FB, "emitir_fatura", lambda *a, **k: _Res())
    with make_env("A") as env:
        _forma(env, "dinheiro", "Dinheiro")
        C.abrir(env, _caixa(env, "comandas").id, "0")
        comanda, _ = _comanda_paga(env, "TX0", preco="40", taxa=0)
        RS.fechar_comanda(env, comanda.id)
        assert not _lancamento(env, f"auto:taxa_servico_comanda:{comanda.id}")


# ------------------------------------------------------------------ 2. juros e multa
def test_encargos_de_atraso_pela_configuracao_da_empresa_e_da_parcela(make_env):
    with make_env("A") as env:
        _config(env, multa_atraso="2", juros_mora_mes="1", carencia_atraso=0)
        _fat, parcela, _cli = _titulo(env, "100")
        assert F.encargos_de_atraso(env, parcela)["total"] == D("0")       # em dia: nada
        p = _vencer(env, parcela, 10)
        enc = F.encargos_de_atraso(env, p)
        assert (enc["dias"], enc["multa"], enc["juros"]) == (10, D("2.00"), D("0.33"))   # 100 x 1% / 30 x 10
        p.write({"multa_pct": D("0"), "juros_mes_pct": D("3")})          # o título manda
        enc = F.encargos_de_atraso(env, env["fin.parcela"].browse([p.id]))
        assert (enc["multa"], enc["juros"]) == (D("0.00"), D("1.00"))
        _config(env, carencia_atraso=15)
        assert F.encargos_de_atraso(env, env["fin.parcela"].browse([p.id]))["total"] == D("0")


def test_receber_titulo_vencido_no_caixa_cobra_juros_e_multa_e_estorno_desfaz_tudo(make_env):
    with make_env("A") as env:
        _config(env, multa_atraso="2", juros_mora_mes="1", carencia_atraso=0)
        din = _forma(env, "dinheiro", "Dinheiro")
        _fat, parcela, cli = _titulo(env, "100")
        _vencer(env, parcela, 10)
        s = C.abrir(env, _caixa(env, "recebimento").id, "0")
        t = C.titulos_em_aberto(env, cli.nome)[0]
        assert (t["juros"], t["multa"], t["total"]) == (D("0.33"), D("2.00"), D("102.33"))
        r = C.receber_titulo(env, s.id, parcela.id, din.id, chave="enc-1")
        assert (r.valor, r.juros, r.multa, r.desconto_encargos) == (D("102.33"), D("0.33"), D("2.00"), D("0.00"))
        assert C.receber_titulo(env, s.id, parcela.id, din.id, chave="enc-1").id == r.id      # clique duplo
        assert env["fin.parcela"].browse([parcela.id]).situacao == "paga"
        partidas = _linhas(env, r.baixa_id)
        juros_c = F.conta_dos_juros_recebidos(env)
        multa_c = F.conta_da_multa_recebida(env)
        if multa_c.codigo == "3.4.01.001.006":                            # multa ativa, separada dos juros
            assert partidas[juros_c.codigo][1] == D("0.33") and partidas[multa_c.codigo][1] == D("2.00")
        else:                                                             # plano sem a conta: cai na dos juros
            assert partidas[juros_c.codigo][1] == D("2.33")
        gaveta = L.contas(env, "pdv_recebimento_dinheiro")[0]
        assert partidas[gaveta.codigo][0] == D("102.33")
        assert C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([s.id]))[din.id] == D("102.33")
        rel = C.relatorio(env, s.id)
        assert (rel["totais"]["juros"], rel["totais"]["multa"]) == (D("0.33"), D("2.00"))
        # estorno: a baixa (com juros e multa) é estornada, a parcela reabre e o caixa volta a zero
        est = C.estornar_recebimento(env, r.id, "cliente devolveu")
        assert est.valor == D("102.33")
        assert env["fin.movimento"].browse([r.baixa_id]).estornado
        p = env["fin.parcela"].browse([parcela.id])
        assert p.situacao == "aberta" and p.saldo == D("100.00")
        assert C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([s.id]))[din.id] == D("0.00")
        rel = C.relatorio(env, s.id)
        assert (rel["totais"]["juros"], rel["totais"]["multa"]) == (D("0"), D("0"))


def test_desconto_ou_isencao_de_juros_e_multa_pede_permissao(make_env, monkeypatch):
    with make_env("A") as env:
        _config(env, multa_atraso="2", juros_mora_mes="1", carencia_atraso=0)
        din = _forma(env, "dinheiro", "Dinheiro")
        _fat, parcela, _cli = _titulo(env, "100")
        _vencer(env, parcela, 10)
        s = C.abrir(env, _caixa(env, "balcao").id, "0")
        with pytest.raises(ValueError, match="passa do calculado"):
            C.receber_titulo(env, s.id, parcela.id, din.id, juros="5.00")
        monkeypatch.setattr(C, "pode_dispensar_encargos", lambda env: False)
        with pytest.raises(ValueError, match="só com permissão"):
            C.receber_titulo(env, s.id, parcela.id, din.id, juros="0", multa="0")
        monkeypatch.setattr(C, "pode_dispensar_encargos", lambda env: True)
        r = C.receber_titulo(env, s.id, parcela.id, din.id, juros="0", multa="1.00")      # isenta juros, meia multa
        assert (r.valor, r.juros, r.multa, r.desconto_encargos) == (D("101.00"), D("0.00"), D("1.00"), D("1.33"))
        assert "dispensado R$ 1.33" in r.motivo
        assert C.relatorio(env, s.id)["totais"]["encargos_dispensados"] == D("1.33")


def test_permissao_de_dispensar_e_do_administrador(make_env):
    with make_env("A") as env:
        assert C.pode_dispensar_encargos(env)                           # usuário de sistema = administrador


# ------------------------------------------------------------------ 3. atalho "Receber no caixa" da OS
def _ordem(env, preco="60"):
    from tests.test_servico import _cliente, _os, _produto

    cli = _cliente(env, nome=f"Cliente OS caixa {uuid.uuid4().hex[:4]}")
    mao = _produto(env, f"OSCX-{uuid.uuid4().hex[:5]}", mao_de_obra=True, preco_base=D(preco))
    return _os(env, cli, item_ids=[("create", {"produto_id": mao.id, "tipo": "servico", "quantidade": D("1"),
                                               "preco_unitario": D(preco)})])


def test_receber_ordem_no_caixa_do_usuario_lanca_e_recebe(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        uid = _admin_id(env)
        ordem = _ordem(env, "60")
        r = C.receber_ordem(env, ordem.id, uid)
        assert r["sessao"] is None and r["fatura_id"] is None and r["valor_os"] == D("60.00")
        with pytest.raises(ValueError, match="Abra um caixa de balcão ou de recebimento"):
            C.receber_ordem(env, ordem.id, uid, lancar=True)
        C.abrir(env, _caixa(env, "pdv").id, "0", uid)                    # caixa de PDV não serve para o atalho
        assert C.sessao_para_receber(env, uid) is None
        s = C.abrir(env, _caixa(env, "balcao").id, "0", uid)
        r = C.receber_ordem(env, ordem.id, uid, lancar=True)
        assert r["sessao"].id == s.id and r["fatura_id"]
        assert env["svc.ordem"].browse([ordem.id]).estado == "fechada"
        assert [t["fatura_id"] for t in r["titulos"]] == [str(r["fatura_id"])] * len(r["titulos"])
        for t in r["titulos"]:
            C.receber_titulo(env, s.id, uuid.UUID(t["parcela_id"]), din.id)
        assert C.receber_ordem(env, ordem.id, uid)["titulos"] == []
        assert C.relatorio(env, s.id)["totais"]["recebimento"] == D("60.00")


def test_botao_receber_no_caixa_na_os_e_na_os_do_pet_shop(make_env):
    import mooduo.web.app  # noqa: F401 — liga as rotas e as configurações das telas antes
    from mooduo.web import servico_web
    from tests.test_petshop import _os_pet, _pet

    with make_env("A") as env:
        ordem = _ordem(env)
        labels = [b["label"] for b in servico_web.botoes(env["svc.ordem"].browse([ordem.id]))]
        assert "Receber no caixa" in labels
        pet = _os_pet(env, _pet(env, "Rex"))
        botoes = servico_web.botoes(env["svc.ordem"].browse([pet.id]))
        atalho = [b for b in botoes if b["label"] == "Receber no caixa"]
        assert atalho and atalho[0]["url"] == f"/pdv/controle/os/{pet.id}" and atalho[0]["method"] == "get"


def test_tela_do_atalho_da_os_sem_caixa_orienta_e_com_caixa_recebe(make_env, conn, companies):
    from mooduo.web.app import app

    row = conn.execute("SELECT company_id, id FROM core_user WHERE login = 'admin'").fetchone()
    chave = next(k for k, v in companies.items() if v == row[0])
    cid = oid = None
    try:
        with TestClient(app) as c:
            _entrar(c)
            with make_env(chave, rollback=False) as env:
                din = _forma(env, "dinheiro", "Dinheiro")
                ordem = _ordem(env, "45")
                cx = _caixa(env, "recebimento", "Caixa OS Web")
                cid, oid = cx.id, ordem.id
            r = c.get(f"/pdv/controle/os/{oid}", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/pdv/controle?os={oid}"
            r = c.get(r.headers["location"])
            assert r.status_code == 200 and "abra um caixa de" in r.text
            r = c.post(f"/pdv/controle/{cid}/abrir", data={"fundo": "0,00"}, follow_redirects=False)
            sid = r.headers["location"].split("/sessao/")[1].split("?")[0]
            r = c.get(f"/pdv/controle/os/{oid}", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/pdv/controle/sessao/{sid}?os={oid}"
            r = c.get(r.headers["location"])
            assert r.status_code == 200 and "Lançar o recebimento da OS" in r.text
            r = c.post(f"/pdv/controle/os/{oid}/lancar", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/pdv/controle/sessao/{sid}?os={oid}"
            with make_env(chave) as env:
                ordem = env["svc.ordem"].browse([oid])
                parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", ordem.movimento_id)))
            r = c.get(f"/pdv/controle/sessao/{sid}?os={oid}")
            assert r.status_code == 200 and str(parcelas[0].id) in r.text
            for p in parcelas:
                r = c.post(f"/pdv/controle/sessao/{sid}/receber",
                           data={"parcela_id": str(p.id), "forma_id": str(din.id), "chave": f"os-{p.id}",
                                 "os": str(oid)}, follow_redirects=False)
                assert r.status_code == 303 and f"?os={oid}" in r.headers["location"]
            with make_env(chave) as env:
                assert all(env["fin.parcela"].browse([p.id]).situacao == "paga" for p in parcelas)
            r = c.post(f"/pdv/controle/sessao/{sid}/fechar", data={f"contado_{din.id}": "45,00"},
                       follow_redirects=False)
            assert r.status_code == 303
    finally:
        if cid is not None:
            with make_env(chave, rollback=False) as env:
                for tabela in ("pos_log", "fin_sessao_forma", "fin_movimento_caixa"):
                    env.conn.execute(f"DELETE FROM {tabela} WHERE sessao_id IN "  # noqa: S608 — nomes fixos
                                     "(SELECT id FROM fin_sessao_caixa WHERE caixa_id = %s)", (cid,))
                env.conn.execute("DELETE FROM fin_sessao_caixa WHERE caixa_id = %s", (cid,))
                env.conn.execute("DELETE FROM fin_caixa WHERE id = %s", (cid,))

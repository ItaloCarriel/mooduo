"""PDV: entrada inválida vira aviso (não 500) e ações repetidas ao mesmo tempo não duplicam nada.

Os testes de concorrência abrem duas conexões reais: a segunda chamada começa enquanto a primeira
ainda não confirmou a transação, como num clique duplo ou em duas abas do mesmo caixa."""
import threading
import time
import uuid
from decimal import Decimal

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.config import settings
from mooduo.orm import Environment, Filter
from tests.test_pdv_fluxo import _forma, _loja, _produto
from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401


# ---------------------------------------------------------------- entrada inválida na tela
def _volta(r):
    assert r.status_code == 303, r.text[:300]
    return r.headers["location"]


def test_finalizar_com_valor_ou_forma_invalidos_volta_ao_caixa(web_admin, cenario):
    c = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{c}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    for dados in ({"forma_1": cenario["dinheiro_id"], "valor_1": "abc"},
                  {"forma_1": "lixo", "valor_1": "10"},
                  {"forma_1": cenario["dinheiro_id"], "valor_1": "NaN"}):
        assert _volta(web_admin.post(f"/pdv/caixa/{c}/finalizar", data=dados, follow_redirects=False)) \
            == f"/pdv/caixa/{c}"


def test_fechar_com_contagem_invalida_ou_negativa_volta_a_conferencia(web_admin, cenario):
    c, din = cenario["caixa_id"], cenario["dinheiro_id"]
    for valor in ("abc", "-50", "Infinity"):
        r = web_admin.post(f"/pdv/caixa/{c}/fechar", data={f"contado_{din}": valor}, follow_redirects=False)
        assert _volta(r) == f"/pdv/caixa/{c}/fechamento"
    assert web_admin.get(f"/pdv/caixa/{c}/fechamento").status_code == 200   # o caixa continua aberto
    r = web_admin.post(f"/pdv/caixa/{c}/fechar", data={f"contado_{din}": "0"}, follow_redirects=False)
    assert _volta(r).split("?")[0] == "/pdv"                 # volta ao PDV (com ?imprimir= do relatório de fechamento)


@pytest.mark.parametrize("corpo", [b"nao json", b"[1, 2]", b'{"vendas": 5}', b'"texto"'])
def test_sincronizar_corpo_invalido_responde_422(web_admin, cenario, corpo):
    r = web_admin.post("/pdv/api/sincronizar", content=corpo, headers={"content-type": "application/json"})
    assert r.status_code == 422 and "erro" in r.json()


def test_sincronizar_item_que_nao_e_objeto_e_recusado_sem_500(web_admin, cenario):
    r = web_admin.post("/pdv/api/sincronizar", json={"vendas": [1, {"uuid": "x"}]})
    assert r.status_code == 200
    res = r.json()["resultados"]
    assert [x["ok"] for x in res] == [False, False] and not any(x["tentar_depois"] for x in res)


def test_service_worker_busca_static_na_rede_primeiro(web_admin):
    js = web_admin.get("/pdv/sw.js").text
    assert "mooduo-pdv-v1" not in js                       # versão nova descarta o cache antigo
    bloco = js.split("startsWith('/static/')", 1)[1].split("return;", 1)[0]
    assert bloco.strip().startswith(")") and "fetch(req)" in bloco and ".catch(() => caches.match(req))" in bloco
    assert "caches.match(req).then((hit) => hit ||" not in js


# ---------------------------------------------------------------- regras do serviço
def test_desconto_em_valor_no_total_respeita_o_limite(make_env, monkeypatch):
    with make_env("A") as env:
        arroz = _produto(env, preco="10.00")
        caixa, _s, _p = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 1, ignorar_bloqueio=True)
        monkeypatch.setattr(S, "_pode", lambda env, perm: False)
        with pytest.raises(ValueError, match="autorização"):
            S.desconto_venda(env, venda.id, "valor", valor=Decimal("9.00"))
        monkeypatch.setattr(S, "_pode", lambda env, perm: perm == "pode_autorizar_desconto")
        S.desconto_venda(env, venda.id, "valor", valor=Decimal("9.00"))
        assert S.totais(env, venda.id)["total_liquido"] == Decimal("1.00")


def test_fechar_sessao_recusa_contagem_negativa(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        _caixa, sessao, _p = _loja(env)
        with pytest.raises(ValueError, match="negativo"):
            S.fechar_sessao(env, sessao.id, {din.id: Decimal("-1")})
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "aberta"


# ---------------------------------------------------------------- concorrência (duas conexões reais)
def _env(conn, cid):
    node, tag = db.node_identity(conn)
    e = Environment(conn, user_id=None, company_id=cid, company_ids=[cid], node_id=node, node_tag=tag)
    e.apply_db_context()
    return e


@pytest.fixture
def loja_commitada(make_env):
    """Loja gravada de verdade (as duas conexões precisam enxergá-la). No fim, o ponto deixa de ser o padrão
    e sai de uso, para não mudar de onde os outros testes baixam estoque."""
    pontos = []

    def criar(env):
        caixa, sessao, ponto = _loja(env)
        pontos.append(ponto.id)
        return caixa, sessao, _forma(env, "dinheiro", "Dinheiro")
    yield criar
    with make_env("A", rollback=False) as env:
        for pid in pontos:
            env["estoque.ponto"].browse([pid]).write({"padrao": False, "ativo": False})
        # a forma "dinheiro" fica: _forma() dos testes reaproveita a que existir (ativa), como no cadastro real


def _em_paralelo(cid, acao):
    """Roda ``acao(env)`` em duas transações sobrepostas; a 2ª começa 0,2 s depois e a 1ª segura 0,6 s."""
    res = {}

    def worker(nome, atraso):
        c = db.connect(settings)
        try:
            with c.transaction():
                e = _env(c, cid)
                time.sleep(atraso)
                try:
                    res[nome] = acao(e)
                except Exception as exc:  # noqa: BLE001
                    res[nome] = exc
                time.sleep(0.6)
        finally:
            c.close()
    ts = [threading.Thread(target=worker, args=("a", 0)), threading.Thread(target=worker, args=("b", 0.2))]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    return res


def test_finalizar_duas_vezes_ao_mesmo_tempo_cobra_uma_vez(make_env, companies, loja_commitada):
    with make_env("A", rollback=False) as env:
        caixa, sessao, din = loja_commitada(env)
        prod = _produto(env, preco="10.00")
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, prod.id, 1, ignorar_bloqueio=True)
        vid, did, sid = venda.id, din.id, sessao.id
    res = _em_paralelo(companies["A"], lambda e: S.finalizar(
        e, vid, [{"forma_id": did, "valor": "10.00"}], ignorar_bloqueio=True)["numero"])
    assert isinstance(res["a"], str)
    assert isinstance(res["b"], ValueError), res["b"]          # a 2ª vê a venda já paga
    with make_env("A", rollback=False) as env:
        assert env["pos.pagamento"].search_count(Filter.eq("venda_id", vid)) == 1
        assert env["fin.movimento_caixa"].search_count(
            Filter.and_(Filter.eq("sessao_id", sid), Filter.eq("tipo", "venda"))) == 1


def test_mesma_venda_offline_enviada_duas_vezes_ao_mesmo_tempo_vira_duplicada(make_env, companies, loja_commitada):
    with make_env("A", rollback=False) as env:
        caixa, sessao, din = loja_commitada(env)
        prod = _produto(env, preco="10.00")
        dados = {"uuid": str(uuid.uuid4()), "caixa_id": str(caixa.id), "sessao_id": str(sessao.id),
                 "itens": [{"produto_id": str(prod.id), "quantidade": "1"}],
                 "pagamentos": [{"forma_id": str(din.id), "valor": "10.00"}]}
    res = _em_paralelo(companies["A"], lambda e: S.sincronizar_venda(e, dict(dados)))
    assert res["a"]["duplicada"] is False
    assert not isinstance(res["b"], Exception), res["b"]
    assert res["b"]["duplicada"] is True and res["b"]["numero"] == res["a"]["numero"]


def test_fechar_caixa_duas_vezes_ao_mesmo_tempo_avisa_que_ja_fechou(make_env, companies, loja_commitada):
    with make_env("A", rollback=False) as env:
        _caixa, sessao, din = loja_commitada(env)
        sid, did = sessao.id, din.id
    res = _em_paralelo(companies["A"], lambda e: S.fechar_sessao(e, sid, {did: Decimal("100")}))
    assert isinstance(res["a"], list)
    assert isinstance(res["b"], ValueError) and "não está aberto" in str(res["b"])
    with make_env("A", rollback=False) as env:
        assert env["fin.sessao_forma"].search_count(Filter.eq("sessao_id", sid)) == 1


def test_sangria_acima_da_gaveta_pela_tela_vira_aviso_e_nao_grava(web_admin, cenario, make_env):
    """Fundo de 100: sangria de 99999 volta ao caixa com aviso (sem 500) e nenhuma sangria é gravada."""
    c = cenario["caixa_id"]
    r = web_admin.post(f"/pdv/caixa/{c}/sangria", data={"valor": "99999", "motivo": "depósito banco"},
                       follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/pdv/caixa/{c}")
    with make_env("A") as env:
        sessao = S.sessao_aberta_do_caixa(env, uuid.UUID(c))
        assert env["fin.movimento_caixa"].search_count(
            Filter.and_(Filter.eq("sessao_id", sessao.id), Filter.eq("tipo", "sangria"))) == 0
    r = web_admin.post(f"/pdv/caixa/{c}/sangria", data={"valor": "100", "motivo": "depósito banco"},
                       follow_redirects=False)
    with make_env("A") as env:
        sessao = S.sessao_aberta_do_caixa(env, uuid.UUID(c))
        assert env["fin.movimento_caixa"].search_count(
            Filter.and_(Filter.eq("sessao_id", sessao.id), Filter.eq("tipo", "sangria"))) == 1

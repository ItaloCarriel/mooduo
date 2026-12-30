"""PDV: a tela de pagamento lista cada forma uma vez (só da empresa do caixa) e aceita várias formas por venda."""
import uuid

from tests.test_pdv_fluxo import _forma
from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401


def _forma_ids(html):
    import re
    return re.findall(r'data-forma-id="([^"]+)"', html)


def test_formas_do_modal_nao_repetem_entre_empresas(web_admin, cenario, make_env):
    nome = f"Forma outra empresa {uuid.uuid4().hex[:6]}"
    with make_env("B", rollback=False) as env:
        env["pgto.forma"].create({"nome": nome, "tipo": "outros", "ativo": True})
    html = web_admin.get(f"/pdv/caixa/{cenario['caixa_id']}").text
    assert nome not in html                       # forma de outra empresa não aparece
    ids = _forma_ids(html)
    assert len(ids) == len(set(ids))              # nenhuma forma repetida
    for nome in ("Dinheiro", "PIX", "Cartão de crédito", "Cartão de débito"):
        assert f'>{nome}</button>' in html


def test_cadastro_caixa_apresenta_configuracao_de_estoque(web_admin, cenario):
    r = web_admin.get(f"/pdv/caixas/{cenario['caixa_id']}")
    assert r.status_code == 200
    assert 'name="validar_estoque"' in r.text
    assert "Validar estoque neste caixa" in r.text


def test_finalizar_com_duas_formas_fecha_a_venda(web_admin, cenario, make_env):
    c = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{c}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"})
    with make_env("A", rollback=False) as env:
        pix = _forma(env, "pix", "PIX")
        pix_id = str(pix.id)
    r = web_admin.post(f"/pdv/caixa/{c}/finalizar", follow_redirects=False, data={
        "forma_1": cenario["dinheiro_id"], "valor_1": "5.00", "recebido_1": "5.00",
        "forma_2": pix_id, "valor_2": "15.00", "recebido_2": "15.00"})
    assert r.status_code == 303 and "/cupom" in r.headers["location"], r.text[:300]


def test_pdv_abre_direto_o_caixa_aberto_deste_computador(web_admin, cenario, make_env):
    web_admin.get("/pdv?lista=1")                                   # registra este computador (cookie)
    web_admin.post("/pdv/terminal/vincular-este", data={"caixa_id": cenario["caixa_id"]})
    try:
        r = web_admin.get("/pdv", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == f"/pdv/caixa/{cenario['caixa_id']}"
        assert web_admin.get("/pdv?lista=1").status_code == 200
    finally:
        # Não deixa o computador vinculado para os outros testes. A tela não desvincula caixa aberto (regra do PDV),
        # então limpa direto no banco; sem isso o controle de computador fica ligado na empresa A e os testes
        # seguintes do PDV (outro navegador, sem vínculo) são barrados (erros só na suíte completa).
        with make_env("A", rollback=False) as env:
            env.conn.execute("UPDATE fin_caixa SET terminal_id = NULL WHERE id = %s", (uuid.UUID(cenario["caixa_id"]),))


def test_nao_ignora_quinta_forma_nem_fecha_outra_venda(web_admin, cenario, make_env):
    c = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{c}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    ajax = {"X-PDV-Ajax": "1"}
    dados = {"forma_1": cenario["dinheiro_id"], "valor_1": "10.00", "recebido_1": "10.00"}
    r = web_admin.post(f"/pdv/caixa/{c}/finalizar", headers=ajax,
                       data={**dados, "forma_5": cenario["dinheiro_id"], "valor_5": "1.00"}).json()
    assert not r["ok"] and "quatro formas" in r["aviso"]
    r = web_admin.post(f"/pdv/caixa/{c}/finalizar", headers=ajax,
                       data={**dados, "venda_id": str(uuid.uuid4())}).json()
    assert not r["ok"] and "A venda mudou" in r["aviso"]
    r = web_admin.post(f"/pdv/caixa/{c}/finalizar", headers=ajax, data=dados).json()
    assert r["ok"] and "/cupom" in r["url"]

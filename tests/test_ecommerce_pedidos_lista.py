"""A retaguarda da loja usa o list/form nativo sem alterar o checkout."""
import uuid

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import criar_site, remover_site, site_da_empresa


def test_lista_pedidos_filtros_paginacao_e_ficha(make_env, request):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    prefixo = "WEB-LIST-" + uuid.uuid4().hex[:8]
    ids, sites_criados = {}, {}

    def limpar():
        for sigla in ("A", "B"):
            with make_env(sigla, rollback=False) as env:
                env.conn.execute("DELETE FROM ecommerce_pedido WHERE company_id=%s AND starts_with(numero,%s)",
                                 (env.company_id, prefixo))
                if sites_criados.get(sigla):
                    remover_site(env)

    request.addfinalizer(limpar)
    for sigla, estados in (("A", ["pendente"] * 31 + ["recebido", "pago", "cancelado"]), ("B", ["pago"])):
        with make_env(sigla, rollback=False) as env:
            site = site_da_empresa(env)
            if not site:
                site = criar_site(env)
                sites_criados[sigla] = True
            for i, estado in enumerate(estados):
                rid = uuid.uuid4()
                numero = f"{prefixo}-{sigla}-{i:02d}"
                ids[sigla, estado] = (rid, numero)
                env.conn.execute("""INSERT INTO ecommerce_pedido
                    (id,company_id,site_id,chave,numero,nome,email,itens,subtotal,frete,entrega,pagamento,estado)
                    VALUES (%s,%s,%s,%s,%s,%s,'teste@example.invalid','[]',40,5,'Entrega teste','Na entrega',%s)""",
                    (rid, env.company_id, site.id, uuid.uuid4(), numero, f"Cliente sintético {sigla}", estado))

    c = TestClient(W.app)
    base = "/site/ecommerce/pedidos"
    assert c.get(base, follow_redirects=False).status_code in (302, 303)
    c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    lista = c.get(base, params={"q": prefixo})
    assert lista.status_code == 200
    assert 'class="o-list"' in lista.text
    assert 'class="o-searchview"' in lista.text and 'class="o-pager"' in lista.text
    assert 'aria-label="Ver como lista"' in lista.text and '<b>1-30</b> / 34' in lista.text
    assert 'aria-label="Configuração do e-commerce"' not in lista.text
    assert ids["B", "pago"][1] not in lista.text
    segunda = c.get(base, params={"q": prefixo, "offset": 30})
    assert '<b>31-34</b> / 34' in segunda.text
    assert "Nome da categoria" not in lista.text
    assert c.get(base, params={"q": prefixo, "p": 1}, follow_redirects=False).headers["location"].endswith("offset=30")

    filtrada = c.get(base, params={"q": prefixo, "f": "pago"})
    rid, numero = ids["A", "pago"]
    assert f'data-href="{base}/{rid}"' in filtrada.text and numero in filtrada.text
    assert ids["A", "pendente"][1] not in filtrada.text
    assert '<b>1-1</b> / 1' in filtrada.text

    detalhe = c.get(f"{base}/{rid}")
    assert detalhe.status_code == 200 and 'class="o-content o-form-view"' in detalhe.text
    assert numero in detalhe.text and "45,00" in detalhe.text
    assert c.get(f'{base}/{ids["B", "pago"][0]}').status_code == 404
    nao_pagos = c.get(base + "-nao-pagos", params={"q": prefixo})
    assert '<b>1-30</b> / 32' in nao_pagos.text and numero not in nao_pagos.text
    vazio = c.get(base, params={"q": prefixo + " inexistente"})
    assert 'class="o-nocontent"' in vazio.text and "Limpar busca e filtros" in vazio.text

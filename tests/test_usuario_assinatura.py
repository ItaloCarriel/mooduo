"""Aba Assinatura no cadastro do usuário (como no Odoo): campo HTML gravado no usuário
e disponível nos modelos de e-mail e de relatório pela variável ``{{ assinatura }}``."""

from __future__ import annotations

from mooduo import views as V
from mooduo.addons.mooduo_email import servico as EM
from mooduo.orm import Environment

ASSINATURA = "<p>Atenciosamente,<br><b>Ana Souza</b> — Vendas</p>"


def _env(conn, company_id, user_id):
    from mooduo import db

    node_id, tag = db.node_identity(conn)
    env = Environment(conn, user_id=user_id, company_id=company_id, company_ids=[company_id],
                      node_id=node_id, node_tag=tag)
    env.apply_db_context()
    return env


def _criar_usuario(env, company_id, **kw):
    base = {"nome": "Ana Souza", "login": "ana.souza", "nova_senha": "segredo1",
            "company_ids": [company_id]}
    return env["core.user"].create({**base, **kw})


def test_assinatura_grava_e_le(make_env, companies):
    with make_env("A") as env:
        u = _criar_usuario(env, companies["A"])
        assert not u.assinatura                      # nasce vazia
        u.write({"assinatura": ASSINATURA})
        assert env["core.user"].browse([u.id]).assinatura == ASSINATURA
        u.write({"assinatura": ""})
        assert not env["core.user"].browse([u.id]).assinatura


def test_formulario_do_usuario_tem_aba_assinatura(conn):
    views = V.all_views(conn)
    prim = V.find_view(views, "mooduo_settings.usuario_form")
    root = V.parse_arch(prim.arch)
    for e in V.extensions_of(views, prim.xml_id):    # nenhuma extensão pode quebrar com a aba nova
        root = V.apply_inheritance(root, V.parse_arch(e.arch))
    assert V.validate_tree("core.user", "form", root) == []
    pagina = root.find(".//notebook/page[@name='assinatura']")
    assert pagina is not None and pagina.get("string") == "Assinatura"
    assert pagina.find(".//field[@name='assinatura']") is not None


def test_assinatura_entra_no_email(make_env, conn, companies):
    with make_env("A") as env:
        u = _criar_usuario(env, companies["A"], assinatura=ASSINATURA)
        env_u = _env(conn, companies["A"], u.id)
        r = EM.renderizar(env_u, None, {}, assunto="Oi",
                          html="<p>Corpo.</p>{{ assinatura }}",
                          texto="Corpo.\n{{ assinatura }}")
        assert "<b>Ana Souza</b>" in r["conteudo_html"]          # HTML da assinatura, sem escapar
        assert "Ana Souza — Vendas" in r["texto"]                # versão texto, sem tags
        assert "<" not in r["texto"]


def test_email_sem_assinatura_nao_quebra(make_env, conn, companies):
    with make_env("A") as env:
        u = _criar_usuario(env, companies["A"])
        env_u = _env(conn, companies["A"], u.id)
        r = EM.renderizar(env_u, None, {}, assunto="Oi",
                          html="<p>Corpo.</p>{{ assinatura }}", texto="Corpo.{{ assinatura }}")
        assert r["conteudo_html"] == "<p>Corpo.</p>"
        assert r["texto"] == "Corpo."


def test_assinatura_variavel_no_modelo_de_relatorio(make_env, conn, companies):
    import xml.etree.ElementTree as ET

    from mooduo.addons.mooduo_settings import relatorio as R
    from tests.test_fatura import _cliente

    with make_env("A") as env:
        u = _criar_usuario(env, companies["A"], assinatura=ASSINATURA)
        env_u = _env(conn, companies["A"], u.id)
        cli = _cliente(env)
        ped = env["venda.pedido"].create({"parceiro_id": cli.id})
        root = ET.fromstring(
            '<report><div class="page"><p>Antes</p>'
            '<div class="r-assinatura">{{ assinatura }}</div>'
            '<p>{{ assinatura_texto }}</p></div></report>')
        corpo = R.render_corpo(env_u, "venda.pedido", ped, root)
        assert '<div class="r-assinatura"><p>Atenciosamente,<br><b>Ana Souza</b> — Vendas</p></div>' in corpo
        assert "Atenciosamente,<br>Ana Souza — Vendas" in corpo
        assert R.contexto_relatorio(env_u)["assinatura_texto"] == "Atenciosamente,\nAna Souza — Vendas"


def test_assinatura_nos_relatorios_comerciais(make_env, conn, companies):
    from decimal import Decimal as D

    from mooduo.addons.mooduo_settings import relatorio as R
    from tests.test_entrada import _fornecedor, _produto
    from tests.test_fatura import _cliente

    with make_env("A") as env:
        u = _criar_usuario(env, companies["A"], assinatura=ASSINATURA)
        env_u = _env(conn, companies["A"], u.id)
        cli, forn, prod = _cliente(env), _fornecedor(env), _produto(env, "ASS-1")
        item = [("create", {"produto_id": prod.id, "descricao": "Item", "quantidade": D("1"),
                            "preco_unitario": D("10")})]
        venda = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": item})
        compra = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": item})
        ordem = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "nenhum"})
        for modelo, rec in (("venda.pedido", venda), ("compra.pedido", compra), ("svc.ordem", ordem)):
            root, _prim, _exts = V.resolve(env.conn, modelo, "report")
            assert V.validate_tree(modelo, "report", root) == []
            html = R.html_do_relatorio(env_u, modelo, rec)
            assert 'class="r-assinatura"' in html
            assert "<b>Ana Souza</b> — Vendas" in html


def test_relatorio_sem_assinatura_nao_mostra_bloco(make_env, conn, companies):
    from mooduo.addons.mooduo_settings import relatorio as R
    from tests.test_fatura import _cliente

    with make_env("A") as env:
        u = _criar_usuario(env, companies["A"])
        env_u = _env(conn, companies["A"], u.id)
        ped = env["venda.pedido"].create({"parceiro_id": _cliente(env).id})
        html = R.html_do_relatorio(env_u, "venda.pedido", ped)
        assert "r-assinatura" not in html
        assert "{{ assinatura" not in html

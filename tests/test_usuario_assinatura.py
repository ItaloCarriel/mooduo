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


PNG_RUBRICA = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
               b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")


def test_rubrica_grava_e_aparece_no_documento(make_env, conn, companies):
    from mooduo.addons.mooduo_settings import relatorio as R
    from tests.test_entrada import _fornecedor, _produto
    from tests.test_fatura import _cliente

    with make_env("A") as env:
        u = _criar_usuario(env, companies["A"], assinatura_imagem=PNG_RUBRICA)
        assert bytes(env["core.user"].browse([u.id]).assinatura_imagem) == PNG_RUBRICA
        env_u = _env(conn, companies["A"], u.id)
        cli, forn, prod = _cliente(env), _fornecedor(env), _produto(env, "RUB-1")
        from decimal import Decimal as D
        item = [("create", {"produto_id": prod.id, "descricao": "Item", "quantidade": D("1"),
                            "preco_unitario": D("10")})]
        venda = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": item})
        compra = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": item})
        ordem = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "nenhum"})
        for modelo, rec in (("venda.pedido", venda), ("compra.pedido", compra), ("svc.ordem", ordem)):
            html = R.html_do_relatorio(env_u, modelo, rec)
            assert 'class="r-rubrica"' in html and "data:image/png;base64," in html
            assert 'class="r-rubrica-nome">Ana Souza<' in html
        # remover a rubrica: o bloco some do documento
        u.write({"assinatura_imagem": None})
        assert "r-rubrica" not in R.html_do_relatorio(env_u, "venda.pedido", venda)


def test_rubrica_desenho_do_canvas_valida():
    import base64

    import pytest

    from mooduo.web.renderer import _rubrica_do_canvas

    uri = "data:image/png;base64," + base64.b64encode(PNG_RUBRICA).decode()
    assert _rubrica_do_canvas("Assinatura (rubrica)", uri) == PNG_RUBRICA
    for ruim in ("data:image/png;base64,@@@", "data:image/jpeg;base64," + base64.b64encode(PNG_RUBRICA).decode(),
                 "data:image/png;base64," + base64.b64encode(b"<svg/>").decode()):
        with pytest.raises(ValueError, match="desenho inválido"):
            _rubrica_do_canvas("Assinatura (rubrica)", ruim)


def test_rubrica_na_tela_do_usuario_desenhar_importar_remover_e_permissao():
    import base64
    import re

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD
    from mooduo.web.app import app

    def login(c, user):
        c.post("/logout")
        senha = ADMIN_PASSWORD if user == "admin" else DEMO_PASSWORD
        assert c.post("/login", data={"login": user, "senha": senha}).status_code == 200

    with TestClient(app) as c:
        login(c, "admin")
        rid = re.findall(r'href="/configuracoes/usuarios/([0-9a-f-]{36})">Ana',
                         c.get("/configuracoes/usuarios").text)[0]
        pagina = c.get(f"/configuracoes/usuarios/{rid}").text
        assert "Assinatura (rubrica)" in pagina and "data-rubrica" in pagina
        assert "Assinatura de e-mail" in pagina and "assinatura_rubrica.js" in pagina
        empresa = re.search(r'name="company_id" value="([0-9a-f-]{36})"', pagina).group(1)
        empresas = re.findall(r'name="company_ids" value="([0-9a-f-]{36})"[^>]*checked', pagina)
        base = {"nome": "Ana (gerente do Empório)", "login": "ana", "ativo": "1",
                "company_id": empresa, "company_ids": empresas or [empresa]}
        # usuário interno precisa de parceiro ao salvar (regra de produção, PR #292): usa o vínculo atual da Ana
        # ou cria um parceiro funcionário na empresa padrão dela
        vinculo = re.search(r'name="parceiro_id"[^>]*value="([0-9a-f-]{36})"', pagina)
        if vinculo:
            base["parceiro_id"] = vinculo.group(1)
        else:
            import uuid

            from tests.qa_helpers import env_commit

            with env_commit(uuid.UUID(empresa)) as e:
                base["parceiro_id"] = str(e["core.parceiro"].create(
                    {"nome": "Ana (gerente do Empório)", "tipo_pessoa": "fisica", "eh_funcionario": True}).id)
        url_img = f"/imagem/core.user/{rid}/assinatura_imagem"
        try:
            # arquivo que não é imagem: recusa e não grava
            r = c.post(f"/configuracoes/usuarios/{rid}", data=base,
                       files={"assinatura_imagem": ("x.svg", b"<svg/>", "image/svg+xml")})
            assert "importe uma imagem PNG, JPG ou WEBP" in r.text
            assert c.get(url_img).status_code == 404
            # importar PNG válido
            r = c.post(f"/configuracoes/usuarios/{rid}", data=base,
                       files={"assinatura_imagem": ("rubrica.png", PNG_RUBRICA, "image/png")})
            assert "Não foi salvo" not in r.text
            assert c.get(url_img).content == PNG_RUBRICA
            # a própria usuária vê a rubrica; outro usuário, não
            login(c, "ana")
            assert c.get(url_img).status_code == 200
            login(c, "bruno")
            assert c.get(url_img).status_code == 404
            # desenhar no quadro (payload do canvas) troca a rubrica
            login(c, "admin")
            desenho = "data:image/png;base64," + base64.b64encode(PNG_RUBRICA).decode()
            r = c.post(f"/configuracoes/usuarios/{rid}",
                       data={**base, "assinatura_imagem_desenho": desenho})
            assert "Não foi salvo" not in r.text and c.get(url_img).content == PNG_RUBRICA
            # remover
            r = c.post(f"/configuracoes/usuarios/{rid}",
                       data={**base, "assinatura_imagem_remover": "1"})
            assert "Não foi salvo" not in r.text and c.get(url_img).status_code == 404
        finally:
            login(c, "admin")
            c.post(f"/configuracoes/usuarios/{rid}", data={**base, "assinatura_imagem_remover": "1"})

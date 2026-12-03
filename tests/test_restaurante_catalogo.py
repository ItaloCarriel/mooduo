"""O cardápio nasce do catálogo: produto de venda e categoria (com foto)."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import io
from decimal import Decimal as D


from mooduo.addons.mooduo_pos_restaurant import catalogo as CT
from mooduo.addons.mooduo_pos_restaurant import midia as MD
from mooduo.addons.mooduo_pos_restaurant import salao as SL
from mooduo.orm import Filter


def _png(cor=(200, 30, 30), lado=300) -> bytes:
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (lado, lado), cor).save(b, "PNG")
    return b.getvalue()


def _produto(env, sku, nome, preco="25", **extra):
    return env["core.produto"].create({"sku": sku, "nome": nome, "preco_base": preco, **extra})


def test_prato_toma_nome_preco_e_categoria_do_produto(make_env):
    with make_env("A") as env:
        cat = env["catalogo.categoria"].create({"nome": "Massas", "sequencia": 5})
        p = _produto(env, "MAS-1", "Lasanha", "42.50", categoria_id=cat.id)
        item = env["rest.item"].create({"produto_id": p.id, "estacao": "cozinha"})
        item = env["rest.item"].browse([item.id])
        assert item.nome == "Lasanha" and item.preco == D("42.50")
        rc = env["rest.categoria"].browse([item.categoria_id])
        assert rc.nome == "Massas" and rc.sequencia == 5 and rc.categoria_catalogo_id == cat.id
        outro = _produto(env, "MAS-2", "Nhoque", "30", categoria_id=cat.id)
        item2 = env["rest.item"].create({"produto_id": outro.id})
        assert env["rest.item"].browse([item2.id]).categoria_id == rc.id       # a mesma categoria do cardápio, não outra


def test_mudancas_no_catalogo_chegam_ao_cardapio(make_env):
    with make_env("A") as env:
        cat = env["catalogo.categoria"].create({"nome": "Bebidas"})
        p = _produto(env, "BEB-1", "Suco", "8", categoria_id=cat.id)
        item = env["rest.item"].create({"produto_id": p.id})
        p.write({"nome": "Suco de laranja", "preco_base": "9.90"})
        item = env["rest.item"].browse([item.id])
        assert item.nome == "Suco de laranja" and item.preco == D("9.90")
        cat.write({"nome": "Bebidas geladas"})
        assert env["rest.categoria"].browse([item.categoria_id]).nome == "Bebidas geladas"
        p.write({"ativo": False})
        assert env["rest.item"].browse([item.id]).ativo is False


def test_trazer_do_catalogo_so_o_que_falta_e_nao_duplica(make_env):
    with make_env("A") as env:
        a = env["catalogo.categoria"].create({"nome": "Cat A"})
        b = env["catalogo.categoria"].create({"nome": "Cat B"})
        pa = _produto(env, "TA-1", "Prato A", categoria_id=a.id)
        _produto(env, "TB-1", "Prato B", categoria_id=b.id)
        _produto(env, "TS-1", "Sem categoria")
        assert CT.trazer_do_catalogo(env, [a.id]) == 1
        assert CT.trazer_do_catalogo(env, [a.id]) == 0                         # repetir não duplica
        achados = env["rest.item"].search(Filter.eq("produto_id", pa.id), limit=5)
        assert len(achados) == 1
        resumo = {r["nome"]: r for r in CT.resumo_do_catalogo(env)}
        assert resumo["Cat A"]["no_cardapio"] == 1 and resumo["Cat B"]["no_cardapio"] == 0
        assert CT.trazer_do_catalogo(env, None, sem_categoria=True) >= 2


def test_foto_do_produto_vale_como_foto_do_prato_e_categoria_serve_foto(make_env):
    with make_env("A") as env:
        cat = env["catalogo.categoria"].create({"nome": "Com foto", "imagem": _png((10, 120, 60))})
        p = _produto(env, "FT-1", "Prato com foto", categoria_id=cat.id, imagem=_png())
        item = env["rest.item"].create({"produto_id": p.id})
        item = env["rest.item"].browse([item.id])
        assert item.tem_foto is True
        dados = MD.ler_foto(env, item.id, "imagem", miniatura=True)
        assert dados and dados[:2] == b"\xff\xd8"                               # JPEG reduzido
        assert MD.fotos_do_item(env, item.id)["imagem"] is True
        assert MD.ler_foto(env, item.id, "imagem2") is None
        assert SL.fotos_das_categorias(env) == {"Com foto": cat.id}
        assert MD.foto_da_categoria(env, cat.id)[:2] == b"\xff\xd8"


def test_telas_do_catalogo_no_restaurante():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert c.get("/catalogo/categorias").status_code == 200
        assert c.get("/catalogo/categorias/novo").status_code == 200
        h = c.get("/restaurante/catalogo")
        assert h.status_code == 200 and "Trazer do catálogo" in h.text
        r = c.post("/restaurante/catalogo/trazer", data={}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/restaurante/catalogo"      # nada marcado volta com aviso
        assert c.get("/restaurante/itens/novo").status_code == 200


def test_formulario_do_produto_tem_foto_e_categoria_da_tabela():
    from mooduo import db, views as V

    with db.init_pool().connection() as conn:
        root, _p, _e = V.resolve(conn, "core.produto", "form")
    nomes = [f.get("name") for f in root.iter("field")]
    assert nomes.count("imagem") == 1 and "categoria_id" in nomes and "categoria" not in nomes


def test_terminal_leva_a_foto_da_categoria(make_env):
    from mooduo.addons.mooduo_pos_restaurant import terminal as TM

    with make_env("A") as env:
        cat = env["catalogo.categoria"].create({"nome": "Pratos TF", "imagem": _png((0, 90, 160))})
        p = _produto(env, "TF-1", "Prato TF", categoria_id=cat.id)
        env["rest.item"].create({"produto_id": p.id})
        dados = TM.dados_do_terminal(env)
        bloco = next(c for c in dados["cardapio"] if c["categoria"] == "Pratos TF")
        assert bloco["foto"] == str(cat.id)
        sem = _produto(env, "TF-2", "Sem cat")
        env["rest.item"].create({"produto_id": sem.id})
        assert next(c for c in TM.dados_do_terminal(env)["cardapio"] if c["categoria"] == "Sem categoria")["foto"] is None


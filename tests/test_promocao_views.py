def test_promocao_tem_form_list_kanban_e_busca(conn):
    import mooduo.web.app  # noqa: F401
    from mooduo import views as V
    from mooduo.web.app import app  # noqa
    for vtype in ("form", "list", "kanban", "search"):
        root, _prim, _ext = V.resolve(conn, "rest.promocao", vtype)
        assert root is not None, vtype

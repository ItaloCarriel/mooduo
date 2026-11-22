"""Grupos de acesso que o Mooduo cria sozinho: um par Usuário/Administrador por aplicativo e os papéis do restaurante.

* Aplicativo novo ganha o par de grupos; quem já era usuário entra no grupo "Usuário" dele (nada some para ninguém).
* Usuário criado depois entra nos grupos marcados como padrão (o administrador troca na ficha da pessoa).
* Restaurante: Garçom, Cozinha, Caixa e Gerente, com permissões por cadastro. Garçom lança pedidos, a Cozinha só mexe no
  andamento dos itens, o Caixa recebe, o Gerente vê e faz tudo. Cada um vê só as telas a que tem acesso.
* O que o administrador ajusta (permissões, regras, grupos de cada pessoa) nunca é refeito: só o que falta é criado.
"""

from __future__ import annotations

import logging
import uuid

from mooduo.uuid7 import uuid7

log = logging.getLogger("mooduo.acesso.padrao")

MODELOS_RESTAURANTE = [
    "rest.categoria", "rest.grupo_mod", "rest.modificador", "rest.item", "rest.item_grupo", "rest.item_midia", "rest.area",
    "rest.mesa", "rest.comanda", "rest.comanda_item", "rest.pagamento", "rest.ifood_pedido", "rest.ifood_evento", "rest.terminal_op"]
LER, ALTERAR, CRIAR, TUDO = (1, 0, 0, 0), (1, 1, 0, 0), (1, 1, 1, 0), (1, 1, 1, 1)

# papel -> (nível, descrição, {modelo: (ver, alterar, criar, arquivar)})
PAPEIS_RESTAURANTE = {
    "Garçom": (11, "Lança pedidos e acompanha as mesas. Não recebe pagamento.", {
        **{m: LER for m in MODELOS_RESTAURANTE if m not in ("rest.pagamento", "rest.ifood_pedido", "rest.ifood_evento")},
        "rest.comanda": CRIAR, "rest.comanda_item": CRIAR, "rest.terminal_op": CRIAR, "rest.pagamento": (0, 0, 0, 0)}),
    "Cozinha": (12, "Vê os pedidos e muda o andamento dos itens (preparando, pronto).", {
        **{m: LER for m in MODELOS_RESTAURANTE if m not in ("rest.pagamento", "rest.ifood_pedido", "rest.ifood_evento", "rest.terminal_op")},
        "rest.comanda_item": ALTERAR, "rest.pagamento": (0, 0, 0, 0)}),
    "Caixa": (13, "Recebe, confere a conta e fecha comandas.", {
        **{m: LER for m in MODELOS_RESTAURANTE},
        "rest.comanda": ALTERAR, "rest.comanda_item": ALTERAR, "rest.pagamento": CRIAR}),
    "Gerente": (15, "Vê tudo do restaurante, cancela, estorna e acompanha os números.", {m: TUDO for m in MODELOS_RESTAURANTE}),
}


def _grupo(conn, categoria: str, nome: str, nivel: int, descricao: str = "", padrao: bool = False) -> tuple[uuid.UUID, bool]:
    r = conn.execute("SELECT id FROM acesso_grupo WHERE categoria = %s AND nome = %s", (categoria, nome)).fetchone()
    if r:
        return r[0], False
    gid = uuid7()
    conn.execute("INSERT INTO acesso_grupo (id, nome, categoria, nivel, descricao, sistema, padrao) VALUES (%s,%s,%s,%s,%s,true,%s)",
                 (gid, nome, categoria, nivel, descricao or None, padrao))
    return gid, True


def _dar_a_todos(conn, gid) -> None:
    """Quem já existe (e não é administrador) entra no grupo recém-criado: o sistema continua igual para todo mundo."""
    conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) SELECT %s, id FROM core_user WHERE ativo AND NOT is_admin "
                 "ON CONFLICT DO NOTHING", (gid,))


def _permissoes(conn, gid, tabela: dict) -> None:
    for modelo, (r, w, c, u) in tabela.items():
        conn.execute("INSERT INTO acesso_permissao (id, grupo_id, model, perm_read, perm_write, perm_create, perm_unlink) "
                     "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (grupo_id, model) DO NOTHING",
                     (uuid7(), gid, modelo, bool(r), bool(w), bool(c), bool(u)))


def garantir(conn, apps: list[tuple[str, str]]) -> dict:
    """``apps``: [(chave, nome)] dos aplicativos instalados. Idempotente."""
    feitos = {"grupos": 0}
    try:
        conn.execute("SELECT 1 FROM acesso_grupo LIMIT 1")
    except Exception:  # noqa: BLE001 — banco sem a migração
        return feitos
    with conn.transaction():
        for chave, nome in apps:
            usuario, novo_u = _grupo(conn, chave, "Usuário", 10, f"Usa o aplicativo {nome}.", padrao=True)
            admin, novo_a = _grupo(conn, chave, "Administrador", 20, f"Administra o aplicativo {nome}.")
            if novo_u:
                _dar_a_todos(conn, usuario)
                feitos["grupos"] += 1
            if novo_a:
                conn.execute("INSERT INTO acesso_grupo_implica (grupo_id, implica_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (admin, usuario))
                feitos["grupos"] += 1
            if chave == "restaurante":
                _restaurante(conn, usuario, admin)
    return feitos


def _restaurante(conn, usuario, admin) -> None:
    pleno = {m: TUDO for m in MODELOS_RESTAURANTE}
    ja = conn.execute("SELECT 1 FROM acesso_permissao WHERE grupo_id = %s LIMIT 1", (usuario,)).fetchone()
    if not ja:                                   # o "Usuário" de antes tinha tudo; com papéis, as permissões passam a existir
        _permissoes(conn, usuario, pleno)
        _permissoes(conn, admin, pleno)
    for nome, (nivel, descricao, tabela) in PAPEIS_RESTAURANTE.items():
        gid, novo = _grupo(conn, "restaurante", nome, nivel, descricao)
        if novo:
            _permissoes(conn, gid, tabela)
            if nome == "Gerente":
                conn.execute("INSERT INTO acesso_grupo_implica (grupo_id, implica_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (gid, usuario))


def grupos_padrao_para_novo_usuario(conn, user_id) -> None:
    conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) SELECT id, %s FROM acesso_grupo WHERE padrao AND ativo "
                 "AND NOT EXISTS (SELECT 1 FROM acesso_usuario_grupo WHERE user_id = %s) ON CONFLICT DO NOTHING", (user_id, user_id))

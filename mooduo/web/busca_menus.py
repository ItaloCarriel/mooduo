"""Busca de apps e menus da home (estilo Odoo, ``/`` da paleta de comandos).

Fonte única: a lista sai dos mesmos ``apps`` que montam a grade e a barra (``render()`` em ``app.py``) e passa pelos
mesmos recortes do menu do app aberto (``menus_finais``) e pelo filtro de ``ADMIN_MENUS``/``DEV_MENUS`` que a barra
aplica no ``base.html``. Assim a busca nunca mostra o que a pessoa não vê na barra, e a reorganização de menus aparece
nela sem retrabalho.

Formato de cada item (lista pronta para ``tojson``)::

    {"tipo": "app",  "key": "financeiro", "nome": "Financeiro", "caminho": ["Financeiro"], "href": "/financeiro/painel"}
    {"tipo": "menu", "key": "financeiro", "nome": "DRE", "caminho": ["Financeiro", "Relatórios", "DRE"],
     "href": "/financeiro/relatorios/dre"}

Primeiro vêm os apps (na ordem da grade), depois os menus (na ordem da barra de cada app). ``key`` é a chave do app
dono do item (para o ícone); ``caminho`` já traz os rótulos personalizados; ``href`` é o mesmo da barra (com
``?app=`` quando a tela é de outro módulo). O casamento do texto (aproximado, como o ``fuzzyLookup`` do Odoo) fica no
navegador.
"""

from __future__ import annotations

import logging

log = logging.getLogger("mooduo.web.busca_menus")


def _app_mod():
    from . import app as A      # importado na hora: app.py importa este arquivo

    return A


class _GruposDoUsuario:
    """``tem_grupo`` do ``Acesso`` com uma consulta só (grupos da pessoa, com os implicados), carregada na primeira
    pergunta. Só é usado para quem não é administrador: ``_menus_do_perfil`` devolve o menu inteiro ao administrador."""

    def __init__(self, user_id):
        self.user_id = user_id
        self._pares: set[tuple[str, str]] | None = None

    def _carregar(self) -> set[tuple[str, str]]:
        if self._pares is None:
            from .. import db

            with db.init_pool().connection() as conn:
                rows = conn.execute(
                    """WITH RECURSIVE g(id) AS (
                         SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s
                         UNION SELECT i.implica_id FROM acesso_grupo_implica i JOIN g ON g.id = i.grupo_id)
                       SELECT a.categoria, a.nome FROM g JOIN acesso_grupo a ON a.id = g.id WHERE a.ativo""",
                    (self.user_id,)).fetchall()
            self._pares = {(c, n) for c, n in rows}
        return self._pares

    def tem_grupo(self, categoria: str, nome: str | None = None) -> bool:
        return any(c == categoria and (nome is None or n == nome) for c, n in self._carregar())


def _regras_em_lote(user_id) -> dict:
    """Personalização de menus (``/conta/menus``) de todos os apps numa consulta: {app_key: {chave: (rótulo, posição,
    oculto)}}, no mesmo formato de ``_regras_do_menu``."""
    from .. import db

    try:
        with db.init_pool().connection() as conn:
            rows = conn.execute(
                "SELECT app_key, chave, rotulo, posicao, oculto FROM settings_menu_usuario WHERE user_id=%s",
                (user_id,)).fetchall()
    except Exception:  # noqa: BLE001 — banco ainda sem a tabela
        return {}
    saida: dict = {}
    for app_key, chave, rotulo, posicao, oculto in rows:
        saida.setdefault(app_key, {})[chave] = (rotulo, posicao, bool(oculto))
    return saida


def menus_finais(ctx: dict, app: dict, *, regras: dict | None = None, acesso=None) -> list:
    """Menu do app como a barra mostra: sem as tabelas de administração e a parte contábil para quem não tem o perfil,
    com a personalização da pessoa (renomear, ocultar, reordenar) e com ``?app=`` nos itens de outro módulo.

    ``regras`` (de ``_regras_em_lote``) e ``acesso`` (algo com ``tem_grupo``) evitam consultas repetidas quando a
    função roda para todos os apps; sem eles, ela consulta o banco como a barra sempre fez. O filtro de
    ``ADMIN_MENUS``/``DEV_MENUS`` não entra aqui: a barra o aplica no ``base.html`` e a busca, em ``itens_busca``."""
    A = _app_mod()
    ca = {**app, "menus": A._menus_do_perfil(ctx, app, acesso)}
    if regras is None:
        menus = A._menus_do_usuario(ctx["user"]["id"], ca)
    else:
        r = regras.get(app["key"])
        menus = A._aplicar_menu(ca["menus"], r) if r else ca["menus"]
    return A._menus_no_app({**ca, "menus": menus})


def visivel_na_barra(ctx: dict, label: str) -> bool:
    """O mesmo teste do ``base.html`` para os itens de topo da barra (ADMIN_MENUS e DEV_MENUS)."""
    A = _app_mod()
    user = ctx["user"]
    return (bool(user.get("is_admin")) or label not in A.ADMIN_MENUS) and (
        bool(user.get("is_developer")) or label not in A.DEV_MENUS)


def _folhas(caminho: list, label: str, href):
    """Percorre o item (e os submenus, em qualquer profundidade, como o nível extra do ``dentro_de``)."""
    if isinstance(href, str):
        yield [*caminho, label], href
    elif isinstance(href, (list, tuple)):
        for sl, sh in href:
            yield from _folhas([*caminho, label], sl, sh)


def itens_busca(ctx: dict | None, apps: list | None) -> list[dict]:
    """Apps e menus que a pessoa vê, para a busca da home e do Ctrl+K (formato no topo do arquivo).

    ``apps`` é o ``data["apps"]`` de ``render()`` (já filtrado por módulo, ramo, grupos e ``dentro_de``). Ficam fora
    os apps "Em breve" e os sem endereço; os menus passam por ``menus_finais`` e pelo filtro de topo da barra, e um
    endereço repetido aparece uma vez só (o primeiro). Custo: no máximo duas consultas (a personalização de todos os
    apps e, para quem não é administrador, os grupos)."""
    if not ctx or not apps:
        return []
    user = ctx["user"]
    prontos = [a for a in apps if a.get("ready") and a.get("href")]
    regras = _regras_em_lote(user["id"])
    acesso = None if user.get("is_admin") else _GruposDoUsuario(user["id"])
    itens: list[dict] = [{"tipo": "app", "key": a["key"], "nome": a["name"], "caminho": [a["name"]], "href": a["href"]}
                         for a in prontos]
    vistos: set[str] = set()
    for a in prontos:
        if not a.get("menus"):
            continue
        try:
            menus = menus_finais(ctx, a, regras=regras, acesso=acesso)
        except Exception:  # noqa: BLE001 — um app com problema não derruba a home
            log.exception("busca da home: menus de %s", a.get("key"))
            continue
        for label, href in menus:
            if not visivel_na_barra(ctx, label):
                continue
            for caminho, h in _folhas([a["name"]], label, href):
                if h in vistos:
                    continue
                vistos.add(h)
                itens.append({"tipo": "menu", "key": a["key"], "nome": caminho[-1], "caminho": caminho, "href": h})
    return itens

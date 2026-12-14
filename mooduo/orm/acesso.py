"""Controle de acesso por grupos, no modelo do Odoo.

* **Grupos** (``acesso_grupo``) por aplicativo, com níveis que se herdam (Administrador implica Usuário). Cada usuário
  pertence a vários grupos; vale a união dos grupos dele e dos que eles implicam.
* **Permissões por modelo** (``acesso_permissao``, o ``ir.model.access``): ler, alterar, criar e arquivar. Vale o OU entre
  os grupos do usuário. Modelo sem nenhuma permissão cadastrada fica aberto aos usuários internos.
* **Regras de registro** (``acesso_regra``, o ``ir.rule``): um filtro tipado. Regra **global** (sem grupo) vale para todos e
  se soma (E); as regras **de grupo** só valem para quem está no grupo e entre elas vale o OU.
* Administrador (``core_user.is_admin``) e o sistema (sem usuário: semente, relay, testes) passam por tudo.

A leitura é carregada uma vez por ``Environment`` e descartada quando uma regra, permissão ou grupo muda.
"""

from __future__ import annotations

import json
import logging

from .domain import Filter, Node, Raw
from .env import AccessError

log = logging.getLogger("mooduo.acesso")

PERMS = ("read", "write", "create", "unlink")
VERBO = {"read": "ver", "write": "alterar", "create": "criar", "unlink": "arquivar"}
_TEM_TABELAS = False


def _tabelas(conn) -> bool:
    global _TEM_TABELAS
    if _TEM_TABELAS:
        return True
    _TEM_TABELAS = bool(conn.execute("SELECT to_regclass('acesso_grupo') IS NOT NULL AND to_regclass('acesso_regra') IS NOT NULL").fetchone()[0])
    return _TEM_TABELAS


class Acesso:
    def __init__(self, env):
        self.env = env
        self._ok = False
        self.super = True
        self.portal = False
        self.grupos: set = set()
        self.categorias_do_usuario: set[str] = set()
        self.categorias_existentes: set[str] = set()
        self._perm: dict[str, list[tuple]] = {}
        self._regras: dict[str, list[tuple]] = {}
        self._arquivando = 0
        self._interno = 0
        self._sistema = 0

    # -- carga --------------------------------------------------------------------
    def _carregar(self) -> None:
        if self._ok:
            return
        self._ok = True
        env = self.env
        self.super = env.user_id is None
        self.portal = False
        if not self.super:
            try:
                r = env.conn.execute("SELECT is_admin, portal FROM core_user WHERE id=%s AND ativo",
                                     (env.user_id,)).fetchone()
            except Exception:  # noqa: BLE001 — banco sem a coluna portal (migração do chat do portal)
                r = env.conn.execute("SELECT is_admin, false FROM core_user WHERE id=%s AND ativo",
                                     (env.user_id,)).fetchone()
            self.super = bool(r and r[0])         # usuário inexistente ou desativado: sem grupos, não é administrador
            self.portal = bool(r and r[1]) and not self.super
        if self.super:
            return
        if not _tabelas(env.conn):
            self.super = True                     # banco ainda sem as tabelas: nada é restringido
            return
        conn = env.conn
        ids = [r[0] for r in conn.execute(
            """WITH RECURSIVE g(id) AS (
                 SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s
                 UNION SELECT i.implica_id FROM acesso_grupo_implica i JOIN g ON g.id = i.grupo_id)
               SELECT a.id FROM g JOIN acesso_grupo a ON a.id = g.id WHERE a.ativo""", (env.user_id,)).fetchall()]
        self.grupos = set(ids)
        cats = conn.execute("SELECT id, categoria FROM acesso_grupo WHERE ativo").fetchall()
        self.categorias_existentes = {c for _i, c in cats}
        self.categorias_do_usuario = {c for i, c in cats if i in self.grupos}
        for model, g, r, w, c, u in conn.execute(
                "SELECT model, grupo_id, perm_read, perm_write, perm_create, perm_unlink FROM acesso_permissao").fetchall():
            self._perm.setdefault(model, []).append((g, r, w, c, u))
        for model, g, dom, r, w, c, u in conn.execute(
                "SELECT model, grupo_id, dominio, perm_read, perm_write, perm_create, perm_unlink FROM acesso_regra WHERE ativo").fetchall():
            self._regras.setdefault(model, []).append((g, dom, r, w, c, u))

    # -- consultas ----------------------------------------------------------------
    def e_super(self) -> bool:
        self._carregar()
        return self.super

    def pode(self, model: str, perm: str) -> bool:
        self._carregar()
        if self.portal and not model.startswith("msg."):
            return False                           # portal (cliente externo): só o chat, nenhum cadastro do sistema
        if self.super or self._sistema or (self._interno and perm == "read"):
            return True
        linhas = self._perm.get(model)
        if not linhas:
            return True                            # modelo sem permissões cadastradas: aberto aos usuários internos
        if perm == "write" and self._arquivando:               # arquivar grava "ativo = falso": vale a permissão de arquivar
            perm = "unlink"
        i = 1 + PERMS.index(perm)
        return any(l[i] and l[0] in self.grupos for l in linhas)

    def sistema(self):
        """Ganchos e efeitos automáticos (outbox, sincronia do cardápio, parceiro automático) rodam como o sistema: não dependem
        do que a pessoa pode ver, senão salvar um produto falharia só porque ela não lê os pratos."""
        import contextlib

        @contextlib.contextmanager
        def ctx():
            self._sistema += 1
            try:
                yield
            finally:
                self._sistema -= 1

        return ctx()

    def interno(self):
        """Dentro do bloco, ler cadastros ligados (grades, relações) não pede permissão: fazem parte do registro."""
        import contextlib

        @contextlib.contextmanager
        def ctx():
            self._interno += 1
            try:
                yield
            finally:
                self._interno -= 1

        return ctx()

    def arquivando(self):
        """Dentro do bloco, o "alterar" que o arquivamento faz vale como "arquivar"."""
        import contextlib

        @contextlib.contextmanager
        def ctx():
            self._arquivando += 1
            try:
                yield
            finally:
                self._arquivando -= 1

        return ctx()

    def exigir(self, model: str, perm: str) -> None:
        if not self.pode(model, perm):
            from .registry import registry

            cls = registry.get(model)
            nome = (getattr(cls, "_description", None) or model).lower()
            raise AccessError(f"Você não tem permissão para {VERBO[perm]} {nome}. Peça ao administrador o acesso.")

    def app_visivel(self, chave: str) -> bool:
        """O aplicativo aparece se o usuário está em algum grupo dele; aplicativo sem grupos cadastrados fica aberto."""
        self._carregar()
        if self.portal:
            return chave == "chat"                 # portal só enxerga o Chat
        return self.super or chave not in self.categorias_existentes or chave in self.categorias_do_usuario

    def tem_grupo(self, categoria: str, nome: str | None = None) -> bool:
        self._carregar()
        if self.super:
            return True
        rows = self.env.conn.execute(
            "SELECT 1 FROM acesso_grupo WHERE ativo AND categoria = %s AND (%s::text IS NULL OR nome = %s) AND id = ANY(%s::uuid[]) LIMIT 1",
            (categoria, nome, nome, list(self.grupos))).fetchone()
        return bool(rows)

    # -- regras de registro ---------------------------------------------------------
    def dominio(self, cls, perm: str) -> Node:
        self._carregar()
        if self.super or self._sistema:
            return Filter.TRUE
        regras = self._regras.get(cls._name)
        if not regras:
            return Filter.TRUE
        i = 2 + PERMS.index(perm)
        globais, de_grupo = [], []
        for g, dom, *flags in regras:
            if not flags[i - 2]:
                continue
            if g is None:
                globais.append(dom)
            elif g in self.grupos:
                de_grupo.append(dom)
        partes = [self._node(cls, d) for d in globais]
        if de_grupo:
            partes.append(Filter.or_(*[self._node(cls, d) for d in de_grupo]))
        return Filter.and_(*partes) if partes else Filter.TRUE

    def _node(self, cls, texto: str) -> Node:
        from .domain import DomainError
        from .safe_api import parse_domain

        try:
            return parse_domain(json.loads(texto or "[]"), self.env, cls)
        except (ValueError, DomainError, TypeError) as exc:            # regra quebrada nunca abre o acesso
            log.warning("regra de acesso inválida em %s: %s", cls._name, exc)
            return Raw("false", ())


def limpar(env) -> None:
    env.__dict__.pop("_acesso", None)


def _depois_de_gravar(records, action) -> None:
    nome = getattr(records, "_name", "")
    if nome.startswith("acesso.") or nome == "core.user":
        limpar(records.env)


def instalar() -> None:
    from .registry import post_write_hooks

    if _depois_de_gravar not in post_write_hooks:
        post_write_hooks.append(_depois_de_gravar)

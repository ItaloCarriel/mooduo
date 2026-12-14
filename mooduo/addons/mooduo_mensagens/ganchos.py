"""Ganchos do ORM do módulo. Aqui: os métodos de mixin (``rec.nota(...)`` etc.) nos modelos com ``_mensagens = True``,
ligados quando o modelo carrega (o Serviços pode carregar depois deste módulo)."""

from __future__ import annotations

from mooduo.orm.registry import env_open_hooks, registry

_vistos: dict = {"chave": None}


def _ligar_campo_portal() -> None:
    """``portal`` no core.user: cliente externo que entra só no chat (migração 0008)."""
    from mooduo.orm import fields

    usuario = registry.get("core.user") if "core.user" in registry else None
    if usuario is not None and "portal" not in usuario._fields:
        usuario._add_field("portal", fields.Boolean(
            "Usuário do portal", default=False,
            help="Cliente externo: entra só no chat e fala com a equipe por mensagem direta. "
                 "Não vê canais nem o restante do sistema."))


def ligar_metodos(_conn=None) -> None:
    from . import servico as SV

    _ligar_campo_portal()

    chave = (len(registry), len(SV.METODOS), len(SV.CAMPOS))
    if chave == _vistos["chave"]:
        return
    _vistos["chave"] = chave
    SV._instalar_metodos()


def instalar() -> None:
    if ligar_metodos not in env_open_hooks:
        env_open_hooks.append(ligar_metodos)


instalar()

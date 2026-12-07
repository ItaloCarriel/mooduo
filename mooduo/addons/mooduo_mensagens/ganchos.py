"""Ganchos do ORM do módulo. Aqui: os métodos de mixin (``rec.nota(...)`` etc.) nos modelos com ``_mensagens = True``,
ligados quando o modelo carrega (o Serviços pode carregar depois deste módulo)."""

from __future__ import annotations

from mooduo.orm.registry import env_open_hooks, registry

_vistos: dict = {"chave": None}


def ligar_metodos(_conn=None) -> None:
    from . import servico as SV

    chave = (len(registry), len(SV.METODOS), len(SV.CAMPOS))
    if chave == _vistos["chave"]:
        return
    _vistos["chave"] = chave
    SV._instalar_metodos()


def instalar() -> None:
    if ligar_metodos not in env_open_hooks:
        env_open_hooks.append(ligar_metodos)


instalar()

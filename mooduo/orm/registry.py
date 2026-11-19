"""Registro global de modelos e ganchos pós-escrita."""

from __future__ import annotations

from typing import Callable


class Registry(dict):
    def get(self, name):  # type: ignore[override]
        try:
            return self[name]
        except KeyError:
            raise KeyError(f"modelo {name!r} não está registrado (módulo instalado?)") from None


registry: Registry = Registry()

# Ganchos chamados na MESMA transação após create/write: fn(recordset, action)
# O mooduo_sync registra aqui o gravador da outbox.
post_write_hooks: list[Callable] = []

# Ganchos chamados ANTES de gravar um write: fn(recordset, vals). O mooduo_studio usa para guardar quais
# registros passavam no filtro "antes da atualização" das regras de automação.
pre_write_hooks: list[Callable] = []

# Chamados ao abrir cada transação de ambiente: fn(conn). O mooduo_studio usa para
# recarregar campos/modelos criados pela interface em outro processo.
env_open_hooks: list[Callable] = []
# Rodam no fim da transação, antes do commit (só se não houve erro): ex. publicar a fatura de linhas alteradas.
env_close_hooks: list[Callable] = []

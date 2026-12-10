"""Visibilidade das opções operacionais na ficha de Produto."""
from __future__ import annotations

from ..addons.mooduo_core import segmentos
from ..modules.installer import instalados


def adequar(env, root):
    """Use a mesma arquitetura na tela e no POST, sem tocar nos campos do modelo.

    As marcas ficam no XML original para heranças e inspeção no Studio.
    A poda só acontece depois de resolver as visões, com a empresa ativa
    da tela (a mesma regra que liga ou desliga os módulos nos menus).
    """
    ativos = instalados(env.conn) - segmentos.desligados(env.conn, env.company_id)

    def podar(pai):
        tinha_filhos = bool(len(pai))
        for no in list(pai):
            exige = (no.get("produto_modulos") or "").split(",")
            if no.get("produto_legado") == "1" or (exige[0] and not ativos.intersection(exige)):
                pai.remove(no)
                continue
            mudou = podar(no)
            # Só retira contêineres esvaziados por este recorte, não âncoras do Studio.
            if mudou and no.tag in {"group", "page", "notebook"} and len(no) == 0:
                pai.remove(no)
        return tinha_filhos and not len(pai)

    podar(root)
    return root

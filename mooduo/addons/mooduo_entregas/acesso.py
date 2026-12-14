"""Quem faz o quê no app Entregas e se o app vale para a empresa ativa.

* Usuário (grupo "Entregas › Usuário"): vê, registra as quantidades por item, preenche o frete e conclui.
* Administrador ("Entregas › Administrador", que inclui o Usuário): também cancela e reabre.

Os dois grupos nascem pelo ``mooduo_settings.acesso_padrao`` quando o módulo é instalado; quem já usava o sistema entra
no Usuário (ninguém perde acesso). Sem o app instalado ou ligado para a empresa, nada aqui restringe: o carrinho
continua como sempre foi em Vendas e Compras.
"""

from __future__ import annotations

CATEGORIA = "entregas"
MODULO = "mooduo_entregas"


def instalado(conn) -> bool:
    if not conn.execute("SELECT to_regclass('mooduo_module_state') IS NOT NULL").fetchone()[0]:
        return False                                   # banco sem a tabela de módulos (sem quebrar a transação)
    return bool(conn.execute("SELECT 1 FROM mooduo_module_state WHERE name = %s AND state = 'installed'",
                             (MODULO,)).fetchone())


def ligado(conn, company_id) -> bool:
    """O app está instalado e ligado para a empresa (Configurações › Módulos por empresa)."""
    if not instalado(conn):
        return False
    from ..mooduo_core import segmentos

    return MODULO not in segmentos.desligados(conn, company_id)


def ligado_no_env(env) -> bool:
    return ligado(env.conn, env.company_id)


def pode_registrar(env) -> bool:
    """Registrar quantidades, frete e concluir: quem vê o app (está em algum grupo de Entregas)."""
    return env.acesso.app_visivel(CATEGORIA)


def pode_cancelar(env) -> bool:
    """Cancelar e reabrir: só o Administrador de Entregas (e o administrador do sistema)."""
    return env.acesso.tem_grupo(CATEGORIA, "Administrador")


def conferir(env, acao: str) -> None:
    """Recusa a ação do carrinho quando o app está ligado e a pessoa não tem o grupo. ``acao``: registrar, concluir,
    cancelar ou reabrir. Sem o app, não faz nada (o carrinho segue a regra de Vendas e Compras)."""
    from ..mooduo_fatura.servico import FaturaErro

    if not ligado_no_env(env):
        return
    if acao in ("cancelar", "reabrir"):
        if not pode_cancelar(env):
            raise FaturaErro("Só o Administrador de Entregas cancela ou reabre. Peça a quem administra o app.")
    elif not pode_registrar(env):
        raise FaturaErro("Você não tem acesso ao app Entregas. Peça a quem administra o sistema.")

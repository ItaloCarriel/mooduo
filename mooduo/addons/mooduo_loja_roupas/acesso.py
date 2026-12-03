"""Quem vê as vendas da loja de roupas (histórico do cliente e relatórios).

Modelos, grade e variações são cadastros: a permissão por modelo (``acesso_permissao``) já decide ver, alterar, criar e
arquivar. Histórico e relatórios não são cadastros (são consultas sobre as faturas), então a tela pergunta aqui:

* administrador do sistema e o próprio sistema: sim;
* aplicativo sem grupos cadastrados (banco antigo): sim, como o resto do Mooduo;
* grupo Usuário ou Administrador da loja (o Administrador implica o Usuário) ou o papel Vendedor: sim;
* só o papel Estoquista (ou nenhum grupo da loja): não.
"""

from __future__ import annotations

APP = "loja_roupas"
GRUPOS_VENDAS = ("Usuário", "Vendedor")


def pode_ver_vendas(acesso) -> bool:
    """``acesso``: o ``mooduo.orm.acesso.Acesso`` do usuário (``env.acesso`` ou um montado com conexão e usuário)."""
    if acesso.e_super():
        return True
    if APP not in acesso.categorias_existentes:
        return True
    return any(acesso.tem_grupo(APP, nome) for nome in GRUPOS_VENDAS)


def exigir_vendas(env) -> None:
    from mooduo.orm import AccessError

    if not pode_ver_vendas(env.acesso):
        raise AccessError("Você não tem permissão para ver as vendas da loja (histórico e relatórios). "
                          "Peça ao administrador o acesso.")

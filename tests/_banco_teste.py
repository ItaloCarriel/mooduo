"""Trava do nome do banco de teste: a sessão do pytest faz DROP DATABASE nele (e no ``<nome>_cloud``).

Os nomes precisam começar com ``mooduo_test`` e não podem ser os bancos principais (``mooduo``, ``mooduo_cloud``
ou os de MOODUO_DB_NAME/MOODUO_CLOUD_DB_NAME). O conftest sobrescreve essas duas variáveis com o banco de teste;
os valores originais ficam guardados em ``_MOODUO_ORIG_*`` para que subprocessos (xdist, pytest aninhado) leiam os
nomes verdadeiros e não confundam o banco de teste com um principal.
"""

from __future__ import annotations

import os

PREFIXO_BANCO_TESTE = "mooduo_test"
_VARS_PRINCIPAIS = ("MOODUO_DB_NAME", "MOODUO_CLOUD_DB_NAME")

for _var in _VARS_PRINCIPAIS:
    os.environ.setdefault("_MOODUO_ORIG_" + _var, os.environ.get(_var, ""))

BANCOS_PROTEGIDOS = frozenset(
    {"mooduo", "mooduo_cloud"} | {v for var in _VARS_PRINCIPAIS if (v := os.environ["_MOODUO_ORIG_" + var])}
)


def e_banco_de_teste(nome: str) -> bool:
    return nome.startswith(PREFIXO_BANCO_TESTE) and nome not in BANCOS_PROTEGIDOS


def validar_nome_banco_teste(nome: str) -> str:
    if len((nome + "_cloud").encode()) > 63:  # o PostgreSQL corta nomes em 63 bytes: nó e nuvem virariam o mesmo banco
        raise RuntimeError(f"Banco de teste {nome!r} recusado: nome longo demais (máximo 57 bytes).")
    for alvo in (nome, nome + "_cloud"):
        if not e_banco_de_teste(alvo):
            raise RuntimeError(
                f"Banco de teste {alvo!r} recusado (vem de MOODUO_TEST_DB_NAME, padrão {PREFIXO_BANCO_TESTE!r}): "
                f"precisa começar com {PREFIXO_BANCO_TESTE!r} e não pode ser um banco principal "
                f"({', '.join(sorted(BANCOS_PROTEGIDOS))})."
            )
    return nome


def nome_banco_teste() -> str:
    return validar_nome_banco_teste(os.environ.get("MOODUO_TEST_DB_NAME", PREFIXO_BANCO_TESTE))

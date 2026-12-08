"""Trava do nome do banco de teste: a sessão do pytest faz DROP DATABASE nele (e no ``<nome>_cloud``).

Os nomes precisam começar com ``mooduo_test`` e não podem ser os bancos principais (``mooduo``, ``mooduo_cloud``
ou os de MOODUO_DB_NAME/MOODUO_CLOUD_DB_NAME). O conftest sobrescreve essas duas variáveis com o banco de teste;
os valores originais ficam guardados em ``_MOODUO_ORIG_*`` para que subprocessos (xdist, pytest aninhado) leiam os
nomes verdadeiros e não confundam o banco de teste com um principal.

O papel do banco também é só de teste (``papel_banco_teste``): o bootstrap faz ALTER ROLE no papel configurado,
por isso ``mooduo_app`` e os outros papéis de produção são recusados antes de qualquer conexão.
"""

from __future__ import annotations

import os
import re

PREFIXO_BANCO_TESTE = "mooduo_test"
_VARS_PRINCIPAIS = ("MOODUO_DB_NAME", "MOODUO_CLOUD_DB_NAME")
_VARS_PAPEIS = ("MOODUO_DB_USER", "MOODUO_CLOUD_DB_USER")

for _var in _VARS_PRINCIPAIS + _VARS_PAPEIS:
    os.environ.setdefault("_MOODUO_ORIG_" + _var, os.environ.get(_var, ""))

BANCOS_PROTEGIDOS = frozenset(
    {"mooduo", "mooduo_cloud"} | {v for var in _VARS_PRINCIPAIS if (v := os.environ["_MOODUO_ORIG_" + var])}
)
_PAPEIS_FIXOS = frozenset({"mooduo_app", "mooduo_cloud", "postgres"})
_VARS_URL_ADMIN = ("MOODUO_TEST_ADMIN_DATABASE_URL", "MOODUO_ADMIN_DATABASE_URL")


def _usuario_da_url(url: str) -> str:
    """Usuário de uma URL/DSN do PostgreSQL, só lendo o texto (não conecta). Sem usuário na URL, o mesmo padrão
    da libpq: PGUSER e depois o login do sistema."""
    if not url:
        return ""
    import getpass

    from psycopg.conninfo import conninfo_to_dict

    try:
        usuario = str(conninfo_to_dict(url).get("user") or "")
    except Exception:  # noqa: BLE001 — URL inválida: a conexão falha depois com a mensagem do psycopg
        return ""
    if usuario:
        return usuario
    try:
        return os.environ.get("PGUSER") or getpass.getuser()
    except Exception:  # noqa: BLE001 — sem login no sistema (container sem /etc/passwd): nada a acrescentar
        return ""


def papeis_protegidos() -> frozenset[str]:
    """Papéis que os testes nunca usam: o bootstrap (mooduo.db.bootstrap) faz ALTER ROLE ... PASSWORD NOSUPERUSER no
    papel configurado. Com o papel de produção trocaria a senha dele; com o superusuário da URL de admin, tiraria o
    SUPERUSER do próprio servidor."""
    return _PAPEIS_FIXOS | {
        v for var in _VARS_PAPEIS if (v := os.environ.get("_MOODUO_ORIG_" + var, ""))
    } | {v for var in _VARS_URL_ADMIN if (v := _usuario_da_url(os.environ.get(var, "")))}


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


def papel_banco_teste() -> tuple[str, str]:
    """Usuário e senha do papel de teste (MOODUO_TEST_DB_USER/MOODUO_TEST_DB_PASSWORD), sem abrir conexão.

    Recusa quando faltam as variáveis, quando a senha tem espaço, aspas, barra invertida ou quebra de linha (o DSN do
    app não as escapa) ou quando o papel é um dos protegidos (``mooduo_app``, ``mooduo_cloud``,
    ``postgres``, o de MOODUO_DB_USER/MOODUO_CLOUD_DB_USER de antes do conftest ou o usuário da URL de admin).
    """
    usuario = os.environ.get("MOODUO_TEST_DB_USER", "").strip()
    senha = os.environ.get("MOODUO_TEST_DB_PASSWORD", "")
    if not usuario or not senha:
        raise RuntimeError(
            "Papel de teste não configurado: defina MOODUO_TEST_DB_USER e MOODUO_TEST_DB_PASSWORD (no .env, por "
            "exemplo mooduo_test). Os testes não usam o papel de produção."
        )
    if re.search(r"[\s'\"\\]", senha):
        # O DSN do app (mooduo.config.Settings.app_dsn) monta "password=<senha>" sem aspas: espaço, aspas ou barra
        # invertida quebram o DSN ou mudam o que a libpq lê.
        raise RuntimeError(
            "Senha do papel de teste recusada (vem de MOODUO_TEST_DB_PASSWORD): a senha do papel de teste não pode "
            "ter espaço, quebra de linha, aspas ou barra invertida. Gere outra só com letras, números e símbolos "
            "como - _ . ~ e atualize o papel e o .env."
        )
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", usuario):
        raise RuntimeError(
            f"Papel de teste {usuario!r} recusado (vem de MOODUO_TEST_DB_USER): use só letras minúsculas, números e _ "
            "(até 63), por exemplo mooduo_test."
        )
    protegidos = papeis_protegidos()
    if usuario in protegidos:
        raise RuntimeError(
            f"Papel de teste {usuario!r} recusado (vem de MOODUO_TEST_DB_USER): é um papel de produção ou o "
            f"superusuário ({', '.join(sorted(protegidos))}). Use um papel só de teste, por exemplo mooduo_test."
        )
    return usuario, senha

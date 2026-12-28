"""Verificação de presença real; importar o modelo não instala seu módulo."""


def modulo_instalado(conn, nome: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM mooduo_module_state WHERE name=%s AND state='installed'",
        (nome,),
    ).fetchone())

"""Registro atômico de retirada/redução na camada ORM, somente no laboratório.

Não é um mecanismo antifraude contra quem controla o banco. Ainda não cobre
SQL externo, sincronização, nem a coleta de motivo pelo checkout.
"""
from mooduo.orm import AccessError
from mooduo.uuid7 import uuid7


def travar_venda(env, venda_id):
    venda = env.conn.execute(
        "SELECT estado FROM pos_venda WHERE id=%s AND company_id=%s FOR UPDATE",
        (venda_id, env.company_id),
    ).fetchone()
    if not venda:
        raise AccessError("Venda inexistente ou de outra empresa.")
    return venda[0]


def contexto(item):
    """Trava venda antes da linha (mesma ordem da finalização), recarrega sob lock."""
    env = item.env
    item.ensure_one()
    row = env.conn.execute(
        "SELECT venda_id FROM pos_venda_item WHERE id=%s AND company_id=%s",
        (item.id, env.company_id),
    ).fetchone()
    if not row:
        raise AccessError("Item inexistente ou de outra empresa.")
    if travar_venda(env, row[0]) != "rascunho":
        raise AccessError("Somente itens de venda em andamento podem ser alterados.")
    locked = env.conn.execute(
        "SELECT id FROM pos_venda_item WHERE id=%s AND venda_id=%s AND company_id=%s FOR UPDATE",
        (item.id, row[0], env.company_id),
    ).fetchone()
    if not locked:
        raise AccessError("Item modificado durante a operação. Reabra a venda.")
    atual = item.browse([item.id])
    if not atual:
        raise AccessError("Item inacessível.")
    return atual


def validar_motivo(motivo):
    if motivo is not None:
        motivo = motivo.strip()
        if not 3 <= len(motivo) <= 255:
            raise ValueError("Informe um motivo de 3 a 255 caracteres.")
    return motivo


def registrar(env, codigo, antes, depois=None, *, motivo=None):
    motivo = validar_motivo(motivo)
    env.conn.execute(
        """INSERT INTO pos_auditoria_item
           (id, company_id, venda_id, item_id, produto_id, usuario_id, operacao,
            quantidade_anterior, quantidade_nova, subtotal_anterior, subtotal_novo, motivo)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (uuid7(), env.company_id, antes["venda_id"], antes["id"], antes["produto_id"], env.user_id,
         codigo, antes["quantidade"], depois.quantidade if depois else 0,
         antes["subtotal"], depois.subtotal if depois else 0, motivo),
    )


def resumo_descarte(env, venda_id):
    return env.conn.execute(
        """SELECT count(*), COALESCE(sum(subtotal), 0) FROM pos_venda_item
           WHERE venda_id=%s AND company_id=%s""", (venda_id, env.company_id),
    ).fetchone()


def registrar_descarte(env, venda_id, estado, resumo, motivo=None):
    env.conn.execute(
        """INSERT INTO pos_auditoria_descarte
           (id, company_id, venda_id, usuario_id, estado_anterior, linhas, subtotal_itens, motivo)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (uuid7(), env.company_id, venda_id, env.user_id, estado, resumo[0], resumo[1],
         validar_motivo(motivo)),
    )

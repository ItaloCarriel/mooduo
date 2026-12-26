"""Guarda de desconto manual: exclusivamente no laboratório de direitos operacionais."""
from dataclasses import asdict
from decimal import Decimal, ROUND_HALF_UP

from psycopg.types.json import Jsonb

from mooduo.addons.mooduo_core.desconto import checar_limite_desconto
from mooduo.orm import AccessError
from mooduo.orm.operacoes import exigir_no_lab, permitido
from mooduo.uuid7 import uuid7

from .auditoria_item import validar_motivo
from .desconto_operacional import Desconto, Linha, aumentos, calcular

CAMPOS_DESCONTO = frozenset({"desconto_tipo", "desconto_percentual", "desconto_valor"})


def snapshot(env, venda_id):
    """O chamador já mantém o lock do pai; ler todos os itens da empresa, sem ACL parcial/paginação."""
    venda = env.conn.execute(
        "SELECT desconto_tipo, desconto_percentual, desconto_valor FROM pos_venda WHERE id=%s AND company_id=%s",
        (venda_id, env.company_id),
    ).fetchone()
    if not venda:
        raise AccessError("Venda inexistente ou de outra empresa.")
    linhas = env.conn.execute(
        """SELECT id, quantidade, preco_unitario, desconto_tipo, desconto_percentual, desconto_valor
           FROM pos_venda_item WHERE venda_id=%s AND company_id=%s ORDER BY id""",
        (venda_id, env.company_id),
    )
    return calcular({i: Linha((q * p).quantize(Decimal('0.01'), ROUND_HALF_UP),
                            Desconto(t or 'nenhum', pct, val)) for i, q, p, t, pct, val in linhas},
                    Desconto(venda[0] or 'nenhum', venda[1], venda[2]))


def _autoriza_limite_empresa(env):
    """Preserva a regra nativa, mas exige ator já validado e grupos ativos atuais."""
    row = env.conn.execute("SELECT is_admin FROM core_user WHERE id=%s AND ativo", (env.user_id,)).fetchone()
    if row and row[0]:
        return True
    return bool(env.conn.execute(
        """WITH RECURSIVE efetivos(id) AS (
               SELECT g.id FROM acesso_usuario_grupo ug JOIN acesso_grupo g ON g.id = ug.grupo_id
                WHERE ug.user_id = %s AND g.ativo
               UNION
               SELECT g.id FROM efetivos e JOIN acesso_grupo_implica i ON i.grupo_id = e.id
                 JOIN acesso_grupo g ON g.id = i.implica_id WHERE g.ativo
           ) SELECT 1 FROM efetivos e JOIN pos_regra_grupo r ON r.grupo_id=e.id
                WHERE r.pode_autorizar_desconto LIMIT 1""", (env.user_id,),
    ).fetchone())


def _serializar(s):
    return {"linhas": {str(k): {n: str(v) for n, v in asdict(m).items()} for k, m in s.linhas.items()},
            "total_percentual": str(s.total_percentual), "total_valor": str(s.total_valor),
            "desconto_total": str(s.desconto_total)}


def conferir(env, venda_id, antes, motivo=None):
    """O chamador usa um savepoint que inclui mutação, verificação e log."""
    depois = snapshot(env, venda_id)
    delta = aumentos(antes, depois)
    if not delta.exige_permissao:
        return
    exigir_no_lab(env, "pdv.desconto", empresa=env.company_id)
    for anterior, novo in delta.efetivos:
        checar_limite_desconto(env, novo, anterior=anterior)
    # O limite de empresa é consultado em contexto interno apenas para não
    # confundir ausência de direito de ler Configurações com ausência de limite.
    from mooduo.addons.mooduo_settings.models import get_value

    with env.acesso.sistema():
        limite = Decimal(str(get_value(env, "pdv.limite_desconto") or 0))
    if any(pct > limite for pct in delta.componentes):
        # A nova liberação e a antiga regra são cumulativas: nenhuma delas
        # substitui a permissão de conceder desconto nem o teto pessoal.
        if not permitido(env, "pdv.autorizar_desconto", empresa=env.company_id) or not _autoriza_limite_empresa(env):
            raise ValueError(f"Desconto acima de {limite}% precisa de autorização de quem pode autorizar desconto.")
    env.conn.execute(
        """INSERT INTO pos_auditoria_desconto
           (id, company_id, venda_id, usuario_id, antes, depois, motivo)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (uuid7(), env.company_id, venda_id, env.user_id, Jsonb(_serializar(antes)),
         Jsonb(_serializar(depois)), validar_motivo(motivo)),
    )

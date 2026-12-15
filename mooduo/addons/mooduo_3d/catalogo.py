"""Consultas do catálogo do Personalizador 3D.

O catálogo de uma empresa = modelos publicados globais (da Mooduo) que ela não ocultou + os publicados dela. O RLS do
banco já esconde os modelos de outras empresas; a consulta repete a regra para ficar explícita.
"""

from __future__ import annotations


def modelos_visiveis(env, q: str = "", limite: int = 200) -> list[dict]:
    env.acesso.exigir("m3d.modelo", "read")
    termo = (q or "").strip()
    rows = env.conn.execute(
        """SELECT m.id, m.nome, m.company_id IS NULL AS global, c.nome AS categoria, m.destaque,
                  m.miniatura_arquivo_id IS NOT NULL AS miniatura
             FROM m3d_modelo m
             LEFT JOIN m3d_categoria c ON c.id = m.categoria_id
            WHERE m.ativo AND m.estado = 'publicado'
              AND (m.company_id IS NULL OR m.company_id = %(cid)s)
              AND NOT EXISTS (SELECT 1 FROM m3d_modelo_oculto o
                               WHERE o.modelo_id = m.id AND o.company_id = %(cid)s AND o.ativo)
              AND (%(termo)s = '' OR m.nome ILIKE %(like)s)
            ORDER BY m.destaque DESC, m.nome, m.id
            LIMIT %(lim)s""",
        {"cid": env.company_id, "termo": termo, "like": "%" + termo.replace("%", r"\%").replace("_", r"\_") + "%",
         "lim": limite}).fetchall()
    return [{"id": r[0], "nome": r[1], "global": r[2], "categoria": r[3], "destaque": r[4], "miniatura": r[5]} for r in rows]

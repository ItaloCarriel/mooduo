"""Projeção mínima de documentos explicitamente compartilhados no portal.

Os controladores validam a sessão externa e seu vínculo (leitura) ou a
permissão administrativa (publicação/revogação) antes de chamar este serviço.
Nunca use e-mail, empresa-mãe ou permissões do usuário interno para ampliar o
escopo de leitura. A referência aleatória não substitui a autorização.
"""
from __future__ import annotations

import uuid

from psycopg import sql

from ...modules.installer import instalados
from ..mooduo_core import segmentos

# O SQL dinâmico usa exclusivamente esta lista de fontes auditadas.
_TIPOS = {
    "cotacao": ("mooduo_fatura", "venda_pedido", "Cotação", "data", ("rascunho",)),
    "venda": ("mooduo_fatura", "venda_pedido", "Pedido de venda", "data", ("confirmado", "faturado")),
    "fatura": ("mooduo_fatura", "fin_movimento", "Fatura", "data", ("lancado",)),
    "compra": ("mooduo_fatura", "compra_pedido", "Pedido de compra", "data", ("confirmado", "faturado")),
    "ordem": ("mooduo_service", "svc_ordem", "Ordem de serviço", "data_entrada", ("aberta", "fechada")),
}
_ESTADOS = {
    "rascunho": "Cotação",
    "confirmado": "Confirmado",
    "faturado": "Faturado",
    "lancado": "Emitida",
    "aberta": "Aberta",
    "fechada": "Fechada",
}


class DocumentoPortalErro(ValueError):
    """Documento não disponível para publicação no site informado."""


def _uuid(valor):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError, AttributeError):
        return None


def _escopo(env, site):
    empresa, site_id = _uuid(env.company_id), _uuid(getattr(site, "id", None))
    if not empresa or not site_id or _uuid(getattr(site, "company_id", None)) != empresa:
        return None
    row = env.conn.execute(
        "SELECT 1 FROM site_site WHERE company_id=%s AND id=%s", (empresa, site_id)
    ).fetchone()
    return (empresa, site_id) if row else None


def _filtro(tipo):
    clausula = sql.SQL("d.estado = ANY(%s) AND p.deleted_at IS NULL")
    if tipo == "fatura":
        clausula += sql.SQL(" AND d.tipo='venda' AND NOT d.estornado AND d.estorno_de IS NULL")
    elif tipo == "compra":
        clausula += sql.SQL(" AND p.eh_fornecedor")
    return clausula


def _modulos(env, empresa):
    ativos = instalados(env.conn)
    configuracao = segmentos.estado(env.conn, empresa)
    if configuracao is not None:
        ativos.difference_update(modulo for modulo, ligado in configuracao.items() if not ligado)
    return ativos


def _elegivel(tipo, modulos):
    return (
        isinstance(tipo, str) and tipo in _TIPOS and _TIPOS[tipo][0] in modulos
        and (tipo != "compra" or "mooduo_clientes" in modulos)
    )


def publicar(env, site, parceiro_id, tipo, documento_id, *, fornecedor_autorizado=False) -> str:
    """Compartilha um documento válido após autorização do controlador.

    A flag de fornecedor deve ser decisão explícita do operador autorizado,
    nunca inferida de uma conta da loja nem de um e-mail coincidente.
    """
    escopo = _escopo(env, site)
    pid, did = _uuid(parceiro_id), _uuid(documento_id)
    if (
        not escopo or not pid or not did or not _elegivel(tipo, _modulos(env, escopo[0]))
        or (tipo == "compra" and fornecedor_autorizado is not True)
    ):
        raise DocumentoPortalErro("Documento indisponível para compartilhar.")
    _, tabela, _, _, estados = _TIPOS[tipo]
    # INSERT...SELECT faz a checagem de titularidade e estado ao conceder.
    # Uma alteração posterior no documento é revalidada em cada leitura.
    row = env.conn.execute(sql.SQL("""
        INSERT INTO site_portal_documento (referencia,company_id,site_id,parceiro_id,tipo,documento_id)
        SELECT %s, d.company_id, %s, d.parceiro_id, %s, d.id
        FROM {} d JOIN core_parceiro p ON p.id=d.parceiro_id
        WHERE d.company_id=%s AND d.parceiro_id=%s AND d.id=%s
            AND (p.company_id=d.company_id OR p.company_id IS NULL) AND {}
        ON CONFLICT(company_id,site_id,parceiro_id,tipo,documento_id)
        DO UPDATE SET publicado_em=site_portal_documento.publicado_em
        RETURNING referencia
    """).format(sql.Identifier(tabela), _filtro(tipo)),
        (uuid.uuid4(), escopo[1], tipo, escopo[0], pid, did, list(estados)),
    ).fetchone()
    if not row:
        raise DocumentoPortalErro("Documento indisponível para compartilhar.")
    return str(row[0])


def revogar(env, site, referencia) -> bool:
    escopo, ref = _escopo(env, site), _uuid(referencia)
    if not escopo or not ref:
        return False
    return bool(env.conn.execute("""
        DELETE FROM site_portal_documento WHERE company_id=%s AND site_id=%s AND referencia=%s
        RETURNING referencia
    """, (*escopo, ref)).fetchone())


def _ler(env, escopo, parceiro_id, tipo, referencia=None):
    _, tabela, categoria, data, estados = _TIPOS[tipo]
    total = sql.SQL("d.valor_total" if tipo == "fatura" else "NULL::numeric")
    por_referencia = sql.SQL(" AND a.referencia=%s") if referencia else sql.SQL("")
    params = (*escopo, parceiro_id, tipo, list(estados))
    if referencia:
        params = (*params, referencia)
    return [
        {
            "referencia": str(ref), "tipo": tipo, "categoria": categoria,
            "titulo": categoria + (f" {numero}" if numero else ""), "numero": numero or "",
            "data": dia, "estado": _ESTADOS[estado], "total": valor,
        }
        for ref, numero, dia, estado, valor in env.conn.execute(sql.SQL("""
            SELECT a.referencia, d.nome, d.{}, d.estado, {}
            FROM site_portal_documento a
            JOIN {} d ON d.id=a.documento_id AND d.company_id=a.company_id AND d.parceiro_id=a.parceiro_id
            JOIN core_parceiro p ON p.id=a.parceiro_id AND (p.company_id=a.company_id OR p.company_id IS NULL)
            WHERE a.company_id=%s AND a.site_id=%s AND a.parceiro_id=%s AND a.tipo=%s AND {} {}
            ORDER BY d.{} DESC NULLS LAST, a.referencia
            LIMIT 100
        """).format(sql.Identifier(data), total, sql.Identifier(tabela), _filtro(tipo),
                    por_referencia, sql.Identifier(data)), params)
    ]


def listar(env, site, parceiro_id) -> list[dict]:
    escopo, pid = _escopo(env, site), _uuid(parceiro_id)
    if not escopo or not pid:
        return []
    modulos = _modulos(env, escopo[0])
    return [
        documento
        for tipo in _TIPOS if _elegivel(tipo, modulos)
        for documento in _ler(env, escopo, pid, tipo)
    ]


def detalhar(env, site, parceiro_id, ref_publica) -> dict | None:
    escopo, pid, ref = _escopo(env, site), _uuid(parceiro_id), _uuid(ref_publica)
    if not escopo or not pid or not ref:
        return None
    row = env.conn.execute("""
        SELECT tipo FROM site_portal_documento
        WHERE company_id=%s AND site_id=%s AND parceiro_id=%s AND referencia=%s
    """, (*escopo, pid, ref)).fetchone()
    if not row or not _elegivel(row[0], _modulos(env, escopo[0])):
        return None
    registros = _ler(env, escopo, pid, row[0], ref)
    return registros[0] if registros else None

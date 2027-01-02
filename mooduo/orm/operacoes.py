"""Autorização explícita, aditiva, por grupos operacionais.

Primeiro recorte: somente laboratório descartável, opt-in. Não muda permissões
de instalações existentes. As operações sem guarda integrada não são oferecidas
como direitos funcionais. Nunca ativar essa etapa em produção.
"""
from __future__ import annotations

import os
import re
import uuid

from mooduo.uuid7 import uuid7

from .catalogo_operacoes import CONECTADAS_NO_LAB, POR_CODIGO, disponiveis
from .env import AccessError
from .politica_custo import ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM

_VALORIZACAO = "estoque.valorizacao"
_INFORMAR_CUSTO = "estoque.informar_custo"
_AJUSTAR_REGRA = "financeiro.ajustar_regra_contabil"
_RENOMEAR_DIARIO = "financeiro.renomear_diario"
_EDITAR_NOTA_CONTA = "financeiro.editar_observacao_conta"
_CREDITO_CLIENTE = "clientes.credito"
_DESCONTO_PEDIDO = "vendas.desconto"
_DESCONTO_SERVICO = "servicos.desconto"
_RECEBER_SERVICO = "servicos.receber"
_CANCELAR_SERVICO = "servicos.cancelar"
_REABRIR_SERVICO = "servicos.reabrir"
_VER_SALDOS = "financeiro.ver_saldos"


def modo_lab(conn) -> bool:
    if os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") != "1":
        return False
    row = conn.execute("SELECT current_database()").fetchone()
    if not row or not re.fullmatch(r"mooduo_test[a-zA-Z0-9_]*", row[0] or ""):
        raise AccessError("A política operacional parcial só pode ser validada em banco de teste isolado.")
    return True


def _instalados(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state='installed'")}


def _desativados(conn, empresa) -> set[str]:
    # Sem cache de permissão e sem fallback permissivo. O estado nativo é a fonte.
    from mooduo.addons.mooduo_core import segmentos

    estado = segmentos.estado(conn, empresa)
    if estado is None:
        return {m for m, d in segmentos.OPCIONAIS.items() if d.get("so_a_mao")}
    return {m for m, ativo in estado.items() if not ativo}


def grupos_saldos_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Somente totais de títulos em aberto, sem acesso aos detalhes ou bancos."""
    return _preparar_grupos(conn, frozenset({_VER_SALDOS}))


def ver_saldos_parcial_no_lab(env) -> bool:
    return (modo_lab(env.conn) and _permitido(env, _VER_SALDOS, frozenset({_VER_SALDOS}))
            and "mooduo_fatura" in _instalados(env.conn)
            and "mooduo_fatura" not in _desativados(env.conn, env.company_id))


def grupos_do_lab(conn) -> dict[str, uuid.UUID]:
    """Cria apenas grupos com guarda ligada, sem atribuição automática."""
    return _preparar_grupos(conn, CONECTADAS_NO_LAB)


def grupos_custo_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Liberações econômicas parciais em teste, fora das operações globais."""
    return _preparar_grupos(conn, frozenset({VER_CUSTO, VER_MARGEM, ALTERAR_CUSTO, _VALORIZACAO, _INFORMAR_CUSTO}))


def grupos_regras_contabeis_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Direito específico em laboratório; ainda não ofertado na configuração geral."""
    return _preparar_grupos(conn, frozenset({_AJUSTAR_REGRA}))


def ajustar_regra_contabil_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _AJUSTAR_REGRA, frozenset({_AJUSTAR_REGRA}))


def grupos_diarios_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Liberação exclusiva de rótulo, não de criação ou estrutura do diário."""
    return _preparar_grupos(conn, frozenset({_RENOMEAR_DIARIO}))


def renomear_diario_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _RENOMEAR_DIARIO, frozenset({_RENOMEAR_DIARIO}))


def grupos_notas_contabeis_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Direito exclusivo das notas de contas existentes, não de estrutura."""
    return _preparar_grupos(conn, frozenset({_EDITAR_NOTA_CONTA}))


def editar_observacao_conta_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _EDITAR_NOTA_CONTA, frozenset({_EDITAR_NOTA_CONTA}))


def grupos_credito_cliente_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Crédito cadastral parcial, não oferecido como liberação completa."""
    return _preparar_grupos(conn, frozenset({_CREDITO_CLIENTE}))


def credito_cliente_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _CREDITO_CLIENTE, frozenset({_CREDITO_CLIENTE}))


def grupos_desconto_pedido_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Somente cabeçalho do pedido, separado de operações completas."""
    return _preparar_grupos(conn, frozenset({_DESCONTO_PEDIDO}))


def desconto_pedido_parcial_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _DESCONTO_PEDIDO, frozenset({_DESCONTO_PEDIDO}))


def grupos_desconto_servico_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Desconto na origem da OS, separado de faturamento e operações globais."""
    return _preparar_grupos(conn, frozenset({_DESCONTO_SERVICO}))


def desconto_servico_parcial_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _DESCONTO_SERVICO, frozenset({_DESCONTO_SERVICO}))


def grupos_receber_servico_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Entrada nos serviços de faturamento e balcão; não é baixa financeira global."""
    return _preparar_grupos(conn, frozenset({_RECEBER_SERVICO}))


def receber_servico_parcial_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _RECEBER_SERVICO, frozenset({_RECEBER_SERVICO}))


def grupos_cancelar_servico_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Cancelamento de OS não faturada, sem autorização de estorno."""
    return _preparar_grupos(conn, frozenset({_CANCELAR_SERVICO}))


def cancelar_servico_parcial_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _CANCELAR_SERVICO, frozenset({_CANCELAR_SERVICO}))


def grupos_reabrir_servico_parcial_do_lab(conn) -> dict[str, uuid.UUID]:
    """Reabertura de OS cancelada, independente de cancelar ou estornar."""
    return _preparar_grupos(conn, frozenset({_REABRIR_SERVICO}))


def reabrir_servico_parcial_no_lab(env) -> bool:
    return modo_lab(env.conn) and _permitido(env, _REABRIR_SERVICO, frozenset({_REABRIR_SERVICO}))


def _preparar_grupos(conn, codigos) -> dict[str, uuid.UUID]:
    if not modo_lab(conn):
        raise AccessError("Ative somente o laboratório isolado para preparar os grupos.")
    saida = {}
    for op in disponiveis(_instalados(conn)):
        if op.codigo not in codigos:
            continue
        conn.execute(
            """INSERT INTO acesso_grupo
               (id, nome, categoria, nivel, descricao, sistema, padrao, ativo, codigo_operacao)
               VALUES (%s, %s, %s, 30, %s, true, false, true, %s)
               ON CONFLICT DO NOTHING""",
            (uuid7(), op.rotulo, "liberacoes." + op.codigo.split(".")[0], op.ajuda, op.codigo),
        )
        row = conn.execute("SELECT id FROM acesso_grupo WHERE codigo_operacao = %s AND sistema AND NOT padrao",
                           (op.codigo,)).fetchone()
        if not row:
            raise AccessError("Conflito no grupo da liberação: revise antes de ativar.")
        saida[op.codigo] = row[0]
    return saida


def permitido(env, codigo: str, *, empresa=None) -> bool:
    """Avalia a autoridade real do ator e o módulo da empresa.

    Não usa o fallback legado de Acesso.e_super(), nem confia em papel pelo nome.
    Grupos arquivados não concedem direito nem propagam herança.
    """
    return _permitido(env, codigo, CONECTADAS_NO_LAB, empresa=empresa)


def leitura_custo_seletor_no_lab(env) -> bool:
    """Escopo temporário só do seletor, não indica direito funcional global."""
    return leitura_economica_parcial_no_lab(env, VER_CUSTO)


def leitura_economica_parcial_no_lab(env, codigo) -> bool:
    """Leituras de laboratório em superfícies explicitamente conectadas."""
    return modo_lab(env.conn) and _permitido(env, codigo, frozenset({VER_CUSTO, VER_MARGEM, _VALORIZACAO}))


def alterar_custo_parcial_no_lab(env) -> bool:
    """Alteração explícita de produto, não implica leitura nem liberação global."""
    return modo_lab(env.conn) and _permitido(env, ALTERAR_CUSTO, frozenset({ALTERAR_CUSTO}))


def informar_custo_estoque_parcial_no_lab(env) -> bool:
    """Preço explícito no serviço de entrada manual; não é alteração cadastral."""
    return modo_lab(env.conn) and _permitido(env, _INFORMAR_CUSTO, frozenset({_INFORMAR_CUSTO}))


def _permitido(env, codigo, codigos, *, empresa=None):
    op = POR_CODIGO.get(codigo)
    if op is None or codigo not in codigos or not env.user_id:
        return False
    empresa = empresa or env.company_id
    if not empresa or empresa != env.company_id or empresa not in env.company_ids:
        return False
    usuario = env.conn.execute(
        """SELECT u.is_admin, COALESCE((to_jsonb(u)->>'portal')::boolean, false)
             FROM core_user u JOIN core_user_company uc ON uc.user_id = u.id
             JOIN core_company c ON c.id = uc.company_id
            WHERE u.id = %s AND u.ativo AND c.ativo AND c.id = %s""",
        (env.user_id, empresa),
    ).fetchone()
    if not usuario or usuario[1]:
        return False
    if op.modulo not in _instalados(env.conn) or op.modulo in _desativados(env.conn, empresa):
        return False
    if usuario[0]:
        return True
    return bool(env.conn.execute(
        """WITH RECURSIVE efetivos(id) AS (
               SELECT g.id FROM acesso_usuario_grupo ug JOIN acesso_grupo g ON g.id = ug.grupo_id
                WHERE ug.user_id = %s AND g.ativo
               UNION
               SELECT g.id FROM efetivos e JOIN acesso_grupo_implica i ON i.grupo_id = e.id
                 JOIN acesso_grupo g ON g.id = i.implica_id WHERE g.ativo
           )
           SELECT 1 FROM efetivos e JOIN acesso_grupo g ON g.id = e.id
           WHERE g.codigo_operacao = %s AND g.sistema AND NOT g.padrao LIMIT 1""",
        (env.user_id, codigo),
    ).fetchone())


def exigir_no_lab(env, codigo: str, *, empresa=None) -> None:
    """Em modo legado não muda comportamento; laboratório falha fechado."""
    if not modo_lab(env.conn):
        return
    if not permitido(env, codigo, empresa=empresa):
        op = POR_CODIGO.get(codigo)
        rotulo = op.rotulo if op else "esta operação"
        raise AccessError(f"Você não tem permissão para {rotulo.lower()}. Peça a liberação ao administrador.")

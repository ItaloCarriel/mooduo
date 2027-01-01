"""Fronteira de gravação do caixa no laboratório.

A abertura positiva exige prova da partida contábil nativa na mesma transação.
A ACL, as regras de registro, a empresa e o RLS permanecem exigidos pelo ORM.
Não concede permissão financeira, venda, recebimento ou sincronia.
"""
from contextvars import ContextVar
from decimal import Decimal

from .env import AccessError
from .operacoes import modo_lab

MODELOS = frozenset({"fin.sessao_caixa", "fin.movimento_caixa", "fin.sessao_forma"})
MENSAGEM = "Registros de caixa: use o fluxo de abertura ou fechamento validado neste laboratório."
# Uma única chamada exata. Consumida ANTES de executar qualquer gancho.
_autorizacao = ContextVar("caixa_gravacao_zero_lab", default=None)
_abertura = ContextVar("caixa_abertura_contabil_lab", default=None)


def _consumir(model, acao, vals):
    if model._name not in MODELOS or not modo_lab(model.env.conn):
        return
    esperado = _autorizacao.get()
    if (esperado is None or esperado[0] is not model.env or esperado[1] != model._name
            or esperado[2] != acao or esperado[3] != tuple(model.ids) or esperado[4] is not vals):
        raise AccessError(MENSAGEM)
    _autorizacao.set(None)


def validar_criacao(model, rows):
    if model._name in MODELOS:
        _consumir(model, "create", rows)


def validar_mutacao(model, acao, vals=None):
    if model._name in MODELOS:
        _consumir(model, acao, vals)


def _zero(valor):
    return Decimal(str(valor if valor not in (None, "") else 0)) == 0


def criar_zero(env, nome, vals):
    """Uso interno do serviço após as validações e travas de caixa."""
    model = env[nome]
    if not modo_lab(env.conn):
        return model.create(vals)
    if nome == "fin.sessao_caixa":
        ok = set(vals) == {"caixa_id", "fundo_troco", "aberta_por"} and _zero(vals["fundo_troco"])
    elif nome == "fin.movimento_caixa":
        ok = (set(vals) == {"sessao_id", "tipo", "valor", "usuario_id"}
              and vals["tipo"] in {"abertura", "fechamento"} and _zero(vals["valor"]))
    elif nome == "fin.sessao_forma":
        ok = (set(vals) == {"sessao_id", "forma_id", "valor_sistema", "valor_contado"}
              and _zero(vals["valor_sistema"]) and _zero(vals["valor_contado"]))
    else:
        ok = False
    if not ok:
        raise AccessError(MENSAGEM)
    return _criar_exato(env, nome, vals)


def _criar_exato(env, nome, vals):
    model = env[nome]
    rows = [vals]
    token = _autorizacao.set((env, nome, "create", tuple(model.ids), rows))
    try:
        return model.create_batch(rows)
    finally:
        _autorizacao.reset(token)


def encerrar_zero(sessao, usuario_id):
    """Uso interno do fechamento após conferir o saldo sob lock."""
    vals = {"estado": "fechada", "fechada_por": usuario_id}
    if not modo_lab(sessao.env.conn):
        return sessao.write(vals)
    if sessao._name != "fin.sessao_caixa" or len(sessao.ids) != 1:
        raise AccessError(MENSAGEM)
    token = _autorizacao.set((sessao.env, sessao._name, "write", tuple(sessao.ids), vals))
    try:
        return sessao.write(vals)
    finally:
        _autorizacao.reset(token)


def referencia_abertura_validada(env, referencia):
    """A única referência que o gancho de abertura pode procurar internamente."""
    contexto = _abertura.get()
    return bool(contexto and contexto == (env, env.company_id, referencia)
                and env.acesso._sistema and modo_lab(env.conn))


def abrir_com_fundo(env, caixa_id, valor, usuario_id):
    """Uma abertura não vinculada a dispositivo, com lançamento nativo comprovado.

    A ACL do operador autoriza a sessão; o gancho automático existente
    contabiliza a abertura. O efeito de sistema diferido é concluído só para
    o lançamento recém-criado. Não se concede ACL nem se cria configuração;
    a prova nunca devolve dados contábeis ao caixa.
    """
    from psycopg import sql

    from mooduo.addons.mooduo_financeiro import regras_contabeis as R
    from mooduo.addons.mooduo_pos_base import caixa as C
    from mooduo.uuid7 import uuid7
    from .acesso import limpar
    from .domain import Filter, compile_domain
    from .operacoes import _desativados, _instalados

    def recusar():
        raise C.CaixaErro(C.MENSAGEM_CONTABIL_CAIXA_LAB)

    if not modo_lab(env.conn) or not valor.is_finite() or valor <= 0 or not env.user_id:
        recusar()
    if str(usuario_id) != str(env.user_id) or not env.company_id or env.acesso._sistema:
        recusar()
    cid = env.company_id
    conn = env.conn
    with conn.transaction():
        ator = conn.execute("""SELECT u.is_admin FROM core_user u
            JOIN core_user_company uc ON uc.user_id=u.id
            JOIN core_company c ON c.id=uc.company_id
            WHERE u.id=%s AND c.id=%s AND u.ativo AND c.ativo AND NOT u.portal
            FOR SHARE OF u,uc,c""",
                            (env.user_id, cid)).fetchone()
        if not ator or cid not in env.company_ids:
            recusar()
        limpar(env)
        if not env.acesso.tem_grupo("pdv"):
            recusar()
        modulos = {"mooduo_pos_base", "mooduo_financeiro", "mooduo_fatura"}
        if not modulos <= _instalados(conn) or modulos & _desativados(conn, cid):
            recusar()
        for nome in ("fin.sessao_caixa", "fin.movimento_caixa"):
            for perm in ("read", "create"):
                env.acesso.exigir(nome, perm)
        caixa = env["fin.caixa"].browse([caixa_id])
        if not caixa or caixa.company_id != cid:
            recusar()
        estado = conn.execute("""SELECT ativo,terminal_id FROM fin_caixa
            WHERE id=%s AND company_id=%s FOR UPDATE""", (caixa_id, cid)).fetchone()
        # Para dispositivos vinculados ainda falta a prova do token na mesma
        # transação. Não transformar uma chamada direta em autorização de PC.
        if estado != (True, None) or conn.execute("""SELECT 1 FROM fin_caixa
            WHERE company_id=%s AND ativo AND terminal_id IS NOT NULL LIMIT 1""", (cid,)).fetchone():
            recusar()
        if conn.execute("""SELECT 1 FROM fin_sessao_caixa
            WHERE caixa_id=%s AND company_id=%s AND estado='aberta'""",
                        (caixa_id, cid)).fetchone():
            raise C.CaixaErro("Este terminal já tem um caixa aberto. Feche esse caixa antes de abrir outro.")

        # Exige configuração explícita; não recorre à criação de contas/diários
        # sob demanda nem aceita alternativa de regime ambígua.
        regras = conn.execute("""SELECT regime,conta_debito_id,conta_credito_id,lancamento
            FROM fin_regra_contabil WHERE company_id=%s AND codigo='pdv_suprimento'
              AND ativo AND deleted_at IS NULL ORDER BY id FOR SHARE""", (cid,)).fetchall()
        if len(regras) != 1 or regras[0][0] != "todos" or regras[0][3] != "automatico":
            recusar()
        _, deb, cred, _ = regras[0]
        if not deb or not cred or deb == cred:
            recusar()
        contas = conn.execute("""SELECT id FROM fin_conta WHERE id=ANY(%s)
            AND (company_id=%s OR company_id IS NULL) AND tipo='asset_cash'
            AND NOT obsoleta AND deleted_at IS NULL ORDER BY id FOR SHARE""", ([deb, cred], cid)).fetchall()
        if {r[0] for r in contas} != {deb, cred}:
            recusar()
        diarios = conn.execute("""SELECT id FROM fin_diario WHERE company_id=%s
            AND tipo='geral' ORDER BY codigo FOR SHARE""", (cid,)).fetchall()
        if len(diarios) != 1:
            recusar()
        diario = diarios[0][0]
        # Não repetir a busca ampla pela numeração histórica do livro: a
        # sequência da empresa deve existir antes de o operador abrir o caixa.
        seq = conn.execute("""SELECT id FROM settings_sequencia WHERE company_id=%s
            AND codigo='fin.movimento.lancamento' AND ativo FOR UPDATE""", (cid,)).fetchall()
        if len(seq) != 1:
            recusar()
        R.limpar_cache(env)
        pendentes_antes = set(env.__dict__.get("_sync_faturas", ()))
        sucesso = False
        try:
            sid = uuid7()
            token = _abertura.set((env, cid, f"auto:pdv_abertura:{sid}"))
            try:
                sessao = _criar_exato(env, "fin.sessao_caixa", {
                    "id": sid, "caixa_id": caixa_id, "fundo_troco": valor, "aberta_por": env.user_id})
            finally:
                _abertura.reset(token)
            if sessao.id != sid:
                recusar()
            movimento = _criar_exato(env, "fin.movimento_caixa", {
                "sessao_id": sessao.id, "tipo": "abertura", "valor": valor, "usuario_id": env.user_id})
            if conn.execute("""SELECT company_id,caixa_id,estado,fundo_troco,aberta_por,
                    fechada_em,fechada_por FROM fin_sessao_caixa WHERE id=%s""",
                            (sessao.id,)).fetchone() != (cid, caixa_id, "aberta", valor, env.user_id, None, None):
                recusar()
            if conn.execute("""SELECT id,company_id,tipo,valor,usuario_id,forma_id,origem_modelo,origem_id
                FROM fin_movimento_caixa WHERE sessao_id=%s""", (sessao.id,)).fetchall() != [
                    (movimento.id, cid, "abertura", valor, env.user_id, None, None, None)]:
                recusar()
            for reg in (sessao, movimento):
                dom = Filter.and_(reg._regra_final("create"), Filter.eq("id", reg.id))
                where, params = compile_domain(dom, reg._column_types())
                consulta = sql.SQL("SELECT 1 FROM {} t WHERE ").format(sql.Identifier(reg._table)) + sql.SQL(where)
                if not conn.execute(consulta, params).fetchone() or not env[reg._name].browse([reg.id]):
                    recusar()
            # O gancho pode absorver falhas: confirmação exige uma única
            # partida completa, lançada, com contas/valor/data e vínculos exatos.
            ref = f"auto:pdv_abertura:{sessao.id}"
            lancamentos = conn.execute("""SELECT id,company_id,tipo,estado,origem,diario_id,valor_total,
                    data,nome,estornado,estorno_de,parceiro_id,venda_id,compra_id,entrada_nota_id,emitido_id
                FROM fin_movimento WHERE ref=%s""", (ref,)).fetchall()
            if len(lancamentos) != 1:
                recusar()
            mid, empresa, tipo, sit, origem, did, total, data, numero, estornado, *vinculos = lancamentos[0]
            if ((empresa, tipo, sit, origem, did, total, estornado) !=
                    (cid, "lancamento", "lancado", "regra_contabil", diario, valor, False)
                    or not data or not numero or any(v is not None for v in vinculos)):
                recusar()
            # O gancho de sincronização diferida relê a fatura como o ator
            # no fim da transação. Concluir SOMENTE este lançamento agora,
            # dentro do mesmo savepoint, com efeito nativo de sistema.
            pendentes = env.__dict__.get("_sync_faturas", set())
            if pendentes - pendentes_antes != {mid}:
                recusar()
            with env.acesso.sistema():
                rec = env["fin.movimento"].browse([mid])
                if not rec or rec.company_id != cid or rec.ref != ref:
                    recusar()
                rec.write({})
            if conn.execute("""SELECT id,company_id,tipo,estado,origem,diario_id,valor_total,
                    data,nome,estornado,estorno_de,parceiro_id,venda_id,compra_id,entrada_nota_id,emitido_id
                FROM fin_movimento WHERE ref=%s""", (ref,)).fetchall() != lancamentos:
                recusar()
            if env.__dict__.get("_sync_faturas", set()) - pendentes_antes != {mid}:
                recusar()
            env.__dict__["_sync_faturas"].discard(mid)
            linhas = conn.execute("""SELECT company_id,conta_id,debito,credito,tipo_linha,data,
                    parceiro_id,pagamento_id,parcela_id,produto_id FROM fin_movimento_linha
                WHERE movimento_id=%s""", (mid,)).fetchall()
            if len(linhas) != 2 or set(linhas) != {
                (cid, deb, valor, Decimal(0), "lancamento", data, None, None, None, None),
                (cid, cred, Decimal(0), valor, "lancamento", data, None, None, None, None),
            } or conn.execute("SELECT 1 FROM fin_parcela WHERE movimento_id=%s", (mid,)).fetchone():
                recusar()
            # O evento nativo deve carregar o estado final desta mesma
            # partida, não apenas a criação do rascunho. Nenhum relay é chamado.
            evento = conn.execute("""SELECT o.payload FROM sync_outbox o JOIN fin_movimento m
                ON m.id=o.aggregate_id AND m.company_id=o.company_id AND m.version=o.aggregate_version
                WHERE o.company_id=%s AND o.aggregate_type='fin.movimento' AND o.aggregate_id=%s
                  AND o.event_type='fin.movimento.alterado'""", (cid, mid)).fetchall()
            if len(evento) != 1:
                recusar()
            payload = evento[0][0]
            if (payload.get("estado") != "lancado" or payload.get("ref") != ref
                    or len(payload.get("linha_ids", ())) != 2 or payload.get("parcela_ids")
                    or {str(l["conta_id"]) for l in payload["linha_ids"]} != {str(deb), str(cred)}):
                recusar()
            sucesso = True
            return sessao
        finally:
            if not sucesso:
                # Savepoint reverte SQL, não o conjunto Python do hook.
                env.__dict__["_sync_faturas"] = pendentes_antes
            R.limpar_cache(env)

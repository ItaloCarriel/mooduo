"""Comandos ``python -m mooduo contabil <acao> --empresa <id>`` (plano contábil, seção 5.1, regra 5).

Cada ação abre só a empresa pedida. Sem ``--aplicar`` nada é gravado: o resultado sai em
``var/contabil/<acao>-<empresa>-<data>.json``. Nunca roda na subida do sistema.
"""

from __future__ import annotations

import sys
import uuid


def _carregar_modelos(conn) -> None:
    from mooduo.modules.installer import import_models, instalados
    from mooduo.modules.manifest import load_manifests, resolve_order
    from mooduo.config import settings

    manifests = load_manifests(settings.addons_path)
    import_models(resolve_order(manifests, sorted(m for m in instalados(conn) if m in manifests)))


def executar(a) -> int:
    from mooduo import db
    from mooduo.config import settings

    try:
        cid = uuid.UUID(a.empresa)
    except ValueError:
        print("--empresa inválido: use o id (uuid) da empresa", file=sys.stderr)
        return 2
    if a.aplicar and a.acao in SO_LEITURA:
        print(f"{a.acao} é só leitura: não aceita --aplicar", file=sys.stderr)
        return 2
    if a.aplicar and not a.por:
        print("--aplicar exige --por <usuário que autorizou>", file=sys.stderr)
        return 2
    with db.connect(settings) as conn:
        _carregar_modelos(conn)
        if not conn.execute("SELECT 1 FROM core_company WHERE id = %s", (cid,)).fetchone():
            print(f"empresa {cid} não encontrada", file=sys.stderr)
            return 2
        acao = ACOES.get(a.acao)
        if acao is None:
            print(f"ação desconhecida: {a.acao}", file=sys.stderr)
            return 2
        with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
            doc = acao(env, cid, a)
        from .diagnostico import gravar

        caminho = gravar(doc, a.saida, a.acao)
    print(f"{a.acao}: {'gravado' if a.aplicar else 'simulação, nada gravado'} · {caminho}")
    return 0


def _diagnostico(env, cid, a) -> dict:
    from .diagnostico import diagnosticar

    return diagnosticar(env, cid)


# Cópias da conta com company_id próprio: tipo antigo do padrão → tipo novo, e a tabela _bkp da migração
# que corrigiu a conta compartilhada. Só muda onde o tipo ainda é o antigo (conta que o contador já
# ajustou não é tocada).
CORRECOES_TIPO: dict[str, tuple[str, str, str]] = {
    "1.5.01.001.001": ("asset_current", "off_balance", "fin_mig_0004_bkp"),
    "2.6.01.001.001": ("liability_current", "off_balance", "fin_mig_0004_bkp"),
    **{f"1.1.02.004.00{n}": ("asset_cash", "asset_current", "fin_mig_0005_bkp") for n in range(2, 8)},
    "2.1.01.002.001": ("asset_cash", "liability_current", "fin_mig_0005_bkp"),
}
ADIANTAMENTO_CLIENTE = "2.1.01.002.001"


def _devedora(env, conta_id) -> bool:
    row = env.conn.execute(
        """SELECT COALESCE(SUM(l.debito - l.credito), 0) FROM fin_movimento_linha l
             JOIN fin_movimento m ON m.id = l.movimento_id
            WHERE l.conta_id = %s AND m.estado = 'lancado'""", (conta_id,)).fetchone()
    return row[0] > 0


def _misto(env, conta_id) -> bool:
    return bool(env.conn.execute(
        """SELECT 1 FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id
            WHERE l.conta_id = %s AND m.estado = 'lancado'
              AND EXISTS (SELECT 1 FROM fin_movimento_linha x JOIN fin_conta k ON k.id = x.conta_id
                           WHERE x.movimento_id = m.id AND (x.debito <> 0 OR x.credito <> 0)
                             AND k.grupo_interno IS DISTINCT FROM 'fora'
                             AND k.codigo NOT LIKE '1.5.%%' AND k.codigo NOT LIKE '2.6.%%')
            LIMIT 1""", (conta_id,)).fetchone())


def _tipos(env, cid, a) -> dict:
    """Aplica às cópias da empresa a correção de tipo que as migrações fizeram nas contas compartilhadas."""
    rows = env.conn.execute(
        """SELECT id, codigo, tipo FROM fin_conta
            WHERE company_id = %s AND deleted_at IS NULL AND codigo = ANY(%s) ORDER BY codigo""",
        (cid, list(CORRECOES_TIPO))).fetchall()
    mudadas, mantidas = [], []
    for conta_id, codigo, tipo in rows:
        antigo, novo, bkp = CORRECOES_TIPO[codigo]
        item = {"conta_id": str(conta_id), "codigo": codigo, "tipo": tipo, "tipo_novo": novo}
        if tipo != antigo:
            mantidas.append({**item, "motivo": "tipo já não é o padrão antigo"})
            continue
        if novo == "off_balance" and _misto(env, conta_id):
            mantidas.append({**item, "motivo": "lançamento misto com conta que não é de compensação"})
            continue
        if codigo == ADIANTAMENTO_CLIENTE and _devedora(env, conta_id):
            mantidas.append({**item, "motivo": "saldo devedor: só move com decisão do Contador"})
            continue
        mudadas.append(item)
        if a.aplicar:
            vals = {"tipo": novo}
            if novo == "off_balance":
                vals["conciliavel"] = False
            env.conn.execute(
                f"INSERT INTO {bkp} (tabela, id, coluna, valor_antigo, valor_novo, motivo) "
                "VALUES ('fin_conta', %s, 'tipo', %s, %s, %s)",
                (conta_id, tipo, novo, f"contabil tipos --por {a.por}"))
            env["fin.conta"].browse([conta_id]).write(vals)
    return {"empresa_id": str(cid), "acao": "tipos", "aplicado": bool(a.aplicar), "por": a.por,
            "mudadas": mudadas, "mantidas": mantidas}


ACOES = {"diagnostico": _diagnostico, "tipos": _tipos}
SO_LEITURA = {"diagnostico"}


def registrar(sub) -> None:
    c = sub.add_parser("contabil", help="comandos do plano contábil por empresa (sem --aplicar só simula)")
    c.add_argument("acao", choices=sorted(ACOES))
    c.add_argument("--empresa", required=True, help="id (uuid) da empresa")
    c.add_argument("--aplicar", action="store_true", help="grava (sem isto só simula)")
    c.add_argument("--por", help="quem autorizou a aplicação (obrigatório com --aplicar)")
    c.add_argument("--saida", default="var/contabil", help="pasta do JSON (padrão var/contabil)")

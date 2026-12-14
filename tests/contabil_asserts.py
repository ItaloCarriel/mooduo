"""Asserções contábeis comuns do plano contábil (seção 6.1). Valores dos testes são EXEMPLO."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

ZERO = Decimal("0")


def assert_partidas_fecham(env) -> None:
    """Para cada movimento lançado, Σ débito = Σ crédito, por SQL e por empresa."""
    rows = env.conn.execute(
        """SELECT m.company_id, m.id, m.nome, COALESCE(SUM(l.debito), 0), COALESCE(SUM(l.credito), 0)
             FROM fin_movimento m JOIN fin_movimento_linha l ON l.movimento_id = m.id
            WHERE m.estado = 'lancado'
            GROUP BY m.company_id, m.id, m.nome
           HAVING COALESCE(SUM(l.debito), 0) <> COALESCE(SUM(l.credito), 0)""").fetchall()
    assert not rows, f"movimentos que não fecham: {rows}"


def _total(doc: dict, nome: str):
    for ln in doc["linhas"]:
        if ln["classe"] == "total" and ln["nome"] == nome:
            return ln["valores"][0]
    return None


def assert_balanco_fecha(doc: dict) -> None:
    """Não existe a linha "Diferença de balanço" e Ativo = Passivo + PL."""
    assert _total(doc, "Diferença de balanço") is None, "o balanço tem diferença"
    ativo = _total(doc, "Ativo")
    passivo_pl = _total(doc, "Total do passivo e do patrimônio líquido")
    assert ativo == passivo_pl, f"ativo {ativo} x passivo + PL {passivo_pl}"


def _com_sinal(valor, lado) -> Decimal:
    valor = Decimal(valor or 0)
    return -valor if lado == "C" else valor


def assert_balancete_fecha(doc: dict) -> None:
    """Σ débito = Σ crédito no período e Σ dos saldos com sinal = 0, no anterior e no atual.

    Conta as linhas de conta e a linha sintética do resultado, nunca os grupos nem o quadro de compensação.
    """
    deb = cred = ant = atual = ZERO
    for ln in doc["linhas"]:
        if ln["classe"] not in ("conta", "sintetica") or ln.get("quadro") == "compensacao":
            continue
        a, d, c, s = ln["valores"][:4]
        deb += Decimal(d or 0)
        cred += Decimal(c or 0)
        if "lados" in ln:                                   # colunas com D/C (lado real do saldo)
            ant += _com_sinal(a, ln["lados"][0])
            atual += _com_sinal(s, ln["lados"][1])
        else:                                               # saldo devedor positivo, credor negativo
            ant += Decimal(a or 0)
            atual += Decimal(s or 0)
    assert deb == cred, f"débito {deb} x crédito {cred}"
    assert ant == ZERO, f"Σ anterior com sinal = {ant}"
    assert atual == ZERO, f"Σ atual com sinal = {atual}"


def dump(conn, tabelas: list[str]) -> dict:
    """Retrato das tabelas (todas as linhas, ordenadas), para comparar antes e depois de uma migração.

    Cada item é o nome de uma tabela ou uma consulta ``SELECT`` (para olhar só as colunas afetadas).
    """
    out = {}
    for t in tabelas:
        if t.lstrip().upper().startswith("SELECT"):
            out[t] = conn.execute(t).fetchall()
            continue
        existe = conn.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0]
        out[t] = (conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() if existe else None)
    return out


def rodar_sql(conn, caminho: str | Path) -> None:
    conn.execute(Path(caminho).read_text(encoding="utf-8"))


def assert_idempotente(conn, migracao: str | Path, tabelas: list[str]) -> None:
    """Aplicar duas vezes dá o mesmo resultado."""
    rodar_sql(conn, migracao)
    uma = dump(conn, tabelas)
    rodar_sql(conn, migracao)
    assert dump(conn, tabelas) == uma, "a migração não é idempotente"


def assert_reversivel(conn, migracao: str | Path, reverso: str | Path, tabelas: list[str],
                      ignorar: tuple[str, ...] = ()) -> None:
    """Aplicar e reverter devolve as tabelas iguais (dump). ``ignorar``: tabelas que o reverso apaga."""
    antes = dump(conn, tabelas)
    rodar_sql(conn, migracao)
    rodar_sql(conn, reverso)
    depois = dump(conn, tabelas)
    for t in tabelas:
        if t in ignorar:
            continue
        assert depois[t] == antes[t], f"{t} não voltou igual depois do reverso"


def cancelar_com_retorno(doc, instante=None) -> None:
    """Cancela a nota fiscal como o autorizador faz: situação cancelada com o instante e a origem retorno.

    Desde a 0012 do Fiscal o CHECK exige a data junto da situação (cancelada <=> data)."""
    import datetime as dt

    doc.write({"situacao": "cancelada", "data_cancelamento": instante or dt.datetime.now(dt.timezone.utc),
               "data_cancelamento_origem": "retorno"})


def sem_check_cancelada(env) -> None:
    """Simula o legado, anterior à 0012 do Fiscal: cancelada sem data. Desfeito com a transação do teste."""
    env.conn.execute("ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_cancelada_data_check")

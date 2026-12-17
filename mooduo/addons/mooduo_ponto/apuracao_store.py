"""Persistência da apuração. Não expõe ajustes ou escalas como ferramentas públicas."""
from __future__ import annotations

from datetime import date, timedelta, timezone

from psycopg.types.json import Jsonb

from mooduo import clock
from mooduo.orm import AccessError, DomainError

from .apuracao import EscalaEfetiva, Intervalo, Original, apurar_dia


def _iso(instante):
    return instante.astimezone(timezone.utc).isoformat()


def _segundos(valor):
    return int(valor.total_seconds()) if valor is not None else None


def motivos_dos_ajustes(referencias, motivos):
    """Confere a justificativa de cada ajuste sem aceitar referências extras."""
    referencias = set(referencias)
    if motivos is None:
        motivos = {}
    if not isinstance(motivos, dict) or set(motivos) != referencias:
        raise DomainError("Informe uma justificativa para cada ajuste, sem referências adicionais.")
    normalizados = {}
    for ref, valor in motivos.items():
        if not isinstance(valor, str) or not 1 <= len(valor.strip()) <= 500:
            raise DomainError("Cada justificativa deve conter de 1 a 500 caracteres.")
        normalizados[ref] = valor.strip()
    return normalizados


def gravar_apuracao(
    env,
    *,
    vinculo_id,
    dia: date,
    recorte: Intervalo,
    escala: EscalaEfetiva | None,
    inclusoes=(),
    desconsideracoes=(),
    motivos=None,
    ausencia_integral_aprovada=False,
    motivo_ausencia=None,
):
    """Chamador interno fornece escala efetiva e ajustes que já passaram por aprovação."""
    from ..mooduo_core.models import is_admin

    if not env.company_id or not env.user_id or not is_admin(env):
        raise AccessError("Só administradores podem apurar a jornada na empresa ativa.")
    inclusoes, desconsideracoes = tuple(inclusoes), tuple(desconsideracoes)
    motivos = motivos_dos_ajustes((a.referencia for a in (*inclusoes, *desconsideracoes)), motivos)
    ausencia = motivos_dos_ajustes(
        ("ausencia",) if ausencia_integral_aprovada else (),
        {"ausencia": motivo_ausencia} if motivo_ausencia is not None else {},
    )
    conn = env.conn
    vinculo = conn.execute(
        """SELECT parceiro_id FROM ponto_vinculo
           WHERE company_id = %s AND id = %s AND inicio <= %s AND (fim IS NULL OR fim >= %s)""",
        (env.company_id, vinculo_id, dia, dia),
    ).fetchone()
    if not vinculo:
        raise DomainError("Vínculo não encontrado para este dia e empresa.")
    parceiro_id = vinculo[0]
    agora = clock.now()
    fuso = clock.fuso(env)
    if (recorte.fim > agora or recorte.inicio.astimezone(fuso).date() != dia
            or recorte.fim.astimezone(fuso).date() > dia + timedelta(days=1)):
        raise DomainError("A apuração exige um recorte encerrado que comece no dia informado.")

    # O cadastro do parceiro serializa revisões e validação de recortes, mesmo na troca de vínculo.
    conn.execute("SELECT id FROM core_parceiro WHERE id = %s FOR UPDATE", (parceiro_id,)).fetchone()
    existe_sobreposicao = conn.execute(
        """SELECT 1 FROM (
               SELECT DISTINCT ON (dia) dia, inicio, fim
               FROM ponto_apuracao_dia WHERE company_id = %s AND parceiro_id = %s AND dia <> %s
               ORDER BY dia, revisao DESC
           ) d WHERE inicio < %s AND fim > %s LIMIT 1""",
        (env.company_id, parceiro_id, dia, recorte.fim, recorte.inicio),
    ).fetchone()
    if existe_sobreposicao:
        raise DomainError("O recorte se sobrepõe à apuração de outro dia deste funcionário.")
    eventos = conn.execute(
        """SELECT nsr, momento, tipo FROM ponto_marcacao
           WHERE company_id = %s AND parceiro_id = %s AND momento >= %s AND momento < %s
           ORDER BY momento, nsr LIMIT 257""",
        (env.company_id, parceiro_id, recorte.inicio, recorte.fim),
    ).fetchall()
    if len(eventos) > 256:
        raise DomainError("Há mais de 256 marcações neste dia; revise o recorte.")
    try:
        resultado = apurar_dia(
            dia=dia, recorte=recorte, agora=agora, escala=escala,
            originais=(Original(*evt) for evt in eventos),
            inclusoes=inclusoes, desconsideracoes=desconsideracoes,
            ausencia_integral_aprovada=ausencia_integral_aprovada,
        )
    except ValueError as exc:
        raise DomainError(str(exc)) from exc
    dados = {
        "janelas": None if escala is None else [[_iso(j.inicio), _iso(j.fim)] for j in escala.janelas],
        "ausencia_integral_aprovada": ausencia_integral_aprovada,
        "motivo_ausencia": ausencia.get("ausencia"),
        "motivos_ajustes": motivos,
        "tratadas": [{"instante": _iso(b.instante), "tipo": b.tipo, "nsr": b.nsr, "ajuste": b.ajuste}
                     for b in resultado.batidas],
        "desconsideradas": [{"referencia": a.referencia, "nsr": a.nsr} for a in resultado.desconsideradas],
    }
    anterior = conn.execute(
        """SELECT revisao, vinculo_id, inicio, fim, dados, estado, segundos_previstos, segundos_trabalhados
           FROM ponto_apuracao_dia WHERE company_id = %s AND parceiro_id = %s AND dia = %s
           ORDER BY revisao DESC LIMIT 1""",
        (env.company_id, parceiro_id, dia),
    ).fetchone()
    saida = (resultado.estado, _segundos(resultado.previstas), _segundos(resultado.trabalhadas))
    if anterior and anterior[1:] == (vinculo_id, recorte.inicio, recorte.fim, dados, *saida):
        return anterior[0]
    versao = (anterior[0] + 1) if anterior else 1
    conn.execute(
        """INSERT INTO ponto_apuracao_dia
             (company_id, parceiro_id, vinculo_id, dia, revisao, inicio, fim,
              estado, segundos_previstos, segundos_trabalhados, dados, autor_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (env.company_id, parceiro_id, vinculo_id, dia, versao, recorte.inicio, recorte.fim,
         *saida, Jsonb(dados), env.user_id),
    )
    return versao


def horas_previstas(conn, empresa, vinculos, inicio, fim):
    """Agrega somente o conjunto em que todos os vínculos/dias estão apurados."""
    vinculos = list(set(vinculos))
    if not vinculos or not 0 <= (fim - inicio).days < 93 or len(vinculos) > 1000:
        return None
    total, conhecidos = conn.execute(
        """SELECT coalesce(sum(segundos_previstos), 0), count(segundos_previstos)
           FROM (
               SELECT DISTINCT ON (parceiro_id, dia) segundos_previstos, vinculo_id
               FROM ponto_apuracao_dia WHERE company_id = %s AND dia BETWEEN %s AND %s
               ORDER BY parceiro_id, dia, revisao DESC
           ) a WHERE a.vinculo_id = ANY(%s::uuid[])""",
        (empresa, inicio, fim, vinculos),
    ).fetchone()
    esperados = len(vinculos) * ((fim - inicio).days + 1)
    return int(total) // 60 if conhecidos == esperados else None

"""Reserva interna de número de remessa de brinde, ainda sem rota ou emissor.

Somente homologação. Compartilha a sequência do emissor padrão e conserva a
reserva mesmo depois de queda/revogação. Não numera outro documento, não
assina, envia, inutiliza ou libera cota/estoque.
"""
from __future__ import annotations

from psycopg.errors import CheckViolation, LockNotAvailable, UniqueViolation

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from mooduo.addons.mooduo_entrada import promocoes_brindes as P
from mooduo.orm import AccessError


def reservar_numero(env, canal, referencia, *, documento):
    """Idempotente na transação; futuro orquestrador confirma antes de assinar.

    Nenhum parâmetro de número, série, emitente ou certificado vem do cliente.
    A reserva só pode ser criada depois de rever o cenário fiscal e o estoque.
    """
    from mooduo.addons.mooduo_fiscal_br import faturamento as F, servico as S

    cid = U._empresa(env, canal)
    if not env.user_id or not env.conn.execute(
        "SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id "
        "WHERE u.id=%s AND uc.company_id=%s AND u.ativo AND u.is_admin FOR SHARE OF u,uc NOWAIT",
        (env.user_id, cid)).fetchone():
        raise AccessError("Administrador ativo vinculado à empresa obrigatório.")
    try:
        with env.conn.transaction():
            uso = P.revalidar_reserva_fiscal(env, canal, referencia, documento=documento)
            if not env.conn.execute("SELECT to_regclass('fiscal_brinde_numero')").fetchone()[0]:
                raise ValueError("Emissor fiscal ou reserva de numeração não instalado.")
            S.exigir_habilitado(env, "nfe")
            if S.ambiente_configurado(env) != 2:
                raise ValueError("Numeração de brinde disponível somente em homologação.")
            emit = N._emitente(env)
            I._certificado_configurado(env, emit.cnpj, clock.now())
            serie = F.serie_padrao(env, "nfe")
            if not 1 <= serie <= 999:
                raise ValueError("Série NF-e inválida.")
            # Não aguarda a série enquanto mantém locks de estoque e cota.
            env.conn.execute("SELECT fiscal_brinde_travar_serie(%s,%s)", (cid, serie))
            identidade = (serie, 2, C._vinculo(uso), emit.cnpj)
            row = env.conn.execute("SELECT serie,ambiente,snapshot_sha256,emitente_cnpj,numero "
                                   "FROM fiscal_brinde_numero WHERE company_id=%s AND uso_id=%s",
                                   (cid, uso["id"])).fetchone()
            if row:
                if tuple(row[:4]) != identidade:
                    raise ValueError("Reserva de numeração divergente; concilie antes de continuar.")
                numero = row[4]
            else:
                if env.conn.execute("SELECT 1 FROM fiscal_emitido WHERE company_id=%s AND documento='nfe' "
                                    "AND origem_modelo=%s AND origem_id=%s", (cid, C._ORIGEM, uso["id"])).fetchone():
                    raise ValueError("Já existe documento fiscal para este brinde.")
                numero = F.proximo_numero(env, "nfe", serie)
                if not 1 <= numero <= 999999999:
                    raise ValueError("Série NF-e esgotada.")
                env.conn.execute("INSERT INTO fiscal_brinde_numero(company_id,uso_id,serie,numero,ambiente,"
                                 "snapshot_sha256,emitente_cnpj,autor_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
                                 (cid, uso["id"], serie, numero, 2, identidade[2], emit.cnpj, env.user_id))
            return {"uso_id": str(uso["id"]), "serie": serie, "numero": numero, "ambiente": 2,
                    "snapshot_sha256": identidade[2], "permite_consumir": False}
    except (LockNotAvailable, UniqueViolation, CheckViolation) as exc:
        raise ValueError("Numeração fiscal concorrente ou indisponível; concilie antes de continuar.") from exc

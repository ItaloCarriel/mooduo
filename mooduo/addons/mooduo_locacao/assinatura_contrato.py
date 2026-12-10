"""Aceite eletrônico simples por link, com texto congelado e trilha restrita à empresa."""
from __future__ import annotations

import hashlib
import json
import re
import secrets

from psycopg.errors import LockNotAvailable

from ..mooduo_core.documentos import cpf_valido
from . import servico as LS

CIENCIA = "Li e aceito integralmente o contrato desta locação e confirmo minha assinatura eletrônica."
LINK_INVALIDO = "Este link é inválido, expirou ou já foi usado."
TAMANHO_MAXIMO = 250_000


class AssinaturaErro(ValueError):
    pass


class LinkInvalido(AssinaturaErro):
    pass


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _token_hash(token: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise LinkInvalido(LINK_INVALIDO)
    return _sha(token)


def _contrato(env, rid, *, trava=False):
    # ORM aplica ACL e regras do cliente; a empresa ativa é obrigatória, mesmo na visão consolidada.
    c = env["loc.contrato"].browse([rid])
    if not c or c.company_id != env.company_id:
        raise LinkInvalido("Contrato não encontrado nesta empresa.")
    if trava:
        row = env.conn.execute(
            "SELECT estado FROM loc_contrato WHERE id = %s AND company_id = %s FOR UPDATE",
            (rid, env.company_id),
        ).fetchone()
        if not row or row[0] != "rascunho":
            raise LinkInvalido("Só é possível preparar assinatura para um contrato em rascunho.")
        # O lock do contrato protege o vínculo de novas linhas. As existentes também não podem mudar
        # entre a conferência do documento e a confirmação operacional.
        env.conn.execute(
            "SELECT id FROM loc_contrato_item WHERE contrato_id = %s AND company_id = %s ORDER BY id FOR UPDATE NOWAIT",
            (rid, env.company_id),
        ).fetchall()
        c = env["loc.contrato"].browse([rid])
        if not c or c.company_id != env.company_id:
            raise LinkInvalido("Contrato não encontrado nesta empresa.")
    return c


def _travar_contrato(env, rid):
    try:
        with env.conn.transaction():
            return _contrato(env, rid, trava=True)
    except LockNotAvailable as exc:
        raise AssinaturaErro("Alguém está editando este contrato. Tente novamente.") from exc


def _texto_do_contrato(env, c) -> str:
    # O editor XML é uma série separada. Falhar fechado se o relatório ainda não foi publicado.
    try:
        from . import contrato_relatorio as CR
    except ImportError as exc:
        raise AssinaturaErro("O relatório de contrato da Locação precisa estar disponível.") from exc
    texto = CR.texto_do_documento(CR.documento(env, c))
    if not texto.strip() or len(texto) > TAMANHO_MAXIMO:
        raise AssinaturaErro("O texto do contrato está vazio ou excede o tamanho aceito.")
    return texto


def _permissao_emissor(env, emissor_id) -> None:
    ativo = env.conn.execute(
        """SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id = u.id
                  JOIN core_company c ON c.id = uc.company_id
            WHERE u.id = %s AND c.id = %s AND u.ativo AND c.ativo""",
        (emissor_id, env.company_id),
    ).fetchone()
    if not ativo:
        raise LinkInvalido(LINK_INVALIDO)


def emitir(env, rid) -> tuple[str, object]:
    """Congela a representação publicada. Só a resposta de emissão recebe o token."""
    env.acesso.exigir("loc.contrato", "write")
    if not env.user_id:
        raise LinkInvalido(LINK_INVALIDO)
    _permissao_emissor(env, env.user_id)
    c = _travar_contrato(env, rid)
    if not c.modelo_id or not c.inicio or not c.fim or c.inicio > c.fim or not c.item_ids:
        raise AssinaturaErro("Preencha o modelo, o período e os bens do contrato antes de preparar o link.")
    texto = _texto_do_contrato(env, c)
    token = secrets.token_urlsafe(32)
    env.conn.execute(
        """UPDATE loc_assinatura_cliente SET revogado_em = clock_timestamp()
            WHERE company_id = %s AND contrato_id = %s AND assinado_em IS NULL AND revogado_em IS NULL""",
        (env.company_id, c.id),
    )
    vence = env.conn.execute(
        """INSERT INTO loc_assinatura_cliente
                (company_id, contrato_id, emissor_id, token_hash, texto, texto_hash, expira_em)
           VALUES (%s, %s, %s, %s, %s, %s, statement_timestamp() + interval '48 hours')
           RETURNING expira_em""",
        (env.company_id, c.id, env.user_id, _sha(token), texto, _sha(texto)),
    ).fetchone()[0]
    return token, vence


def _pendente(env, token: str):
    row = env.conn.execute(
        """SELECT a.id, a.contrato_id, a.emissor_id, a.texto, a.texto_hash
             FROM loc_assinatura_cliente a JOIN loc_contrato c
               ON c.id = a.contrato_id AND c.company_id = a.company_id
            WHERE a.company_id = %s AND a.token_hash = %s AND a.assinado_em IS NULL
              AND a.revogado_em IS NULL AND a.expira_em > clock_timestamp() AND c.estado = 'rascunho'""",
        (env.company_id, _token_hash(token)),
    ).fetchone()
    if not row:
        raise LinkInvalido(LINK_INVALIDO)
    _permissao_emissor(env, row[2])
    return row


def _ator_original(env, emissor):
    from ...orm.env import Environment

    return Environment(env.conn, user_id=emissor, company_id=env.company_id, company_ids=[env.company_id],
                       node_id=env.node_id, node_tag=env.node_tag)


def abrir(env, token: str) -> dict:
    row = _pendente(env, token)
    _contrato(_ator_original(env, row[2]), row[1])
    return {"texto": row[3], "hash": row[4]}


def _prova_hash(documento_hash, cid, rid, aid, nome, cpf_final, instante, aceite):
    return _sha(json.dumps(
        ["mooduo-locacao-aceite-v1", documento_hash, str(cid), str(rid), str(aid), nome, cpf_final,
         instante.isoformat(), aceite], ensure_ascii=False, separators=(",", ":"),
    ))


def assinar(env, token: str, *, nome: str, cpf: str, aceito: bool, texto_hash: str) -> str:
    """Aceita uma única vez. O bloqueio do contrato serializa aceite e nova emissão."""
    aid, rid, emissor, texto, armazenado = _pendente(env, token)
    nome = " ".join(nome.split())
    cpf = re.sub(r"[.\-\s]", "", cpf)
    if not aceito:
        raise AssinaturaErro("Marque a declaração de leitura e aceite.")
    if not 3 <= len(nome) <= 160 or not nome.isprintable():
        raise AssinaturaErro("Informe seu nome completo.")
    if not re.fullmatch(r"[0-9]{11}", cpf) or not cpf_valido(cpf):
        raise AssinaturaErro("Informe um CPF válido.")
    if texto_hash != armazenado or _sha(texto) != armazenado:
        raise LinkInvalido(LINK_INVALIDO)

    # No endpoint público o token já localizou exatamente um contrato, sob RLS. A confirmação
    # entretanto usa as permissões atuais do operador que preparou o link, não o usuário de sistema.
    ator = _ator_original(env, emissor)
    ator.acesso.exigir("loc.contrato", "write")
    c = _travar_contrato(ator, rid)
    if _pendente(env, token)[0] != aid:
        raise LinkInvalido(LINK_INVALIDO)
    if _sha(_texto_do_contrato(ator, c)) != armazenado:
        raise LinkInvalido("O contrato mudou desde a emissão. Solicite um novo link.")
    with env.conn.transaction():
        ator.apply_db_context()
        LS.assinar(ator, c)
        # Confirma a equivalência com o documento que LS acabou de fixar, inclusive valores.
        if _sha(_texto_do_contrato(ator, _contrato(ator, rid))) != armazenado:
            raise LinkInvalido("O contrato mudou desde a emissão. Solicite um novo link.")
        instante = env.conn.execute("SELECT clock_timestamp()").fetchone()[0]
        final = cpf[-4:]
        prova = _prova_hash(armazenado, env.company_id, rid, aid, nome, final, instante, CIENCIA)
        gravou = env.conn.execute(
            """UPDATE loc_assinatura_cliente
                  SET assinado_em = %s, nome = %s, cpf_final = %s, aceite = %s, prova_hash = %s
                WHERE company_id = %s AND id = %s AND assinado_em IS NULL
                  AND revogado_em IS NULL AND expira_em > %s RETURNING id""",
            (instante, nome, final, CIENCIA, prova, env.company_id, aid, instante),
        ).fetchone()
        if not gravou:
            raise LinkInvalido(LINK_INVALIDO)
    return prova


def prova_atual(env, rid) -> dict | None:
    """Leitura interna: não devolve token nem CPF integral, inclusive de versões substituídas."""
    if not env.user_id:
        raise LinkInvalido(LINK_INVALIDO)
    c = _contrato(env, rid)
    row = env.conn.execute(
        """SELECT id, texto, texto_hash, emitido_em, expira_em, revogado_em, assinado_em,
                  nome, cpf_final, aceite, prova_hash, emissor_id, expira_em <= clock_timestamp()
             FROM loc_assinatura_cliente WHERE company_id = %s AND contrato_id = %s
            ORDER BY emitido_em DESC, id DESC LIMIT 1""",
        (env.company_id, c.id),
    ).fetchone()
    campos = ("id", "texto", "texto_hash", "emitido_em", "expira_em", "revogado_em", "assinado_em",
              "nome", "cpf_final", "aceite", "prova_hash", "emissor_id", "expirado")
    return dict(zip(campos, row, strict=True)) if row else None

"""Chave da API InfinitePay por empresa, cifrada no banco (Fernet, autenticada).

* Chave-mestra: variável de ambiente ``MOODUO_CHAVE_CIFRA_INFINITEPAY`` do processo (no .env do servidor, uma vez).
  Não é gravada no banco nem no código. Sem ela (ou com menos de 32 caracteres) nada é cifrado nem decifrado:
  o salvar é recusado e o envio falha fechado.
* O banco guarda só o texto cifrado, a data e quem cadastrou. O histórico (cadastrar/alterar/remover) não guarda valor.
* Nenhuma mensagem, exceção ou log traz a chave ou o texto cifrado.
"""

from __future__ import annotations

import base64
import os
import uuid

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from mooduo.orm import AccessError

from .cliente import InfinitePayErro, chave as chave_do_ambiente

VARIAVEL_MESTRA = "MOODUO_CHAVE_CIFRA_INFINITEPAY"
TAMANHO_MINIMO_MESTRA = 32
KID = "infinitepay-v1"
TAMANHO_MAXIMO_CHAVE = 500


class ChaveIndisponivel(InfinitePayErro):
    """Mensagem segura para a tela e o log: nunca traz valor de chave ou texto cifrado."""


def _fernet() -> Fernet:
    mestra = os.environ.get(VARIAVEL_MESTRA, "")
    if len(mestra) < TAMANHO_MINIMO_MESTRA:
        raise ChaveIndisponivel(
            f"O servidor não tem a chave-mestra de cifra ({VARIAVEL_MESTRA}, com pelo menos "
            f"{TAMANHO_MINIMO_MESTRA} caracteres). Peça à equipe técnica para configurá-la no .env e reiniciar o servidor.")
    derivada = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                    info=b"mooduo-infinitepay-api-key").derive(mestra.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(derivada))


def _valor_valido(valor) -> str:
    v = (valor or "").strip() if isinstance(valor, str) else ""
    if not v or len(v) > TAMANHO_MAXIMO_CHAVE or any(c.isspace() for c in v):
        raise InfinitePayErro(f"Informe a chave da API (sem espaços, até {TAMANHO_MAXIMO_CHAVE} caracteres).")
    return v


def conferir_cifra(valor: str) -> None:
    """Valida o valor e a chave-mestra sem gravar nada. Usado antes do INSERT/UPDATE da conta."""
    _valor_valido(valor)
    _fernet()


def cifrar(valor: str) -> str:
    return _fernet().encrypt(_valor_valido(valor).encode("utf-8")).decode("ascii")


def decifrar(token: str) -> str:
    fernet = _fernet()
    try:
        return fernet.decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError):
        raise ChaveIndisponivel(
            "A chave da API guardada não pôde ser aberta. Confira a chave-mestra do servidor "
            f"({VARIAVEL_MESTRA}) ou cadastre a chave de novo.") from None


def exigir_administrador(env) -> None:
    if env.user_id and not env.conn.execute(
            "SELECT 1 FROM core_user WHERE id=%s AND is_admin AND ativo", (env.user_id,)).fetchone():
        raise AccessError("Somente administradores podem configurar a conta InfinitePay.")


def situacao(env, company_id):
    """Quando a chave da empresa foi cadastrada (datetime) ou None. Nunca o valor."""
    row = env.conn.execute("SELECT cadastrado_em FROM infinitepay_credencial WHERE company_id=%s",
                           (company_id,)).fetchone()
    return row[0] if row else None


def chave_da_empresa(env, company_id, segredo_ref) -> str:
    """Chave em claro para o envio ou a consulta.

    Com chave cadastrada, usa só ela: se não abrir, falha, sem cair na variável de ambiente.
    Sem cadastro, usa a variável MOODUO_INFINITEPAY_* da conta (comportamento do piloto), se houver.
    """
    row = env.conn.execute("SELECT segredo_enc FROM infinitepay_credencial WHERE company_id=%s",
                           (company_id,)).fetchone()
    if row:
        return decifrar(row[0])
    if segredo_ref:
        return chave_do_ambiente(segredo_ref)
    raise InfinitePayErro("Cadastre a chave da API InfinitePay na conta da empresa antes de gerar links.")


def _auditar(env, company_id, acao: str) -> None:
    env.conn.execute("INSERT INTO infinitepay_credencial_historico (id, company_id, acao, usuario_id) "
                     "VALUES (%s, %s, %s, %s)", (uuid.uuid4(), company_id, acao, env.user_id))


def definir(env, company_id, valor: str) -> str:
    """Cadastra ou altera a chave da empresa (cifrada). Devolve 'cadastrar' ou 'alterar'."""
    exigir_administrador(env)
    cifrado = cifrar(valor)                      # falha antes de qualquer gravação se não houver chave-mestra
    antes = env.conn.execute("SELECT 1 FROM infinitepay_credencial WHERE company_id=%s", (company_id,)).fetchone()
    acao = "alterar" if antes else "cadastrar"
    env.conn.execute(
        "INSERT INTO infinitepay_credencial (company_id, segredo_enc, kid, cadastrado_em, cadastrado_por) "
        "VALUES (%s, %s, %s, now(), %s) ON CONFLICT (company_id) DO UPDATE SET "
        "segredo_enc = EXCLUDED.segredo_enc, kid = EXCLUDED.kid, cadastrado_em = now(), "
        "cadastrado_por = EXCLUDED.cadastrado_por",
        (company_id, cifrado, KID, env.user_id))
    _auditar(env, company_id, acao)
    return acao


def remover(env, company_id) -> bool:
    exigir_administrador(env)
    apagou = env.conn.execute("DELETE FROM infinitepay_credencial WHERE company_id=%s RETURNING 1",
                              (company_id,)).fetchone()
    if apagou:
        _auditar(env, company_id, "remover")
    return bool(apagou)

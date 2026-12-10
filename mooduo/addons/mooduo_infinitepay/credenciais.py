"""Chave da API InfinitePay por empresa, cifrada no banco (Fernet, autenticada).

* O Mooduo provisiona uma chave local persistente no primeiro cadastro, sem ajuste de ambiente.
* Credenciais antigas continuam usando a chave-mestra fornecida pelo servidor.
* O banco guarda só o texto cifrado, a data e quem cadastrou. O histórico (cadastrar/alterar/remover) não guarda valor.
* Nenhuma mensagem, exceção ou log traz a chave ou o texto cifrado.
"""

from __future__ import annotations

import base64
import os
import secrets
import stat
import tempfile
import uuid

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from mooduo.config import _diretorio_de_dados
from mooduo.orm import AccessError

from .cliente import InfinitePayErro, chave as chave_do_ambiente

VARIAVEL_MESTRA = "MOODUO_CHAVE_CIFRA_INFINITEPAY"
TAMANHO_MINIMO_MESTRA = 32
KID = "infinitepay-v1"
KID_LOCAL = "infinitepay-local-v1"
ARQUIVO_MESTRA = "infinitepay_master_key"
TAMANHO_MAXIMO_CHAVE = 500


class ChaveIndisponivel(InfinitePayErro):
    """Mensagem segura para a tela e o log: nunca traz valor de chave ou texto cifrado."""


def _mestra_local(*, criar: bool) -> str:
    arquivo = _diretorio_de_dados() / ARQUIVO_MESTRA
    indisponivel = "A proteção da chave da API está indisponível neste servidor. Nenhuma chave foi salva."
    try:
        if criar and not arquivo.exists():
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            # Publicação atômica sem sobrescrever: processos concorrentes leem a mesma chave.
            with tempfile.NamedTemporaryFile(dir=arquivo.parent, prefix=".infinitepay-", delete=False) as temp:
                provisoria = arquivo.parent / os.path.basename(temp.name)
                try:
                    temp.write(secrets.token_urlsafe(48).encode("ascii"))
                    temp.flush()
                    os.fsync(temp.fileno())
                    temp.close()
                    try:
                        os.link(provisoria, arquivo)
                    except FileExistsError:
                        pass
                finally:
                    provisoria.unlink()
        dados = arquivo.lstat()
        if not stat.S_ISREG(dados.st_mode) or (os.name == "posix" and dados.st_mode & 0o077):
            raise ChaveIndisponivel(indisponivel)
        mestra = arquivo.read_text(encoding="ascii")
        if len(mestra) != 64 or not all(c.isalnum() or c in "-_" for c in mestra):
            raise ChaveIndisponivel(indisponivel)
    except (OSError, UnicodeError):
        raise ChaveIndisponivel(indisponivel) from None
    return mestra


def _kid_para_gravar() -> str:
    return KID if os.environ.get(VARIAVEL_MESTRA) else KID_LOCAL


def _fernet(kid: str, *, criar: bool = False) -> Fernet:
    if kid == KID_LOCAL:
        mestra = _mestra_local(criar=criar)
    elif kid == KID:
        mestra = os.environ.get(VARIAVEL_MESTRA, "")
        if len(mestra) < TAMANHO_MINIMO_MESTRA:
            raise ChaveIndisponivel(
                "A proteção de uma credencial antiga está indisponível. Peça suporte antes de substituir a chave.")
    else:
        raise ChaveIndisponivel("O formato da credencial guardada não é reconhecido.")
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
    _fernet(_kid_para_gravar(), criar=True)


def cifrar(valor: str, kid: str | None = None) -> str:
    texto = _valor_valido(valor).encode("utf-8")
    return _fernet(kid or _kid_para_gravar(), criar=True).encrypt(texto).decode("ascii")


def decifrar(token: str, kid: str | None = None) -> str:
    fernet = _fernet(kid or _kid_para_gravar())
    try:
        return fernet.decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError):
        raise ChaveIndisponivel(
            "A chave da API guardada não pôde ser aberta. Peça suporte antes de substituir a chave.") from None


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
    row = env.conn.execute("SELECT segredo_enc, kid FROM infinitepay_credencial WHERE company_id=%s",
                           (company_id,)).fetchone()
    if row:
        return decifrar(row[0], row[1])
    if segredo_ref:
        return chave_do_ambiente(segredo_ref)
    raise InfinitePayErro("Cadastre a chave da API InfinitePay na conta da empresa antes de gerar links.")


def _auditar(env, company_id, acao: str) -> None:
    env.conn.execute("INSERT INTO infinitepay_credencial_historico (id, company_id, acao, usuario_id) "
                     "VALUES (%s, %s, %s, %s)", (uuid.uuid4(), company_id, acao, env.user_id))


def definir(env, company_id, valor: str) -> str:
    """Cadastra ou altera a chave da empresa (cifrada). Devolve 'cadastrar' ou 'alterar'."""
    exigir_administrador(env)
    kid = _kid_para_gravar()
    cifrado = cifrar(valor, kid)
    antes = env.conn.execute("SELECT 1 FROM infinitepay_credencial WHERE company_id=%s", (company_id,)).fetchone()
    acao = "alterar" if antes else "cadastrar"
    env.conn.execute(
        "INSERT INTO infinitepay_credencial (company_id, segredo_enc, kid, cadastrado_em, cadastrado_por) "
        "VALUES (%s, %s, %s, now(), %s) ON CONFLICT (company_id) DO UPDATE SET "
        "segredo_enc = EXCLUDED.segredo_enc, kid = EXCLUDED.kid, cadastrado_em = now(), "
        "cadastrado_por = EXCLUDED.cadastrado_por",
        (company_id, cifrado, kid, env.user_id))
    _auditar(env, company_id, acao)
    return acao


def remover(env, company_id) -> bool:
    exigir_administrador(env)
    apagou = env.conn.execute("DELETE FROM infinitepay_credencial WHERE company_id=%s RETURNING 1",
                              (company_id,)).fetchone()
    if apagou:
        _auditar(env, company_id, "remover")
    return bool(apagou)

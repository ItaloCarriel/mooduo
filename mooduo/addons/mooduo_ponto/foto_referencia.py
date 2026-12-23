"""Foto de referência do vínculo. Sem comparação facial, API pública ou uso em batidas.

Consumidores web futuros devem exigir sessão/CSRF e responder com
`Cache-Control: private, no-store`, sem logar o corpo nem aceitar referências em URL pública.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from io import BytesIO

from cryptography.fernet import Fernet, InvalidToken
from PIL import Image, ImageOps

from mooduo.config import settings
from mooduo.orm import AccessError, DomainError

LIMITE_UPLOAD = 4 * 1024 * 1024
LIMITE_PIXELS = 16_000_000
LADO_MAXIMO = 1024
MIME_NORMALIZADO = "image/jpeg"
CABECALHOS_PRIVADOS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
_FORMATOS = {"image/jpeg": "JPEG", "image/png": "PNG"}


def normalizar(dados: bytes, mime: str) -> bytes:
    """Decodifica uma imagem estática e reencoda os pixels sem metadados."""
    formato = _FORMATOS.get(mime)
    if formato is None:
        raise DomainError("Envie uma foto em JPEG ou PNG.")
    if not dados or len(dados) > LIMITE_UPLOAD:
        raise DomainError("A foto precisa ter até 4 MiB e não pode estar vazia.")
    try:
        with Image.open(BytesIO(dados), formats=[formato]) as origem:
            if origem.width * origem.height > LIMITE_PIXELS:
                raise DomainError("A foto precisa ter até 16 megapixels.")
            if getattr(origem, "n_frames", 1) != 1:
                raise DomainError("Envie uma foto estática.")
            origem.verify()
        with Image.open(BytesIO(dados), formats=[formato]) as origem:
            imagem = ImageOps.exif_transpose(origem).convert("RGB")
            imagem.thumbnail((LADO_MAXIMO, LADO_MAXIMO), Image.Resampling.LANCZOS)
            # Não deixe info (ICC, EXIF, XMP, comentário) acompanhar a saída.
            pixels = Image.new("RGB", imagem.size)
            pixels.paste(imagem)
            saida = BytesIO()
            pixels.save(saida, format="JPEG", quality=88)
            return saida.getvalue()
    except DomainError:
        raise
    except (OSError, SyntaxError, ValueError, OverflowError, Image.DecompressionBombError):
        raise DomainError("Não foi possível ler a foto. Use um JPEG ou PNG válido.") from None


def _autorizar(env):
    empresa = env.company_id
    if not empresa or not env.user_id or not env.conn.execute(
        """SELECT 1 FROM core_user u
           JOIN core_user_company uc ON uc.user_id = u.id AND uc.company_id = %s
           JOIN core_company c ON c.id = uc.company_id AND c.ativo
           WHERE u.id = %s AND u.ativo AND u.is_admin AND NOT u.portal""",
        (empresa, env.user_id),
    ).fetchone():
        raise AccessError("Só administradores da empresa ativa podem acessar a foto de referência.")
    return empresa


def _vinculo(env, vinculo_id, *, gravar: bool = False, travar: bool = False):
    empresa = _autorizar(env)
    # FOR UPDATE serializa cadastro/substituição/remoção para manter o evento correto.
    sql = """
        SELECT parceiro_id, ativo FROM ponto_vinculo
        WHERE id = %s AND company_id = %s
    """
    achado = env.conn.execute(sql + (" FOR UPDATE" if travar else ""), (vinculo_id, empresa)).fetchone()
    if achado is None:
        raise DomainError("Vínculo não encontrado na empresa ativa.")
    parceiro, ativo = achado
    if gravar and not ativo:
        raise DomainError("Ative o vínculo antes de cadastrar uma foto de referência.")
    return empresa, parceiro


def _cifra(empresa, vinculo_id, parceiro) -> Fernet:
    contexto = f"mooduo:ponto:foto-referencia:v1:{empresa}:{vinculo_id}:{parceiro}".encode()
    chave = hmac.digest(settings.secret_key.encode(), contexto, hashlib.sha256)
    return Fernet(base64.urlsafe_b64encode(chave))


def _auditar(env, empresa, vinculo_id, acao: str):
    env.conn.execute(
        """INSERT INTO ponto_foto_referencia_evento (company_id, vinculo_id, ator_id, acao)
           VALUES (%s, %s, %s, %s)""",
        (empresa, vinculo_id, env.user_id, acao),
    )


def tem(env, vinculo_id) -> bool:
    empresa, parceiro = _vinculo(env, vinculo_id)
    return env.conn.execute(
        """SELECT 1 FROM ponto_foto_referencia WHERE company_id = %s AND vinculo_id = %s AND parceiro_id = %s""",
        (empresa, vinculo_id, parceiro),
    ).fetchone() is not None


def guardar(env, vinculo_id, dados: bytes, mime: str, *, esperado=None) -> None:
    """Guarda só a versão atual, dentro da transação do chamador."""
    alvo = _vinculo(env, vinculo_id, gravar=True)
    if esperado is not None and str(alvo[1]) != str(esperado):
        raise DomainError("O funcionário do vínculo mudou. Abra novamente a identificação.")
    foto = normalizar(dados, mime)
    empresa, parceiro = _vinculo(env, vinculo_id, gravar=True, travar=True)
    if (empresa, parceiro) != alvo:
        raise DomainError("O funcionário do vínculo mudou durante o envio. Confira antes de tentar novamente.")
    anterior = env.conn.execute(
        """SELECT 1 FROM ponto_foto_referencia WHERE company_id = %s AND vinculo_id = %s AND parceiro_id = %s""",
        (empresa, vinculo_id, parceiro),
    ).fetchone()
    foto_cifrada = _cifra(empresa, vinculo_id, parceiro).encrypt(foto)
    env.conn.execute(
        """INSERT INTO ponto_foto_referencia (vinculo_id, company_id, parceiro_id, foto_cifrada)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (vinculo_id) DO UPDATE
             SET foto_cifrada = EXCLUDED.foto_cifrada, atualizado_em = clock_timestamp()""",
        (vinculo_id, empresa, parceiro, foto_cifrada),
    )
    _auditar(env, empresa, vinculo_id, "substituiu" if anterior else "cadastrou")


def ler(env, vinculo_id) -> bytes | None:
    empresa, parceiro = _vinculo(env, vinculo_id)
    row = env.conn.execute(
        "SELECT foto_cifrada FROM ponto_foto_referencia WHERE company_id = %s AND vinculo_id = %s AND parceiro_id = %s",
        (empresa, vinculo_id, parceiro),
    ).fetchone()
    if row is None:
        return None
    try:
        foto = _cifra(empresa, vinculo_id, parceiro).decrypt(bytes(row[0]))
    except InvalidToken:
        raise DomainError("Foto de referência indisponível. Cadastre-a novamente.") from None
    _auditar(env, empresa, vinculo_id, "visualizou")
    return foto


def remover(env, vinculo_id, *, esperado=None) -> bool:
    empresa, parceiro = _vinculo(env, vinculo_id, travar=True)
    if esperado is not None and str(parceiro) != str(esperado):
        raise DomainError("O funcionário do vínculo mudou. Abra novamente a identificação.")
    apagado = env.conn.execute(
        """DELETE FROM ponto_foto_referencia
           WHERE company_id = %s AND vinculo_id = %s AND parceiro_id = %s RETURNING vinculo_id""",
        (empresa, vinculo_id, parceiro),
    ).fetchone()
    if apagado:
        _auditar(env, empresa, vinculo_id, "removeu")
    return bool(apagado)

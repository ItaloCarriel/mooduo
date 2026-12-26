"""Exportação/abertura de layout editorial aprovado, sem banco no publicador."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import re
import stat

from . import paginas

MAX_LAYOUT = 32 * 1024 * 1024
_CHAVES = {"empresa", "dados", "ramos", "paginas", "documentos", "tema", "aceite", "imagens"}
_DADOS = {"encarregado_nome", "encarregado_email", "encarregado_canal", "link_demo", "link_entrar",
          "redes", "trial_cta"}
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def exportar(dados, destino):
    """Cria arquivo privado e retorna SHA256; não exporta preço/contato antigos."""
    p = pathlib.Path(destino)
    if not p.is_absolute():
        raise ValueError("Informe caminho absoluto.")
    obj = {"empresa": {"cnpj": dados.empresa["cnpj"]},
           "dados": {k: v for k, v in dados.dados.items() if k in _DADOS},
           "ramos": dados.ramos, "paginas": dados.paginas, "documentos": dados.documentos,
           "tema": dados.tema, "aceite": dados.aceite,
           "imagens": {i: [ext, base64.b64encode(conteudo).decode("ascii")]
                       for i, (ext, conteudo) in dados.imagens.items()}}
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode()
    if len(raw) > MAX_LAYOUT:
        raise ValueError("Layout excede o tamanho permitido.")
    # Exclusivo e sem sobrescrever uma revisão aprovada.
    fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        p.unlink(missing_ok=True)
        raise
    return hashlib.sha256(raw).hexdigest()


def carregar(destino, sha256):
    p = pathlib.Path(destino)
    if not p.is_absolute() or p.is_symlink() or not re.fullmatch(r"[0-9a-f]{64}", sha256 or ""):
        raise ValueError("Layout ou revisão inválidos.")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as inp:
        st = os.fstat(inp.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077 or st.st_size > MAX_LAYOUT:
            raise ValueError("Layout não protegido.")
        raw = inp.read(MAX_LAYOUT + 1)
    if len(raw) > MAX_LAYOUT or hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("Layout difere da revisão aprovada.")
    obj = json.loads(raw)
    if (not isinstance(obj, dict) or set(obj) != _CHAVES or set(obj["empresa"]) != {"cnpj"}
            or not set(obj["dados"]) <= _DADOS):
        raise ValueError("Layout inválido.")
    imgs = {}
    for i, (ext, conteudo) in obj.pop("imagens").items():
        if not _UUID.fullmatch(i) or ext not in paginas._EXTENSAO_SRC:
            raise ValueError("Imagem inválida.")
        bytes_img = base64.b64decode(conteudo, validate=True)
        if len(bytes_img) > 2 * 1024 * 1024:
            raise ValueError("Imagem excede limite.")
        imgs[i] = (ext, bytes_img)
    return paginas.DadosSite(**obj, imagens=imgs)

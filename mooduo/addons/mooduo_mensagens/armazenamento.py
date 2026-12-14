"""Arquivos dos anexos, endereçados pelo conteúdo (sha256), um por conteúdo e por empresa.

Onde fica (``MOODUO_ANEXOS_ARMAZENAMENTO``):

* ``banco`` (padrão): no próprio PostgreSQL, como o ``svc.anexo`` de hoje. Entra no backup do banco (pg_dump).
* ``disco``: em ``MOODUO_ANEXOS_DIR/<empresa>/<sha[:2]>/<sha>`` (padrão: ``<pasta de dados>/anexos``, o volume
  ``mooduo_data`` no Docker). O backup do banco **não** leva esses arquivos.

O tipo é detectado pelo conteúdo, não pelo nome. Sem dedupe entre empresas (não revela que um arquivo existe em outra).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from mooduo import clock
from mooduo.uuid7 import uuid7

from .acesso import MensagensErro

LIMITE_MAXIMO_MB = 20                      # o mesmo da saída de e-mail (mooduo_email/servico.py)
# Tipos aceitos (detectados pelo conteúdo). Executáveis, HTML e scripts ficam de fora.
TIPOS_ACEITOS = {
    "image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf", "text/plain", "text/csv",
    "application/zip", "application/xml",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/msword", "application/vnd.ms-excel",
}
# Áudio e vídeo: só onde o chamador pede (o chat interno). O chatter da OS continua com a lista acima.
TIPOS_MIDIA = {
    "audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/wav", "audio/aac",
    "video/webm", "video/mp4", "video/quicktime", "video/ogg",
}


def modo() -> str:
    m = (os.getenv("MOODUO_ANEXOS_ARMAZENAMENTO") or "banco").strip().lower()
    return m if m in ("banco", "disco") else "banco"


def pasta() -> Path:
    if os.getenv("MOODUO_ANEXOS_DIR"):
        base = Path(os.environ["MOODUO_ANEXOS_DIR"])
    else:
        from mooduo.config import _diretorio_de_dados

        base = _diretorio_de_dados() / "anexos"
    return base


def limite_bytes(env) -> int:
    mb = LIMITE_MAXIMO_MB
    try:
        from mooduo.addons.mooduo_settings.models import get_value

        valor = int(get_value(env, "mensagens.limite_anexo_mb") or LIMITE_MAXIMO_MB)
        mb = max(1, min(LIMITE_MAXIMO_MB, valor))
    except Exception:  # noqa: BLE001
        pass
    return mb * 1024 * 1024


def detectar(dados: bytes, nome: str = "") -> str | None:
    """Tipo do arquivo pelo conteúdo (o nome só desempata entre formatos ZIP do Office e texto)."""
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if dados[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    if dados[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if dados[:5] == b"%PDF-":
        return "application/pdf"
    midia = _midia(dados, nome)
    if midia:
        return midia
    if dados[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":          # Office antigo (OLE)
        return "application/vnd.ms-excel" if nome.lower().endswith(".xls") else "application/msword"
    if dados[:4] == b"PK\x03\x04":
        n = nome.lower()
        if n.endswith(".docx"):
            return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if n.endswith(".xlsx"):
            return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if n.endswith(".pptx"):
            return "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        return "application/zip"
    amostra = dados[:4096]
    if b"\x00" in amostra:
        return None
    try:
        texto = amostra.decode("utf-8")
    except UnicodeDecodeError:
        try:
            texto = amostra.decode("latin-1")
        except UnicodeDecodeError:                                   # pragma: no cover
            return None
    t = texto.lstrip().lower()
    if t.startswith(("<!doctype html", "<html", "<script", "<svg")) or "<script" in t:
        return "text/html"                                           # recusado (TIPOS_ACEITOS não tem)
    if t.startswith("<?xml"):
        return "application/xml"
    return "text/csv" if nome.lower().endswith(".csv") else "text/plain"


_MARCAS_IMAGEM = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis"}


def _midia(dados: bytes, nome: str = "") -> str | None:
    """Áudio e vídeo pelo cabeçalho. WebM e Ogg dizem se têm imagem pela trilha; o resto, pela marca do contêiner."""
    if dados[:4] == b"\x1a\x45\xdf\xa3":                          # EBML: WebM (o MediaRecorder do navegador grava assim)
        if b"webm" not in dados[:64]:
            return None                                            # Matroska (.mkv) fica de fora
        cluster = dados.find(b"\x1f\x43\xb6\x75", 0, 65536)       # as trilhas vêm antes do 1º Cluster (os dados)
        cab = dados[:cluster] if cluster > 0 else dados[:4096]
        return "video/webm" if b"\x83\x81\x01" in cab else "audio/webm"   # TrackType 1 = vídeo
    if dados[:4] == b"OggS":
        return "video/ogg" if b"theora" in dados[:4096] else "audio/ogg"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WAVE":
        return "audio/wav"
    if dados[4:8] == b"ftyp":
        tam = int.from_bytes(dados[:4], "big")
        marcas = {dados[i:i + 4] for i in range(8, min(max(tam, 12), 64), 4)}
        if marcas & _MARCAS_IMAGEM:
            return None                                            # HEIC/AVIF (foto do iPhone): não é vídeo
        cab = dados[:65536]
        # áudio: marca M4A, nome .m4a (gravador do celular, com o índice no fim) ou só trilha de som no começo
        if (dados[8:12] in (b"M4A ", b"M4B ") or nome.lower().endswith((".m4a", ".m4b"))
                or (b"soun" in cab and b"vide" not in cab)):
            return "audio/mp4"
        if dados[8:12] == b"qt  ":
            return "video/quicktime"
        return "video/mp4"
    id3 = dados[:3] == b"ID3" and dados[3:4] in (b"\x02", b"\x03", b"\x04") and dados[4:5] == b"\x00"   # versão de verdade
    if id3 or dados[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if dados[:2] in (b"\xff\xf1", b"\xff\xf9"):
        return "audio/aac"
    return None


def sha256(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def guardar(env, company_id, dados: bytes, nome: str = "", *, midia: bool = False) -> tuple:
    """Guarda (ou reaproveita) o conteúdo e devolve ``(arquivo_id, sha256, mime, tamanho)``.

    Recusa vazio, grande demais ou tipo não aceito (``MensagensErro``). ``midia=True`` aceita também áudio e vídeo."""
    if not dados:
        raise MensagensErro("Escolha um arquivo.")
    limite = limite_bytes(env)
    if len(dados) > limite:
        raise MensagensErro(f"Arquivo grande demais (máximo {limite // (1024 * 1024)} MB).")
    mime = detectar(dados, nome)
    if mime not in TIPOS_ACEITOS and not (midia and mime in TIPOS_MIDIA):
        if midia:
            raise MensagensErro("Tipo de arquivo não aceito. Envie imagem, vídeo, áudio, PDF, texto, planilha ou "
                                "documento do Office.")
        raise MensagensErro("Tipo de arquivo não aceito. Envie imagem, PDF, texto, planilha ou documento do Office.")
    h = sha256(dados)
    linha = env.conn.execute("SELECT id FROM msg_arquivo WHERE company_id = %s AND sha256 = %s",
                             (company_id, h)).fetchone()
    if linha:
        return linha[0], h, mime, len(dados)
    ident = uuid7()
    if modo() == "disco":
        chave = f"{company_id}/{h[:2]}/{h}"
        destino = pasta() / chave
        destino.parent.mkdir(parents=True, exist_ok=True)
        if not destino.exists():
            tmp = destino.with_suffix(".tmp")
            tmp.write_bytes(dados)
            os.replace(tmp, destino)
        env.conn.execute(
            """INSERT INTO msg_arquivo (id, company_id, sha256, tamanho, mime, armazenamento, chave, criado_em)
               VALUES (%s, %s, %s, %s, %s, 'disco', %s, %s) ON CONFLICT (company_id, sha256) DO NOTHING""",
            (ident, company_id, h, len(dados), mime, chave, clock.now()))
    else:
        env.conn.execute(
            """INSERT INTO msg_arquivo (id, company_id, sha256, tamanho, mime, armazenamento, conteudo, criado_em)
               VALUES (%s, %s, %s, %s, %s, 'banco', %s, %s) ON CONFLICT (company_id, sha256) DO NOTHING""",
            (ident, company_id, h, len(dados), mime, dados, clock.now()))
    linha = env.conn.execute("SELECT id FROM msg_arquivo WHERE company_id = %s AND sha256 = %s",
                             (company_id, h)).fetchone()
    return linha[0], h, mime, len(dados)


def ler(env, arquivo_id) -> tuple[bytes, str | None] | None:
    """Conteúdo e tipo do arquivo (RLS: só da empresa que a transação enxerga). Confere o sha256 ao ler do disco."""
    linha = env.conn.execute(
        "SELECT armazenamento, conteudo, chave, mime, sha256 FROM msg_arquivo WHERE id = %s", (arquivo_id,)).fetchone()
    if not linha:
        return None
    armaz, conteudo, chave, mime, h = linha
    if armaz == "banco":
        return bytes(conteudo or b""), mime
    caminho = pasta() / (chave or "")
    if not chave or not caminho.is_file():
        return None
    dados = caminho.read_bytes()
    if sha256(dados) != h:                    # arquivo trocado ou corrompido no disco: não entrega
        return None
    return dados, mime


def coletar_orfaos(env, dias: int = 30) -> int:
    """GC: apaga arquivo sem nenhum anexo que o use há mais de ``dias`` (só da empresa da transação). Devolve quantos."""
    linhas = env.conn.execute(
        """DELETE FROM msg_arquivo q
            WHERE q.criado_em < now() - make_interval(days => %s)
              AND NOT EXISTS (SELECT 1 FROM msg_anexo x WHERE x.arquivo_id = q.id)
        RETURNING armazenamento, chave""", (int(dias),)).fetchall()
    for armaz, chave in linhas:
        if armaz == "disco" and chave:
            try:
                (pasta() / chave).unlink(missing_ok=True)
            except OSError:                                          # pragma: no cover
                pass
    return len(linhas)

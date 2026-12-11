"""Sete posições da ficha. As imagens e vínculos antigos continuam sendo a fonte da loja."""

from __future__ import annotations

import io

from ..mooduo_website import midia
from ..mooduo_website.servico_erro import SiteErro
from . import ficha_publica as D, servico as S

SLOTS = 7
MAX_VIDEO = 16 * 1024 * 1024
SEGUNDOS = 30
MIME_VIDEO = "video/mp4"
PREFIXO_PRIVADO = "ecommerce/"


def _validar_video(dados):
    import av

    erro = "Envie um vídeo MP4 (H.264, até 30 s e 16 MB), com resolução máxima de 1920 × 1080 ou 1080 × 1920."
    if len(dados) > MAX_VIDEO or len(dados) < 20 or dados[4:8] != b"ftyp":
        raise SiteErro(erro)
    try:
        with av.open(io.BytesIO(dados), mode="r", format="mp4") as clip:
            videos, audios = list(clip.streams.video), list(clip.streams.audio)
            if (len(videos) != 1 or len(audios) > 1 or len(clip.streams) != len(videos) + len(audios)
                    or (audios and audios[0].codec_context.name != "aac")):
                raise ValueError
            stream = videos[0]
            codec = stream.codec_context
            if (codec.name != "h264" or not 0 < clip.duration <= SEGUNDOS * av.time_base
                    or not 1 <= min(codec.width, codec.height) <= 1080
                    or not max(codec.width, codec.height) <= 1920):
                raise ValueError
            codec.thread_count = 2
            capa = None
            for i, frame in enumerate(clip.decode(stream)):
                if (i >= 1800 or frame.time is None or not -0.1 <= frame.time <= SEGUNDOS
                        or not 1 <= min(frame.width, frame.height) <= 1080
                        or max(frame.width, frame.height) > 1920):
                    raise ValueError
                if capa is None:
                    tamanho = min(1.0, 720 / max(frame.width, frame.height))
                    capa = frame.reformat(width=max(1, int(frame.width * tamanho)),
                                          height=max(1, int(frame.height * tamanho)), format="rgb24").to_image()
            if capa is None:
                raise ValueError
            return capa
    except (av.FFmpegError, ValueError, TypeError, OverflowError, OSError):
        raise SiteErro(erro) from None


def _validar_imagem(dados):
    from PIL import Image, UnidentifiedImageError

    if len(dados) > midia.MAX_ENVIO:
        raise SiteErro("Imagem grande demais (máximo 8 MB).")
    try:
        with Image.open(io.BytesIO(dados)) as im:
            if im.format not in {"JPEG", "PNG", "WEBP"} or im.width * im.height > 24_000_000:
                raise ValueError
            im.verify()
    except (UnidentifiedImageError, ValueError, OSError, Image.DecompressionBombError):
        raise SiteErro("Envie uma imagem JPEG, PNG ou WebP válida.") from None


def formatar(dados):
    if len(dados) >= 12 and dados[4:8] == b"ftyp":
        return MIME_VIDEO, _validar_video(dados)
    _validar_imagem(dados)
    return "image/jpeg", None


def slots(env, site, pid):
    capa = S._rows(env, """SELECT COALESCE(p.capa_video_id,p.imagem_id) midia_id,
        COALESCE(m.mime,'') mime, 0 posicao
        FROM ecommerce_publicacao p LEFT JOIN site_midia m ON m.id=COALESCE(p.capa_video_id,p.imagem_id)
          AND m.company_id=p.company_id AND m.site_id=p.site_id
        WHERE p.company_id=%s AND p.site_id=%s AND p.produto_id=%s""", (env.company_id, site.id, pid))
    return {i["posicao"]: i for i in capa + D.fotos(env, site, pid) if i["midia_id"]}


def bloquear(env, site, pid):
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(site.id) + str(pid),))


def _garantir_publicacao(env, site, pid):
    if not S.catalogo(env, site, produtos=[pid], limite=1):
        raise S.LojaErro("Produto não encontrado nesta loja.")
    env.conn.execute("""INSERT INTO ecommerce_publicacao(id,company_id,site_id,produto_id,publicado)
        VALUES (gen_random_uuid(),%s,%s,%s,false) ON CONFLICT (site_id,produto_id) DO NOTHING""",
        (env.company_id, site.id, pid))


def vincular(env, site, pid, posicao, nome, dados):
    if not 0 <= posicao < SLOTS:
        raise S.LojaErro("Posição de mídia inválida.")
    tipo, poster = formatar(dados)
    bloquear(env, site, pid)
    _garantir_publicacao(env, site, pid)
    if poster is not None:
        rec = midia.guardar_corpo(env, site, nome, dados, MIME_VIDEO, None, None, prefixo=PREFIXO_PRIVADO)
        if posicao == 0:
            buf = io.BytesIO()
            poster.save(buf, format="JPEG", quality=83)
            foto = midia.guardar(env, site, "Capa do vídeo", buf.getvalue(), prefixo=PREFIXO_PRIVADO)
            _atualizar_capa(env, site, pid, foto.id, rec.id)
            return
    else:
        rec = midia.guardar(env, site, nome, dados, prefixo=PREFIXO_PRIVADO)
        if posicao == 0:
            _atualizar_capa(env, site, pid, rec.id, None)
            return
    env.conn.execute("""INSERT INTO ecommerce_foto(company_id,site_id,produto_id,midia_id,posicao)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (company_id,site_id,produto_id,posicao) DO UPDATE SET midia_id=EXCLUDED.midia_id""",
        (env.company_id, site.id, pid, rec.id, posicao))


def _atualizar_capa(env, site, pid, foto, video):
    env.conn.execute("""UPDATE ecommerce_publicacao SET imagem_id=%s,capa_video_id=%s
        WHERE company_id=%s AND site_id=%s AND produto_id=%s""",
        (foto, video, env.company_id, site.id, pid))


def limpar_video_da_capa(env, site, pid):
    env.conn.execute("""UPDATE ecommerce_publicacao SET capa_video_id=NULL
        WHERE company_id=%s AND site_id=%s AND produto_id=%s""", (env.company_id, site.id, pid))


def remover(env, site, pid, posicao):
    if not 0 <= posicao < SLOTS:
        raise S.LojaErro("Posição de mídia inválida.")
    bloquear(env, site, pid)
    if not S.catalogo(env, site, produtos=[pid], limite=1):
        raise S.LojaErro("Produto não encontrado nesta loja.")
    if posicao == 0:
        _atualizar_capa(env, site, pid, None, None)
    else:
        env.conn.execute("""DELETE FROM ecommerce_foto
            WHERE company_id=%s AND site_id=%s AND produto_id=%s AND posicao=%s""",
            (env.company_id, site.id, pid, posicao))

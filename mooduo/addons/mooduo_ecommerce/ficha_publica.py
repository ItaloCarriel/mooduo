"""Mídias e detalhes próprios da publicação de cada loja."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

from .servico import LojaErro, _rows


def normalizar_video(valor: str) -> str:
    valor = valor.strip()
    if not valor:
        return ""
    try:
        url = urlsplit(valor)
        if (len(valor) > 400 or url.scheme != "https" or url.netloc not in
                {"youtube.com", "www.youtube.com", "youtu.be", "vimeo.com", "www.vimeo.com"}):
            raise ValueError
        if url.netloc == "youtu.be":
            ident = url.path.strip("/")
        elif url.netloc.endswith("youtube.com"):
            if url.path == "/watch":
                ident = parse_qs(url.query).get("v", [""])[0]
            elif url.path.startswith("/shorts/"):
                ident = url.path[8:]
            else:
                raise ValueError
        else:
            ident = url.path.strip("/")
            if not re.fullmatch(r"[0-9]{1,15}", ident):
                raise ValueError
            return "https://vimeo.com/" + ident
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", ident):
            raise ValueError
        return "https://www.youtube.com/watch?v=" + ident
    except ValueError as exc:
        raise LojaErro("Informe um vídeo HTTPS válido do YouTube ou Vimeo.") from exc


def fotos(env, site, pid):
    return _rows(env, """SELECT f.midia_id,f.posicao,m.mime FROM ecommerce_foto f
        JOIN site_midia m ON m.company_id=f.company_id AND m.site_id=f.site_id AND m.id=f.midia_id
        WHERE f.company_id=%s AND f.site_id=%s AND f.produto_id=%s ORDER BY f.posicao""",
        (env.company_id, site.id, pid))


def posicao_livre(env, site, pid):
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(site.id) + str(pid),))
    usada = {r["posicao"] for r in fotos(env, site, pid)}
    posicao = next((i for i in range(1, 7) if i not in usada), None)
    if posicao is None:
        raise LojaErro("A galeria aceita até seis posições adicionais.")
    return posicao


def acrescentar_foto(env, site, pid, midia_id, posicao):
    env.conn.execute("""INSERT INTO ecommerce_foto(company_id,site_id,produto_id,midia_id,posicao)
        VALUES (%s,%s,%s,%s,%s)""", (env.company_id, site.id, pid, midia_id, posicao))


def remover_foto(env, site, pid, midia_id):
    env.conn.execute("""DELETE FROM ecommerce_foto WHERE company_id=%s AND site_id=%s
                     AND produto_id=%s AND midia_id=%s""", (env.company_id, site.id, pid, midia_id))


def variantes(env, site, grupo):
    if not grupo:
        return []
    return [r[0] for r in env.conn.execute("""SELECT produto_id FROM ecommerce_publicacao
        WHERE company_id=%s AND site_id=%s AND publicado AND grupo_variante=%s AND rotulo_variante<>''
        ORDER BY rotulo_variante,produto_id LIMIT 30""", (env.company_id,site.id,grupo))]


def salvar_detalhes(env, site, pid, video, garantia, grupo, rotulo):
    env.conn.execute("""UPDATE ecommerce_publicacao SET video_url=%s, garantia=%s,
        grupo_variante=%s, rotulo_variante=%s WHERE company_id=%s AND site_id=%s AND produto_id=%s""",
        (video, garantia, grupo, rotulo, env.company_id, site.id, pid))

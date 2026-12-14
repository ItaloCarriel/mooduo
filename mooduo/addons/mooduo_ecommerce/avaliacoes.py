"""Avaliações moderadas de clientes da própria loja."""
from __future__ import annotations

import io
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError

from . import servico as S

MAX_FOTO = 2 * 1024 * 1024
ESTADOS = {"pendente", "publicada", "oculta"}
ORDENS = {"recentes": "criado_em DESC,id DESC", "maiores": "nota DESC,criado_em DESC,id DESC",
          "menores": "nota ASC,criado_em DESC,id DESC"}


def _foto(dados):
    if not dados:
        return None
    if len(dados) > MAX_FOTO:
        raise S.LojaErro("Envie uma foto de até 2 MB.")
    try:
        with Image.open(io.BytesIO(dados), formats=("JPEG", "PNG", "WEBP")) as img:
            if img.width * img.height > 12_000_000 or getattr(img, "n_frames", 1) != 1:
                raise ValueError
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((960, 960))
            img.info.clear()
            out = io.BytesIO()
            img.save(out, "JPEG", quality=77, optimize=True)
            foto = out.getvalue()
            if len(foto) > 512 * 1024:
                raise ValueError
            return foto
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise S.LojaErro("Envie uma foto JPG, PNG ou WebP estática válida.") from None


def comprou(env, site, cliente, produto):
    if not cliente:
        return False
    return bool(env.conn.execute("""SELECT 1 FROM ecommerce_pedido p
      WHERE p.company_id=%s AND p.site_id=%s AND p.cliente_loja_id=%s
        AND p.estado='pago' AND p.itens @> jsonb_build_array(jsonb_build_object('id',%s::text))
      LIMIT 1""", (env.company_id, site.id, cliente, str(produto))).fetchone())


def enviar(env, site, cliente, produto, nota, comentario, dados_foto=None):
    if not S.catalogo(env, site, publicar=True, produtos=[produto], limite=1):
        raise S.LojaErro("Este produto não está disponível nesta loja.")
    if not comprou(env, site, cliente, produto):
        raise S.LojaErro("Somente quem comprou e pagou este produto nesta loja pode avaliar.")
    if type(nota) is not int or not 1 <= nota <= 5:
        raise S.LojaErro("Selecione uma nota de 1 a 5.")
    comentario = comentario.strip()
    if len(comentario) > 1500 or "\x00" in comentario:
        raise S.LojaErro("Escreva um comentário de até 1.500 caracteres.")
    if env.conn.execute("""SELECT 1 FROM ecommerce_avaliacao
        WHERE company_id=%s AND site_id=%s AND produto_id=%s AND cliente_id=%s""",
        (env.company_id, site.id, produto, cliente)).fetchone():
        raise S.LojaErro("Você já enviou uma avaliação deste produto.")
    foto = _foto(dados_foto)
    row = env.conn.execute("""INSERT INTO ecommerce_avaliacao
        (id,company_id,site_id,produto_id,cliente_id,nota,comentario,foto)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (company_id,site_id,produto_id,cliente_id) DO NOTHING RETURNING id""",
        (uuid.uuid4(), env.company_id, site.id, produto, cliente, nota, comentario, foto)).fetchone()
    if not row:
        raise S.LojaErro("Você já enviou uma avaliação deste produto.")
    return row[0]


def publicas(env, site, produto, *, cliente=None, nota=0, ordem="recentes", pagina=1):
    where = "company_id=%s AND site_id=%s AND produto_id=%s AND estado='publicada'"
    dados = (env.company_id, site.id, produto)
    hist = dict(env.conn.execute("SELECT nota,count(*) FROM ecommerce_avaliacao WHERE "+where+" GROUP BY nota", dados))
    total = sum(hist.values())
    filtro = where + (" AND nota=%s" if nota else "")
    linhas = S._rows(env, "SELECT id,nota,comentario,criado_em,(foto IS NOT NULL) tem_foto FROM ecommerce_avaliacao WHERE "
                    +filtro+" ORDER BY "+ORDENS.get(ordem, ORDENS["recentes"])+" LIMIT 11 OFFSET %s",
                    dados + ((nota,) if nota else ()) + ((pagina-1)*10,))
    fotos = S._rows(env, "SELECT id,nota FROM ecommerce_avaliacao WHERE "+where+
                    " AND foto IS NOT NULL ORDER BY criado_em DESC,id DESC LIMIT 8", dados)
    minha = env.conn.execute("""SELECT estado FROM ecommerce_avaliacao
      WHERE company_id=%s AND site_id=%s AND produto_id=%s AND cliente_id=%s""",
      (*dados, cliente)).fetchone() if cliente else None
    return {"media": sum(k*v for k,v in hist.items())/total if total else 0, "total": total,
            "distribuicao": [(n,hist.get(n,0)) for n in range(5,0,-1)], "linhas": linhas[:10], "fotos": fotos,
            "mais": len(linhas)>10, "pagina": pagina, "nota": nota, "ordem": ordem if ordem in ORDENS else "recentes",
            "pode_enviar": not minha and comprou(env,site,cliente,produto), "minha": minha[0] if minha else None}


def foto(env, site, fid, *, publica):
    filtro = " AND estado='publicada'" if publica else ""
    r = env.conn.execute("SELECT foto,produto_id FROM ecommerce_avaliacao "
        "WHERE company_id=%s AND site_id=%s AND id=%s AND foto IS NOT NULL"+filtro,
        (env.company_id, site.id, fid)).fetchone()
    if not r or (publica and not S.catalogo(env, site, publicar=True, produtos=[r[1]], limite=1)):
        return None
    return bytes(r[0])


def moderacao(env, site, estado, pagina):
    return S._rows(env, """SELECT a.id,a.nota,a.comentario,a.estado,a.criado_em,p.nome produto,
      (a.foto IS NOT NULL) tem_foto FROM ecommerce_avaliacao a
      JOIN core_produto p ON p.id=a.produto_id
      WHERE a.company_id=%s AND a.site_id=%s AND a.estado=%s
      ORDER BY a.criado_em DESC,a.id DESC LIMIT 31 OFFSET %s""",
      (env.company_id, site.id, estado, (pagina-1)*30))


def moderar(env, site, rid, estado):
    if estado not in {"publicada", "oculta"}:
        raise S.LojaErro("Situação inválida.")
    return bool(env.conn.execute("""UPDATE ecommerce_avaliacao SET estado=%s,moderado_em=now()
        WHERE company_id=%s AND site_id=%s AND id=%s RETURNING id""",
        (estado, env.company_id, site.id, rid)).fetchone())

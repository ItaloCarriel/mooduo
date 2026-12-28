"""Casos de uso do site: modelo, páginas, rascunho, publicação e endereço.

O visitante nunca lê o rascunho. Publicar grava uma linha imutável em ``site.versao``
e um evento ``site.pagina.publicada`` na mesma transação.
"""

from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
import uuid

from mooduo import clock
from mooduo.modules.presenca import modulo_instalado
from mooduo.orm import Filter
from mooduo.uuid7 import uuid7

from . import models as _models  # noqa: F401  (registra os modelos)
from .blocos import PALETA_EMPRESA, paleta, tema_limpo, validar_arvore
from .modelos import CODIGOS, paginas_do_modelo
from .servico_erro import SiteErro

_log = logging.getLogger(__name__)

RESERVADOS = {"www", "app", "api", "admin", "mail", "site", "sites", "mooduo", "static", "cdn", "s"}
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DOM = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")


def site_da_empresa(env):
    return env["site.site"].search(limit=1)


def _slug(texto: str) -> str:
    base = unicodedata.normalize("NFD", texto or "")
    base = "".join(c for c in base if unicodedata.category(c) != "Mn").lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return base[:48]


def _chave_livre(env, chave: str, site_id=None) -> None:
    chave = (chave or "").strip().lower()
    if not chave or chave in RESERVADOS or not _SLUG.match(chave):
        raise SiteErro("Esse endereço não pode ser usado. Use letras, números e hífen.")
    row = env.conn.execute(
        "SELECT site_id FROM site_endereco WHERE chave = %s", (chave,)).fetchone()
    if row and row[0] != site_id:
        raise SiteErro("Esse endereço já está em uso. Escolha outro.")


def _gravar_chave(env, site, chave: str, tipo: str) -> None:
    env.conn.execute("DELETE FROM site_endereco WHERE site_id = %s AND tipo = %s", (site.id, tipo))
    env.conn.execute(
        "INSERT INTO site_endereco (chave, tipo, company_id, site_id) VALUES (%s,%s,%s,%s)",
        (chave, tipo, env.company_id, site.id))


def _subdominio_para(env, nome: str):
    base = _slug(nome) or "loja"
    if base in RESERVADOS:
        base = base + "-loja"
    candidato = base
    n = 2
    while True:
        row = env.conn.execute("SELECT 1 FROM site_endereco WHERE chave = %s", (candidato,)).fetchone()
        if not row:
            return candidato
        candidato = f"{base}-{n}"
        n += 1
        if n > 50:
            raise SiteErro("Não achei um endereço livre para o site.")


def _caminho(env, slug: str, parent_id) -> str:
    slug = slug or ""
    if not parent_id:
        return "/" if not slug else "/" + slug
    pai = env["site.pagina"].browse([parent_id])
    if not pai:
        raise SiteErro("A página pai não está neste site.")
    base = (pai.caminho or "/").rstrip("/")
    return (base + "/" + slug) if slug else pai.caminho


def _menu_da_pagina(env, pagina):
    return env["site.menu"].search(Filter.eq("pagina_id", pagina.id), limit=1)


def _sincronizar_menu(env, pagina, rotulo: str | None = None, nome_antes: str | None = None) -> None:
    menu = _menu_da_pagina(env, pagina)
    pai_menu = None
    if pagina.parent_id:
        pai = env["site.pagina"].browse([pagina.parent_id])
        if pai:
            achou = _menu_da_pagina(env, pai)
            pai_menu = achou.id if achou else None
    # página fora do menu ("Está no menu" desligado) deixa o item inativo; a página continua no ar
    vals = {"rotulo": rotulo or pagina.nome, "url": pagina.caminho, "ordem": pagina.ordem or 10,
            "parent_id": pai_menu, "ativo": bool(pagina.ativo) and pagina.no_menu is not False}
    if menu:
        if menu.personalizado:               # ordem e item pai escolhidos no editor de menu ficam
            novo = {"url": vals["url"], "ativo": vals["ativo"]}
            if rotulo and nome_antes is not None and menu.rotulo == nome_antes:
                novo["rotulo"] = rotulo      # o rótulo era o nome da página: acompanha a troca de nome
            vals = novo
        menu.write(vals)
        return
    env["site.menu"].create({**vals, "site_id": pagina.site_id, "pagina_id": pagina.id})


def _descendentes(env, pagina_id) -> set:
    saida, fila = set(), [pagina_id]
    while fila:
        atual = fila.pop()
        for filho in env["site.pagina"].search(Filter.eq("parent_id", atual)):
            if filho.id not in saida:
                saida.add(filho.id)
                fila.append(filho.id)
    return saida


def _redirecionar(env, site_id, pagina_id, antigo: str, novo: str) -> None:
    if not antigo or antigo == novo or antigo == "/":
        return
    ja = env["site.redirecionamento"].search(
        Filter.and_(Filter.eq("site_id", site_id), Filter.eq("caminho_antigo", antigo)), limit=1)
    if ja:
        ja.write({"caminho_novo": novo, "pagina_id": pagina_id, "ativo": True})
    else:
        env["site.redirecionamento"].create({
            "site_id": site_id, "pagina_id": pagina_id, "caminho_antigo": antigo, "caminho_novo": novo})
    # um endereço que voltou a ser o caminho oficial deixa de redirecionar
    volta = env["site.redirecionamento"].search(
        Filter.and_(Filter.eq("site_id", site_id), Filter.eq("caminho_antigo", novo)), limit=1)
    if volta:
        env.conn.execute("DELETE FROM site_redirecionamento WHERE id = %s", (volta.id,))


def _aplicar_caminho(env, pagina, slug: str, parent_id) -> None:
    novo = _caminho(env, slug, parent_id)
    if novo == pagina.caminho and (parent_id or None) == (pagina.parent_id or None) and slug == (pagina.slug or ""):
        return
    outro = env["site.pagina"].search(
        Filter.and_(Filter.eq("site_id", pagina.site_id), Filter.eq("caminho", novo), Filter.ne("id", pagina.id)),
        limit=1)
    if outro:
        raise SiteErro("Já existe uma página nesse endereço.")
    antigo = pagina.caminho
    pagina.write({"slug": slug, "parent_id": parent_id, "caminho": novo})
    _redirecionar(env, pagina.site_id, pagina.id, antigo, novo)
    for filho in env["site.pagina"].search(Filter.eq("parent_id", pagina.id), order="ordem, nome"):
        _aplicar_caminho(env, filho, filho.slug or "", pagina.id)


def criar_site(env, modelo: str | None = None):
    if site_da_empresa(env):
        raise SiteErro("Esta empresa já tem um site.")
    empresa = env["core.company"].browse([env.company_id])
    if not empresa:
        raise SiteErro("Escolha a empresa antes de criar o site.")
    codigo = modelo or empresa.segmento or "varejo"
    if codigo not in CODIGOS:
        codigo = "varejo"
    nome = empresa.nome_fantasia or empresa.razao_social
    sub = _subdominio_para(env, nome)
    tema = tema_limpo({"paleta": PALETA_EMPRESA})      # site novo usa as cores da empresa
    cab, rod, paginas = paginas_do_modelo(codigo, nome)
    site = env["site.site"].create({
        "nome": nome, "segmento": codigo, "modelo_codigo": codigo, "tema": tema,
        "cabecalho": cab, "rodape": rod, "publicado_tema": tema, "publicado_cabecalho": cab, "publicado_rodape": rod,
        "subdominio": sub, "dominio_token": uuid7().hex[:12],
    })
    _gravar_chave(env, site, sub, "subdominio")
    inicio = None
    pai_id = None
    for i, pagina in enumerate(paginas):
        criada = _criar_pagina_interna(
            env, site, pagina["nome"], pagina["slug"], pai_id if i else None, (i + 1) * 10,
            pagina["blocos"], pagina["origem"])
        if i == 0:
            inicio = criada
            pai_id = criada.id
    site.write({"homepage_id": inicio.id})
    return site


def reaplicar_modelo(env, modelo: str | None = None):
    """Troca o rascunho das páginas que nasceram do modelo. Páginas criadas pela pessoa ficam.

    As páginas do modelo anterior que o novo não tem (e que não têm páginas dentro) são excluídas.
    O visual (cores, fonte, cantos, WhatsApp) não muda: ele é da empresa, não do modelo.
    """
    site = site_da_empresa(env)
    if not site:
        raise SiteErro("Crie o site antes de escolher outro modelo.")
    codigo = modelo or site.segmento or "varejo"
    if codigo not in CODIGOS:
        raise SiteErro("Escolha um dos modelos da lista.")
    cab, rod, paginas = paginas_do_modelo(codigo, site.nome)
    site.write({"modelo_codigo": codigo, "segmento": codigo, "cabecalho": cab, "rodape": rod})
    inicio = env["site.pagina"].search(Filter.and_(Filter.eq("site_id", site.id), Filter.eq("eh_inicio", True)), limit=1)
    origens_novas = {p["origem"] for p in paginas}
    for ordem, pagina in enumerate(paginas, start=1):
        blocos = validar_arvore(env, site.id, pagina["blocos"])
        if pagina["origem"] == "modelo:inicio" and inicio:
            inicio.write({"rascunho": blocos, "rascunho_em": clock.now()})
            continue
        achou = env["site.pagina"].search(
            Filter.and_(Filter.eq("site_id", site.id), Filter.eq("origem", pagina["origem"]), Filter.eq("ativo", True)),
            limit=1)
        if achou:
            achou.write({"rascunho": blocos, "rascunho_em": clock.now()})
        else:
            _criar_pagina_interna(env, site, pagina["nome"], pagina["slug"], inicio.id if inicio else None,
                                  ordem * 10, blocos, pagina["origem"])
    for antiga in paginas_ativas(env, site):
        origem = antiga.origem or ""
        if origem.startswith("modelo:") and origem not in origens_novas and not antiga.eh_inicio:
            try:
                arquivar_pagina(env, antiga)
            except SiteErro:                 # tem página da pessoa dentro: fica
                pass
    return site


def _criar_pagina_interna(env, site, nome, slug, parent_id, ordem, blocos, origem):
    slug = _slug(slug) if slug else ""
    if slug in RESERVADOS:
        slug = slug + "-pagina"
    caminho = _caminho(env, slug, parent_id)
    n = 2
    base = slug
    while env["site.pagina"].search(Filter.and_(Filter.eq("site_id", site.id), Filter.eq("caminho", caminho)), limit=1):
        slug = f"{base}-{n}" if base else f"pagina-{n}"
        caminho = _caminho(env, slug, parent_id)
        n += 1
    pagina = env["site.pagina"].create({
        "site_id": site.id, "parent_id": parent_id, "nome": nome[:80], "slug": slug, "caminho": caminho,
        "eh_inicio": caminho == "/", "origem": origem, "ordem": ordem,
        "rascunho": validar_arvore(env, site.id, blocos), "rascunho_em": clock.now(),
        "titulo_seo": nome[:150],
    })
    _sincronizar_menu(env, pagina)
    return pagina


def criar_pagina(env, nome: str, parent_id=None):
    site = site_da_empresa(env)
    if not site:
        raise SiteErro("Crie o site antes de adicionar uma página.")
    nome = (nome or "").strip()
    if not nome:
        raise SiteErro("Dê um nome para a página.")
    if parent_id:
        pai = env["site.pagina"].browse([parent_id])
        if not pai or pai.site_id != site.id or not pai.ativo:
            raise SiteErro("A página pai não está neste site.")
    else:
        inicio = env["site.pagina"].search(
            Filter.and_(Filter.eq("site_id", site.id), Filter.eq("eh_inicio", True)), limit=1)
        parent_id = inicio.id if inicio else None
    ordem = 10
    irmas = env["site.pagina"].search(Filter.eq("parent_id", parent_id), order="ordem desc", limit=1) if parent_id else []
    if irmas:
        ordem = (irmas.ordem or 10) + 10
    return _criar_pagina_interna(env, site, nome, _slug(nome), parent_id, ordem, [], "usuario")


def atualizar_pagina(env, pagina, *, nome=None, slug=None, parent_id=None, ordem=None,
                     titulo_seo=None, descricao_seo=None, palavras_chave=None, indexar=None, no_menu=None):
    if pagina.eh_inicio and (slug not in (None, "", pagina.slug) or (parent_id not in (None, "", pagina.parent_id) and parent_id)):
        raise SiteErro("A página inicial fica na raiz do site.")
    vals = {}
    nome_antes = pagina.nome
    if nome is not None:
        nome = nome.strip()
        if not nome:
            raise SiteErro("A página precisa de um nome.")
        vals["nome"] = nome[:80]
    if titulo_seo is not None:
        vals["titulo_seo"] = titulo_seo.strip()[:150]
    if descricao_seo is not None:
        vals["descricao_seo"] = descricao_seo.strip()[:320]
    if palavras_chave is not None:
        vals["palavras_chave"] = palavras_chave.strip()[:300]
    if indexar is not None:
        vals["indexar"] = bool(indexar)
    if no_menu is not None:
        vals["no_menu"] = bool(no_menu)
    if ordem is not None:
        vals["ordem"] = int(ordem)
    if vals:
        pagina.write(vals)
    if not pagina.eh_inicio and (slug is not None or parent_id is not None):
        novo_slug = _slug(slug if slug is not None else (pagina.slug or ""))
        if not novo_slug:
            raise SiteErro("O endereço da página precisa de letras ou números.")
        novo_pai = pagina.parent_id
        if parent_id is not None:
            if parent_id in ("", None):
                novo_pai = None
            else:
                pai = env["site.pagina"].browse([parent_id])
                if not pai or pai.site_id != pagina.site_id:
                    raise SiteErro("A página pai não está neste site.")
                if pai.id == pagina.id or pai.id in _descendentes(env, pagina.id):
                    raise SiteErro("Uma página não pode ficar dentro dela mesma.")
                novo_pai = pai.id
        _aplicar_caminho(env, pagina, novo_slug, novo_pai)
    _sincronizar_menu(env, env["site.pagina"].browse([pagina.id]), vals.get("nome"), nome_antes)
    return env["site.pagina"].browse([pagina.id])


def arquivar_pagina(env, pagina) -> None:
    if pagina.eh_inicio:
        raise SiteErro("A página inicial não pode ser excluída.")
    if env["site.pagina"].search(Filter.and_(Filter.eq("parent_id", pagina.id), Filter.eq("ativo", True)), limit=1):
        raise SiteErro("Mova ou exclua as páginas que estão dentro desta antes.")
    pagina.archive()
    menu = _menu_da_pagina(env, pagina)
    if menu:
        menu.write({"ativo": False})


def salvar_estrutura(env, pagina, arvore) -> None:
    site_id = pagina.site_id
    pagina.write({"rascunho": validar_arvore(env, site_id, arvore), "rascunho_em": clock.now()})


def salvar_layout(env, site, tema: dict, cabecalho=None, rodape=None) -> None:
    vals = {"tema": tema_limpo(tema, base=site.tema.get("paleta") if isinstance(site.tema, dict) else PALETA_EMPRESA)}
    if cabecalho is not None:
        vals["cabecalho"] = validar_arvore(env, site.id, cabecalho)
    if rodape is not None:
        vals["rodape"] = validar_arvore(env, site.id, rodape)
    site.write(vals)


def _evento(env, pagina, numero: int, payload: dict) -> None:
    from mooduo.addons.mooduo_sync.models import SCHEMA_VERSION, canonical_json, idempotency_key

    env["sync.outbox"].create({
        "event_id": uuid7(),
        "idempotency_key": idempotency_key("site.pagina", pagina.id, numero),
        "company_id": env.company_id,
        "event_type": "site.pagina.publicada",
        "schema_version": SCHEMA_VERSION,
        "aggregate_type": "site.pagina",
        "aggregate_id": pagina.id,
        "aggregate_version": numero,
        "hlc": clock.hlc(env.node_tag),
        "payload": payload,
        "payload_sha256": hashlib.sha256(canonical_json(payload).encode()).digest(),
    })


def publicar_pagina(env, pagina, *, motivo: str = "publicar", arvore=None, tema=None, cabecalho=None, rodape=None,
                    caminho=None, titulo=None, descricao=None, palavras=None):
    site = env["site.site"].browse([pagina.site_id])
    if not site:
        raise SiteErro("O site desta página não está mais aqui.")
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"site-versao:{pagina.id}",))
    numero = env.conn.execute(
        "SELECT coalesce(max(numero), 0) + 1 FROM site_versao WHERE pagina_id = %s", (pagina.id,)).fetchone()[0]
    tema_pub = tema if tema is not None else (site.tema or paleta("mata"))
    cab = cabecalho if cabecalho is not None else (site.cabecalho or [])
    rod = rodape if rodape is not None else (site.rodape or [])
    arv = arvore if arvore is not None else (pagina.rascunho or [])
    versao = env["site.versao"].create({
        "site_id": site.id, "pagina_id": pagina.id, "numero": numero, "motivo": motivo,
        "arvore": arv, "tema": tema_pub, "cabecalho": cab, "rodape": rod,
        "caminho": caminho or pagina.caminho,
        "titulo_seo": pagina.titulo_seo if titulo is None else titulo,
        "descricao_seo": pagina.descricao_seo if descricao is None else descricao,
        "palavras_chave": pagina.palavras_chave if palavras is None else palavras,
        "criado_em": clock.now(), "criado_por": env.user_id,
    })
    pagina.write({"publicado_versao_id": versao.id})
    site.write({"no_ar": True, "publicado_tema": tema_pub, "publicado_cabecalho": cab, "publicado_rodape": rod})
    _evento(env, pagina, numero, {
        "pagina_id": str(pagina.id), "numero": numero, "caminho": versao.caminho,
        "subdominio": site.subdominio, "titulo_seo": versao.titulo_seo,
        "descricao_seo": versao.descricao_seo, "palavras_chave": versao.palavras_chave,
        "arvore": arv, "tema": tema_pub, "cabecalho": cab, "rodape": rod,
    })
    return versao


def publicar_site(env) -> int:
    site = site_da_empresa(env)
    if not site:
        raise SiteErro("Crie o site antes de publicar.")
    n = 0
    for pagina in env["site.pagina"].search(Filter.and_(Filter.eq("site_id", site.id), Filter.eq("ativo", True)),
                                            order="eh_inicio desc, ordem, nome"):
        publicar_pagina(env, pagina)
        n += 1
    return n


def reverter(env, pagina, versao_id):
    versao = env["site.versao"].browse([versao_id])
    if not versao or versao.pagina_id != pagina.id:
        raise SiteErro("Essa versão não é desta página.")
    vals = {
        "rascunho": versao.arvore, "rascunho_em": clock.now(),
        "titulo_seo": versao.titulo_seo, "descricao_seo": versao.descricao_seo,
        "palavras_chave": versao.palavras_chave,
    }
    if versao.caminho != pagina.caminho and not pagina.eh_inicio:
        ocupado = env["site.pagina"].search(
            Filter.and_(Filter.eq("site_id", pagina.site_id), Filter.eq("caminho", versao.caminho),
                        Filter.ne("id", pagina.id)), limit=1)
        if ocupado:
            raise SiteErro("O endereço dessa versão já é de outra página.")
        _redirecionar(env, pagina.site_id, pagina.id, pagina.caminho, versao.caminho)
        vals["caminho"] = versao.caminho
        vals["slug"] = "" if versao.caminho == "/" else versao.caminho.rstrip("/").split("/")[-1]
    pagina.write(vals)
    _sincronizar_menu(env, env["site.pagina"].browse([pagina.id]))
    site = env["site.site"].browse([pagina.site_id])
    site.write({"tema": versao.tema, "cabecalho": versao.cabecalho, "rodape": versao.rodape})
    return publicar_pagina(
        env, env["site.pagina"].browse([pagina.id]), motivo="reverter", arvore=versao.arvore, tema=versao.tema,
        cabecalho=versao.cabecalho, rodape=versao.rodape, caminho=versao.caminho, titulo=versao.titulo_seo,
        descricao=versao.descricao_seo, palavras=versao.palavras_chave)


def definir_subdominio(env, site, subdominio: str) -> None:
    chave = _slug(subdominio)
    _chave_livre(env, chave, site.id)
    _gravar_chave(env, site, chave, "subdominio")
    site.write({"subdominio": chave})


def definir_dominio(env, site, dominio: str) -> None:
    dominio = (dominio or "").strip().lower().rstrip(".")
    if not dominio:
        env.conn.execute("DELETE FROM site_endereco WHERE site_id = %s AND tipo = 'dominio'", (site.id,))
        site.write({"dominio_personalizado": None, "dominio_status": "pendente"})
        return
    if not _DOM.match(dominio) or dominio.endswith(".sites.mooduo.app"):
        raise SiteErro("Informe um domínio como loja.com.br. O endereço Mooduo continua no subdomínio.")
    row = env.conn.execute("SELECT site_id FROM site_endereco WHERE chave = %s", (dominio,)).fetchone()
    if row and row[0] != site.id:
        raise SiteErro("Esse domínio já está em outro site.")
    site.write({"dominio_personalizado": dominio, "dominio_status": "pendente",
                "dominio_token": site.dominio_token or uuid7().hex[:12]})


def verificar_dominio(env, site) -> None:
    dominio = (site.dominio_personalizado or "").strip().lower()
    if not dominio:
        raise SiteErro("Informe o domínio antes de verificar.")
    import socket
    try:
        socket.getaddrinfo(dominio, 443)
    except socket.gaierror:
        site.write({"dominio_status": "erro"})
        raise SiteErro("Ainda não encontrei esse domínio. Confira o apontamento e tente de novo.") from None
    _gravar_chave(env, site, dominio, "dominio")
    site.write({"dominio_status": "verificado"})


def definir_no_ar(env, site, ligado: bool) -> None:
    site.write({"no_ar": bool(ligado)})


def definir_nome(env, site, nome: str) -> None:
    """Nome do site: aparece na marca do cabeçalho e no título das redes (og:site_name)."""
    nome = (nome or "").strip()
    if not nome:
        raise SiteErro("Dê um nome para o site.")
    if len(nome) > 120:
        raise SiteErro("O nome do site pode ter até 120 letras.")
    site.write({"nome": nome})


IMAGENS_DO_SITE = {"favicon": "favicon_midia_id", "imagem_social": "imagem_social_midia_id"}


def definir_imagem_do_site(env, site, campo: str, nome: str = "", dados: bytes | None = None) -> None:
    """Ícone da aba ou imagem ao compartilhar. Sem ``dados``, tira a imagem."""
    from .midia import guardar

    coluna = IMAGENS_DO_SITE.get(campo)
    if not coluna:
        raise SiteErro("Imagem desconhecida.")
    if dados is None:
        site.write({coluna: None})
        return
    rec = guardar(env, site, nome or campo, dados)
    site.write({coluna: rec.id})


def registrar_envio(env, site, bloco_id, nome: str, email: str, mensagem: str, ip: str = "", telefone: str = ""):
    nome = (nome or "").strip()
    mensagem = (mensagem or "").strip()
    email = (email or "").strip()
    if not nome or not mensagem:
        raise SiteErro("Preencha o nome e a mensagem.")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise SiteErro("O e-mail não parece certo. Use o formato nome@empresa.com.br.")
    if len(mensagem) > 4000:
        raise SiteErro("A mensagem ficou longa demais.")
    recente = env.conn.execute(
        """SELECT count(*) FROM site_envio
            WHERE site_id = %s AND ip = %s AND criado_em > now() - interval '1 hour'""",
        (site.id, ip or "")).fetchone()[0]
    if recente >= 8:
        raise SiteErro("Chegaram muitas mensagens deste acesso. Tente mais tarde.")
    try:
        bloco = uuid.UUID(str(bloco_id))
    except (ValueError, TypeError, AttributeError):
        raise SiteErro("Formulário desconhecido.") from None
    if not _formulario_publicado(env, site, str(bloco)):
        raise SiteErro("Formulário desconhecido.")
    envio = env["site.envio"].create({
        "site_id": site.id, "bloco_id": bloco, "nome": nome[:120], "email": email[:180],
        "mensagem": mensagem, "ip": (ip or "")[:64], "criado_em": clock.now(),
    })
    _ligar_cliente(env, envio, nome, email, telefone)
    return envio


def _ligar_cliente(env, envio, nome: str, email: str, telefone: str) -> None:
    """A mensagem vira cliente (acha pelo telefone ou e-mail, ou cria). Se der errado, a mensagem fica do mesmo jeito."""
    from .cliente import cliente_do_envio

    try:
        with env.conn.transaction():
            parceiro = cliente_do_envio(env, nome, email, telefone)
            if parceiro is not None:
                envio.write({"parceiro_id": parceiro.id})
    except Exception:  # noqa: BLE001 - o cadastro do cliente nunca derruba a mensagem do visitante
        _log.exception("site: n\u00e3o deu para ligar a mensagem %s a um cliente", envio.id)


def _formulario_publicado(env, site, bloco_id: str) -> bool:
    """O bloco é um formulário que o visitante vê: está na versão publicada de uma página ativa deste site
    (no corpo, no cabeçalho ou no rodapé). Envio para um id qualquer não vira mensagem na caixa da empresa."""
    def tem(nos) -> bool:
        for no in nos or []:
            if not isinstance(no, dict):
                continue
            if no.get("tipo") == "formulario" and str(no.get("id")) == bloco_id:
                return True
            if tem(no.get("filhos")):
                return True
        return False

    for pagina in paginas_ativas(env, site):
        if not pagina.publicado_versao_id:
            continue
        versao = env["site.versao"].browse([pagina.publicado_versao_id])
        if versao and (tem(versao.arvore) or tem(versao.cabecalho) or tem(versao.rodape)):
            return True
    return False


def paginas_ativas(env, site):
    return env["site.pagina"].search(
        Filter.and_(Filter.eq("site_id", site.id), Filter.eq("ativo", True)), order="ordem, nome")


def menu_ativo(env, site):
    return env["site.menu"].search(
        Filter.and_(Filter.eq("site_id", site.id), Filter.eq("ativo", True)), order="ordem, rotulo")


# --------------------------------------------------------------------------- editor de menu
# Dois níveis (item e submenu), como o cabeçalho público mostra. Mega menu fica de fora.

def itens_do_editor(env, site) -> list:
    """Itens do menu na ordem da árvore, com o nível (0 ou 1). Itens de página excluída ficam de fora."""
    ativas = {p.id for p in paginas_ativas(env, site)}
    itens = [i for i in env["site.menu"].search(Filter.eq("site_id", site.id), order="ordem, rotulo")
             if not i.pagina_id or i.pagina_id in ativas]
    ids = {i.id for i in itens}
    por_pai: dict = {}
    for item in itens:
        por_pai.setdefault(item.parent_id if item.parent_id in ids else None, []).append(item)
    saida = []

    def ramo(pai, nivel, vistos):
        for item in por_pai.get(pai, []):
            if item.id in vistos:
                continue
            saida.append((item, min(nivel, 1)))
            ramo(item.id, nivel + 1, vistos | {item.id})

    ramo(None, 0, frozenset())
    return saida


def _item_menu(env, site, item_id):
    item = env["site.menu"].browse([item_id]) if item_id else None
    if not item or item.site_id != site.id:
        raise SiteErro("Item de menu não encontrado neste site.")
    return item


def _site_do_menu(env):
    site = site_da_empresa(env)
    if not site:
        raise SiteErro("Crie o site antes de mexer no menu.")
    return site


def _rotulo_menu(rotulo: str) -> str:
    rotulo = (rotulo or "").strip()
    if not rotulo:
        raise SiteErro("Dê um nome para o item do menu.")
    return rotulo[:80]


def _url_menu(env, site, tipo: str, pagina_id, url: str) -> str:
    """Link interno (uma página do site) ou externo (https://, mailto:, tel:, caminho /...). Recusa javascript: e afins."""
    from .blocos import _url

    if tipo == "pagina":
        pagina = env["site.pagina"].browse([pagina_id]) if pagina_id else None
        if not pagina or pagina.site_id != site.id or not pagina.ativo:
            raise SiteErro("Escolha uma página deste site.")
        return pagina.caminho
    limpa = _url(url)
    if not limpa:
        raise SiteErro("Informe o endereço do item, como https://loja.com.br ou /contato.")
    return limpa


def _irmaos(env, site, parent_id) -> list:
    dom = Filter.and_(Filter.eq("site_id", site.id),
                      Filter.eq("parent_id", parent_id) if parent_id else Filter.is_null("parent_id"))
    return list(env["site.menu"].search(dom, order="ordem, rotulo"))


def _renumerar(itens) -> None:
    for i, item in enumerate(itens, start=1):
        if item.ordem != i * 10 or not item.personalizado:
            item.write({"ordem": i * 10, "personalizado": True})


def adicionar_item_menu(env, rotulo: str, *, tipo: str = "externo", pagina_id=None, url: str = ""):
    """Item novo no fim do primeiro nível. Vira submenu com a seta "para dentro"."""
    site = _site_do_menu(env)
    rotulo = _rotulo_menu(rotulo)
    destino = _url_menu(env, site, tipo, pagina_id, url)
    ultimo = _irmaos(env, site, None)
    ordem = ((ultimo[-1].ordem or 0) + 10) if ultimo else 10
    return env["site.menu"].create({"site_id": site.id, "rotulo": rotulo, "url": destino, "ordem": ordem,
                                    "ativo": True, "personalizado": True})


def atualizar_item_menu(env, item_id, *, rotulo: str, ativo: bool, url: str | None = None):
    """Rótulo e "Mostrar no menu". Item de página segue o endereço da página e o "Está no menu" dela."""
    site = _site_do_menu(env)
    item = _item_menu(env, site, item_id)
    vals = {"rotulo": _rotulo_menu(rotulo), "personalizado": True}
    if item.pagina_id:
        pagina = env["site.pagina"].browse([item.pagina_id])
        if pagina:
            pagina.write({"no_menu": bool(ativo)})
            vals["ativo"] = bool(ativo) and bool(pagina.ativo)
    else:
        vals["ativo"] = bool(ativo)
        if url is not None:
            vals["url"] = _url_menu(env, site, "externo", None, url)
    item.write(vals)
    return env["site.menu"].browse([item.id])


def mover_item_menu(env, item_id, acao: str) -> None:
    """subir/descer entre os irmãos; dentro = submenu do item de cima; fora = volta ao primeiro nível."""
    site = _site_do_menu(env)
    item = _item_menu(env, site, item_id)
    irmaos = _irmaos(env, site, item.parent_id)
    pos = next(i for i, x in enumerate(irmaos) if x.id == item.id)
    if acao in ("subir", "descer"):
        alvo = pos - 1 if acao == "subir" else pos + 1
        if 0 <= alvo < len(irmaos):
            irmaos[pos], irmaos[alvo] = irmaos[alvo], irmaos[pos]
        _renumerar(irmaos)
        return
    if acao == "dentro":
        if item.parent_id:
            raise SiteErro("Este item já é submenu. O menu tem dois níveis.")
        if pos == 0:
            raise SiteErro("Não há item acima para este virar submenu.")
        if _irmaos(env, site, item.id):
            raise SiteErro("Este item tem itens dentro dele e não pode virar submenu.")
        pai = irmaos[pos - 1]
        filhos = _irmaos(env, site, pai.id)
        item.write({"parent_id": pai.id, "ordem": ((filhos[-1].ordem or 0) + 10) if filhos else 10,
                    "personalizado": True})
        _renumerar([x for x in irmaos if x.id != item.id])
        return
    if acao == "fora":
        if not item.parent_id:
            raise SiteErro("Este item já está no primeiro nível.")
        pai = env["site.menu"].browse([item.parent_id])
        topo = [x for x in _irmaos(env, site, pai.parent_id if pai else None)]
        lugar = next((i for i, x in enumerate(topo) if pai and x.id == pai.id), len(topo) - 1)
        item.write({"parent_id": pai.parent_id if pai else None, "personalizado": True})
        topo.insert(lugar + 1, env["site.menu"].browse([item.id]))
        _renumerar(topo)
        _renumerar([x for x in irmaos if x.id != item.id])
        return
    raise SiteErro("Movimento desconhecido.")


def excluir_item_menu(env, item_id) -> None:
    """Só item avulso (link interno ou externo). Item de página sai do menu pelo "Mostrar no menu"."""
    site = _site_do_menu(env)
    item = _item_menu(env, site, item_id)
    if item.pagina_id:
        raise SiteErro("Este item é de uma página: desligue \"Mostrar no menu\" em vez de excluir.")
    env.conn.execute("UPDATE site_menu SET parent_id = %s WHERE parent_id = %s", (item.parent_id, item.id))
    env.conn.execute("DELETE FROM site_menu WHERE id = %s", (item.id,))


def versoes(env, pagina):
    return env["site.versao"].search(Filter.eq("pagina_id", pagina.id), order="numero desc")


def achar_endereco(conn, chave: str):
    # Chamado por middleware/rotas públicas mesmo se o addon não está instalado.
    if not modulo_instalado(conn, "mooduo_website"):
        return None
    return conn.execute(
        "SELECT company_id, site_id FROM site_endereco WHERE chave = %s",
        ((chave or "").strip().lower(),)).fetchone()


def resolver_publico(env, site, caminho: str):
    """Página publicada, ou o caminho novo quando o endereço mudou. None se não está no ar."""
    if not site.no_ar:
        return None
    caminho = caminho if caminho.startswith("/") else "/" + caminho
    if len(caminho) > 1:
        caminho = caminho.rstrip("/")
    pagina = env["site.pagina"].search(
        Filter.and_(Filter.eq("site_id", site.id), Filter.eq("caminho", caminho), Filter.eq("ativo", True)), limit=1)
    if pagina and pagina.publicado_versao_id:
        versao = env["site.versao"].browse([pagina.publicado_versao_id])
        if versao:
            return {"pagina": pagina, "versao": versao, "redireciona": None}
    redir = env["site.redirecionamento"].search(
        Filter.and_(Filter.eq("site_id", site.id), Filter.eq("caminho_antigo", caminho), Filter.eq("ativo", True)),
        limit=1)
    if redir:
        return {"pagina": None, "versao": None, "redireciona": redir.caminho_novo,
                "tipo": 301 if redir.tipo == "301" else 302}
    return None


# --------------------------------------------------------------------------- redirecionamentos à mão
# Cada registro guarda o tipo (301 permanente ou 302 temporário). Os automáticos, criados quando o endereço da
# página muda, continuam 302 como antes.

def _caminho_redir(valor: str, rotulo: str, *, externo: bool = False) -> str:
    url = (valor or "").strip()
    if externo and url.lower().startswith(("https://", "http://")):
        if any(c.isspace() for c in url) or len(url) > 300:
            raise SiteErro(f"{rotulo}: endereço inválido.")
        return url
    if not url.startswith("/") or url.startswith("//") or any(c.isspace() for c in url) or len(url) > 300:
        dica = " ou https://" if externo else ""
        raise SiteErro(f"{rotulo}: comece com /{dica}, como /promocao.")
    url = url.split("#", 1)[0].split("?", 1)[0]
    return url.rstrip("/") if len(url) > 1 else url


def _validar_redirecionamento(env, site, origem: str, destino: str, tipo: str, rid=None) -> tuple:
    origem = _caminho_redir(origem, "Endereço antigo")
    destino = _caminho_redir(destino, "Endereço novo", externo=True)
    if tipo not in ("301", "302"):
        raise SiteErro("Escolha o tipo: permanente (301) ou temporário (302).")
    if origem == "/":
        raise SiteErro("A página inicial não pode ser redirecionada.")
    if origem == destino:
        raise SiteErro("O endereço novo é igual ao antigo.")
    pagina = env["site.pagina"].search(
        Filter.and_(Filter.eq("site_id", site.id), Filter.eq("caminho", origem), Filter.eq("ativo", True)), limit=1)
    if pagina:
        raise SiteErro(f"Já existe uma página em {origem}. Mude o endereço da página no editor dela.")
    outro = env["site.redirecionamento"].search(
        Filter.and_(Filter.eq("site_id", site.id), Filter.eq("caminho_antigo", origem)), limit=1)
    if outro and outro.id != rid:
        raise SiteErro(f"Já existe um redirecionamento de {origem}.")
    # recusa laço: seguindo os redirecionamentos ativos a partir do destino, não pode voltar à origem
    vistos, atual = set(), destino
    while atual.startswith("/") and atual not in vistos and len(vistos) < 50:
        if atual == origem:
            raise SiteErro("Esse redirecionamento faria um laço (o endereço voltaria para ele mesmo).")
        vistos.add(atual)
        prox = env["site.redirecionamento"].search(
            Filter.and_(Filter.eq("site_id", site.id), Filter.eq("caminho_antigo", atual), Filter.eq("ativo", True),
                        Filter.ne("id", rid) if rid else Filter.TRUE), limit=1)
        if not prox:
            break
        atual = prox.caminho_novo
    return origem, destino


def criar_redirecionamento(env, origem: str, destino: str, tipo: str = "301"):
    site = site_da_empresa(env)
    if not site:
        raise SiteErro("Crie o site antes de criar um redirecionamento.")
    origem, destino = _validar_redirecionamento(env, site, origem, destino, tipo)
    return env["site.redirecionamento"].create({
        "site_id": site.id, "caminho_antigo": origem, "caminho_novo": destino, "tipo": tipo,
        "manual": True, "ativo": True})


def _redirecionamento(env, rid):
    site = site_da_empresa(env)
    redir = env["site.redirecionamento"].browse([rid]) if rid else None
    if not site or not redir or redir.site_id != site.id:
        raise SiteErro("Redirecionamento não encontrado neste site.")
    return site, redir


def atualizar_redirecionamento(env, rid, origem: str, destino: str, tipo: str, ativo: bool):
    site, redir = _redirecionamento(env, rid)
    origem, destino = _validar_redirecionamento(env, site, origem, destino, tipo, rid=redir.id)
    redir.write({"caminho_antigo": origem, "caminho_novo": destino, "tipo": tipo, "ativo": bool(ativo)})
    return env["site.redirecionamento"].browse([redir.id])


def excluir_redirecionamento(env, rid) -> None:
    _site, redir = _redirecionamento(env, rid)
    env.conn.execute("DELETE FROM site_redirecionamento WHERE id = %s", (redir.id,))


def remover_site(env) -> None:
    """Apaga o site da empresa. Usado nos testes; a tela não oferece esta ação."""
    from .midia import apagar_arquivos

    site = site_da_empresa(env)
    if not site:
        return
    chaves = [m.chave for m in env["site.midia"].search(Filter.eq("site_id", site.id))]
    cid = site.id
    env.conn.execute("UPDATE site_menu SET parent_id = NULL WHERE site_id = %s", (cid,))
    env.conn.execute("UPDATE site_pagina SET parent_id = NULL, publicado_versao_id = NULL WHERE site_id = %s", (cid,))
    env.conn.execute("UPDATE site_site SET homepage_id = NULL, favicon_midia_id = NULL, imagem_social_midia_id = NULL"
                     " WHERE id = %s", (cid,))
    env.conn.execute("DELETE FROM site_endereco WHERE site_id = %s", (cid,))
    env.conn.execute("DELETE FROM site_site WHERE id = %s", (cid,))
    apagar_arquivos(chaves)

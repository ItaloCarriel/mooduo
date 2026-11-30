"""Site da empresa: site, páginas, blocos, versões publicadas, modelos do sistema, contatos e imagens.

* O site é de uma empresa (RLS por empresa). Só a versão publicada (``site.pagina_versao``) é lida pelo público.
* Blocos são validados aqui, na gravação (``blocos.validar_conteudo``): o que não passa não entra no banco.
* ``site.modelo`` é global (sem empresa): páginas prontas copiadas para o site ao aplicar.
* Acrescenta ao catálogo (``core.produto``) a marcação "Mostrar no site" (bloco Produtos da vitrine).
"""

from __future__ import annotations

from mooduo.orm import Filter, Model, fields, registry

from ..mooduo_core import models as _nucleo  # noqa: F401  (empresa, produto e parceiro registrados antes)
from ..mooduo_service import models as _servico  # noqa: F401  (o canal de envio vem do Serviços)
from . import blocos as B

FONTES = [("sistema", "Sistema (limpa)"), ("serifada", "Serifada"), ("condensada", "Condensada, em maiúsculas"),
          ("caps", "Caixa alta, espaçada")]
CANTOS = [("arredondado", "Arredondado"), ("reto", "Reto")]
HEROS = [("solido", "Cor sólida"), ("gradiente", "Degradê")]
ESTADOS_SITE = [("rascunho", "Rascunho"), ("publicado", "Publicado")]
ESTADOS_PAGINA = [("rascunho", "Rascunho"), ("publicada", "Publicada"), ("arquivada", "Arquivada")]
ESTADOS_CONTATO = [("novo", "Novo"), ("lido", "Lido")]
RESPOSTA_CONTATO = [("pendente", "Pendente"), ("enviada", "Enviada"), ("falhou", "Falhou"), ("sem_canal", "Sem canal ligado")]
TIPOS_BLOCO = [(t, rotulo) for t, (rotulo, _c) in B.TIPOS.items()]


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Site(_Empresa):
    _name = "site.site"
    _description = "Site da empresa"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome do site", required=True)
    slug = fields.Char("Endereço do site", required=True)
    cor_principal = fields.Char("Cor principal", default="#0062CC")
    cor_apoio = fields.Char("Cor de apoio", default="#E5F0FC")
    idioma = fields.Selection([("pt-BR", "Português (Brasil)")], "Idioma", default="pt-BR")
    estado = fields.Selection(ESTADOS_SITE, "Situação", default="rascunho")
    publicado_em = fields.Datetime("Publicado em")
    tema = fields.Char("Modelo aplicado")
    cor_destaque = fields.Char("Cor de destaque", default="#0062CC")
    cor_fundo = fields.Char("Cor do fundo", default="#FFFFFF")
    cor_texto = fields.Char("Cor do texto", default="#1D1D1F")
    fonte = fields.Selection(FONTES, "Fonte", default="sistema")
    cantos = fields.Selection(CANTOS, "Cantos", default="arredondado")
    hero = fields.Selection(HEROS, "Topo", default="solido")
    marca = fields.Selection([("logo", "Logo e nome"), ("nome", "Só o nome")], "Marca no topo", default="logo")
    vende_pelo_site = fields.Boolean("Vende pelo site", default=False)
    agendamento = fields.Boolean("Recebe agendamento", default=False)
    orcamento = fields.Boolean("Recebe pedido de orçamento", default=False)
    mostrar_whatsapp = fields.Boolean("Mostra WhatsApp", default=False)


class Imagem(_Empresa):
    _name = "site.imagem"
    _description = "Imagem do site"
    _order = "criado_em desc"
    _rec_name = "nome"

    site_id = fields.Many2one("site.site", "Site", required=True)
    nome = fields.Char("Arquivo")
    tipo = fields.Char("Tipo", default="image/jpeg")
    dados = fields.Binary("Imagem", required=True)
    criado_em = fields.Datetime("Enviada em")


def _pagina_hook(model, vals, rec):
    if "titulo" in vals:
        vals["titulo"] = B.limpar_texto(vals["titulo"], "Título da página", 120, obrigatorio=True)
    if rec is None and not vals.get("slug"):
        vals["slug"] = B.slugify(vals.get("titulo") or "")
    if "slug" in vals:
        vals["slug"] = B.slugify(vals["slug"] or "")
        if vals["slug"] in B.RESERVADOS:
            raise ValueError(f"O endereço “{vals['slug']}” é reservado do sistema. Escolha outro.")
        site_id = vals.get("site_id") or (rec._records[0].get("site_id") if rec is not None and rec._records else None)
        if site_id:
            atual = rec._records[0].get("id") if rec is not None and rec._records else None
            for outra in model.env["site.pagina"].search(
                    Filter.and_(Filter.eq("site_id", site_id), Filter.eq("slug", vals["slug"])), limit=5):
                if outra.id != atual:
                    raise ValueError(f"Já existe uma página com o endereço “{vals['slug']}” neste site.")
    if "estado" in vals and vals["estado"] not in dict(ESTADOS_PAGINA):
        raise ValueError("Situação da página inválida.")
    return vals


class Pagina(_Empresa):
    _name = "site.pagina"
    _description = "Página do site"
    _order = "ordem, titulo"
    _rec_name = "titulo"

    site_id = fields.Many2one("site.site", "Site", required=True)
    titulo = fields.Char("Título", required=True)
    slug = fields.Char("Endereço (depois de /s/site/)", required=True)
    ordem = fields.Integer("Ordem", default=10)
    estado = fields.Selection(ESTADOS_PAGINA, "Situação", default="rascunho")
    seo_titulo = fields.Char("Título para buscadores")
    seo_descricao = fields.Text("Descrição para buscadores")
    seo_palavras = fields.Char("Palavras-chave (opcional)")
    seo_imagem_id = fields.Many2one("site.imagem", "Imagem ao compartilhar")
    noindex = fields.Boolean("Não indexar nos buscadores", default=False)


Pagina._vals_hooks.append(_pagina_hook)


def _bloco_hook(model, vals, rec):
    if not any(k in vals for k in ("tipo", "colunas", "conteudo")):
        return vals
    atual = rec._records[0] if rec is not None and rec._records else {}
    tipo = vals.get("tipo") or atual.get("tipo")
    if "tipo" in vals and vals["tipo"] not in B.TIPOS:
        raise ValueError("Tipo de bloco desconhecido.")
    if "colunas" in vals or rec is None:
        vals["colunas"] = B.validar_colunas(vals.get("colunas", atual.get("colunas", 1)))
    if "conteudo" in vals or rec is None:
        vals["conteudo"] = B.validar_conteudo(tipo, vals.get("conteudo") or {})
    return vals


class Bloco(_Empresa):
    _name = "site.bloco"
    _description = "Bloco do site"
    _order = "ordem, id"
    _rec_name = "tipo"
    _embedded = True          # apagado de verdade; o site não tem histórico de bloco (a versão publicada guarda a foto)

    pagina_id = fields.Many2one("site.pagina", "Página", required=True)
    ordem = fields.Integer("Ordem", default=10)
    tipo = fields.Selection(TIPOS_BLOCO, "Tipo", required=True)
    colunas = fields.Integer("Colunas", default=1)
    conteudo = fields.Json("Conteúdo", required=True)


Bloco._vals_hooks.append(_bloco_hook)


class PaginaVersao(_Empresa):
    _name = "site.pagina_versao"
    _description = "Versão publicada da página"
    _order = "numero desc"
    _rec_name = "slug"

    site_id = fields.Many2one("site.site", "Site", required=True)
    pagina_id = fields.Many2one("site.pagina", "Página", required=True)
    numero = fields.Integer("Versão", required=True)
    slug = fields.Char("Endereço publicado", required=True)
    dados = fields.Json("Conteúdo publicado", required=True)
    publicado_em = fields.Datetime("Publicada em")


class Modelo(Model):
    """Modelo do sistema (global, sem empresa): páginas e blocos prontos para copiar ao site."""

    _name = "site.modelo"
    _description = "Modelo de site"
    _order = "nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Nome", required=True)
    segmento = fields.Char("Segmento", required=True)
    descricao = fields.Text("Descrição")
    dados = fields.Json("Páginas", required=True)


class Contato(_Empresa):
    _name = "site.contato"
    _description = "Contato pelo site"
    _order = "criado_em desc, id"
    _rec_name = "nome"

    site_id = fields.Many2one("site.site", "Site", required=True)
    parceiro_id = fields.Many2one("core.parceiro", "Cliente")
    nome = fields.Char("Nome", required=True)
    contato = fields.Char("Telefone ou e-mail", required=True)
    documento = fields.Char("CPF/CNPJ")
    mensagem = fields.Text("Mensagem", required=True)
    origem = fields.Char("Página")
    aceite_em = fields.Datetime("Aceite LGPD em", required=True)
    criado_em = fields.Datetime("Recebido em")
    estado = fields.Selection(ESTADOS_CONTATO, "Situação", default="novo")
    resposta_canal = fields.Char("Canal da confirmação")
    resposta_estado = fields.Selection(RESPOSTA_CONTATO, "Confirmação ao visitante", default="pendente")
    resposta_erro = fields.Char("Último erro da confirmação")


def _acrescentar_no_catalogo() -> None:
    """Produto da vitrine: só aparece no site o que a empresa marcou como "Mostrar no site" e está ativo."""
    produto = registry.get("core.produto")
    if "site_vitrine" not in produto._fields:
        produto._add_field("site_vitrine", fields.Boolean("Mostrar no site", default=False))


_acrescentar_no_catalogo()


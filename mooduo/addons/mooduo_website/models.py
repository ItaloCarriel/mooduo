"""Site da empresa. O rascunho fica na página; o que o visitante vê é uma versão imutável."""

from __future__ import annotations

from mooduo.orm import Model, fields

from .modelos import ROTULOS

# Um segmento por modelo de um clique (pet shop, salão, clínica...): criar_site/reaplicar_modelo gravam o código do modelo.
SEGMENTOS = list(ROTULOS)
DOMINIO_STATUS = [("pendente", "Aguardando"), ("verificado", "Verificado"), ("erro", "Não encontrado")]
MOTIVOS = [("publicar", "Publicação"), ("reverter", "Reversão")]


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Site(_Empresa):
    _name = "site.site"
    _description = "Site"
    _rec_name = "nome"
    _sync_columns = True

    nome = fields.Char("Nome do site", required=True)
    segmento = fields.Selection(SEGMENTOS, "Segmento", required=True)
    modelo_codigo = fields.Char("Modelo", required=True)
    tema = fields.Json("Tema")
    cabecalho = fields.Json("Cabeçalho")
    rodape = fields.Json("Rodapé")
    publicado_tema = fields.Json("Tema publicado")
    publicado_cabecalho = fields.Json("Cabeçalho publicado")
    publicado_rodape = fields.Json("Rodapé publicado")
    subdominio = fields.Char("Subdomínio", required=True)
    dominio_personalizado = fields.Char("Domínio próprio")
    dominio_status = fields.Selection(DOMINIO_STATUS, "Situação do domínio", default="pendente")
    dominio_token = fields.Char("Código de verificação")
    no_ar = fields.Boolean("No ar", default=False)
    homepage_id = fields.Many2one("site.pagina", "Página inicial")
    favicon_midia_id = fields.Many2one("site.midia", "Ícone da aba")
    imagem_social_midia_id = fields.Many2one("site.midia", "Imagem ao compartilhar")
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime(readonly=True)
    local_updated_at = fields.Datetime(readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)


class Pagina(_Empresa):
    _name = "site.pagina"
    _description = "Página"
    _order = "ordem, nome"
    _rec_name = "nome"
    _sync_columns = True

    site_id = fields.Many2one("site.site", "Site", required=True, check_company=True)
    parent_id = fields.Many2one("site.pagina", "Página pai", check_company=True)
    nome = fields.Char("Nome", required=True)
    slug = fields.Char("Endereço")
    caminho = fields.Char("Caminho", required=True)
    eh_inicio = fields.Boolean("Página inicial", default=False)
    origem = fields.Char("Origem")
    titulo_seo = fields.Char("Título na busca")
    descricao_seo = fields.Text("Descrição na busca")
    palavras_chave = fields.Char("Palavras-chave")
    indexar = fields.Boolean("Aparecer na busca", default=True)
    ordem = fields.Integer("Ordem", default=10)
    rascunho = fields.Json("Rascunho")
    rascunho_em = fields.Datetime("Rascunho salvo em")
    publicado_versao_id = fields.Many2one("site.versao", "Versão no ar")
    ativo = fields.Boolean("Ativa", default=True)
    # "Está no menu": desligado, o item de menu da página fica inativo (a página continua no ar pelo endereço)
    no_menu = fields.Boolean("Está no menu", default=True)
    # calculados só para a lista (os filtros usam os campos guardados)
    otimizado = fields.Boolean("Otimizado", readonly=True, compute=lambda rec: _otimizado(rec),
                               depends=("titulo_seo", "descricao_seo"))
    publicado = fields.Boolean("Está publicado", readonly=True, compute=lambda rec: bool(rec.publicado_versao_id),
                               depends=("publicado_versao_id",))
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime(readonly=True)
    local_updated_at = fields.Datetime(readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)


def _otimizado(rec) -> bool:
    """Otimizada para a busca: título e descrição na busca preenchidos."""
    return bool((rec.titulo_seo or "").strip() and (rec.descricao_seo or "").strip())


class Menu(_Empresa):
    _name = "site.menu"
    _description = "Menu do site"
    _order = "ordem, rotulo"
    _rec_name = "rotulo"

    site_id = fields.Many2one("site.site", "Site", required=True, check_company=True)
    parent_id = fields.Many2one("site.menu", "Item pai", check_company=True)
    pagina_id = fields.Many2one("site.pagina", "Página", check_company=True)
    rotulo = fields.Char("Rótulo", required=True)
    url = fields.Char("Endereço")
    ordem = fields.Integer("Ordem", default=10)
    ativo = fields.Boolean("Ativo", default=True)
    personalizado = fields.Boolean("Mudado no editor de menu", default=False)


class Versao(_Empresa):
    _name = "site.versao"
    _description = "Versão publicada"
    _order = "numero desc"
    _rec_name = "numero"

    site_id = fields.Many2one("site.site", "Site", required=True, check_company=True)
    pagina_id = fields.Many2one("site.pagina", "Página", required=True, check_company=True)
    numero = fields.Integer("Número", required=True)
    arvore = fields.Json("Conteúdo", required=True)
    tema = fields.Json("Tema", required=True)
    cabecalho = fields.Json("Cabeçalho", required=True)
    rodape = fields.Json("Rodapé", required=True)
    caminho = fields.Char("Caminho", required=True)
    titulo_seo = fields.Char("Título na busca")
    descricao_seo = fields.Text("Descrição na busca")
    palavras_chave = fields.Char("Palavras-chave")
    motivo = fields.Selection(MOTIVOS, "Motivo", required=True)
    criado_em = fields.Datetime("Publicada em")
    criado_por = fields.UUID("Publicada por")


TIPOS_REDIRECIONAMENTO = [("301", "Permanente (301)"), ("302", "Temporário (302)")]


class Redirecionamento(_Empresa):
    _name = "site.redirecionamento"
    _description = "Endereço antigo"
    _order = "caminho_antigo"
    _rec_name = "caminho_antigo"

    site_id = fields.Many2one("site.site", "Site", required=True, check_company=True)
    pagina_id = fields.Many2one("site.pagina", "Página", check_company=True)
    caminho_antigo = fields.Char("Endereço antigo", required=True)
    caminho_novo = fields.Char("Endereço novo", required=True)
    tipo = fields.Selection(TIPOS_REDIRECIONAMENTO, "Tipo", default="302")
    manual = fields.Boolean("Criado à mão", default=False)
    ativo = fields.Boolean("Ativo", default=True)


class Midia(_Empresa):
    _name = "site.midia"
    _description = "Imagem do site"
    _order = "criado_em desc"
    _rec_name = "nome"

    site_id = fields.Many2one("site.site", "Site", required=True, check_company=True)
    nome = fields.Char("Nome", required=True)
    mime = fields.Char("Tipo", required=True)
    bytes = fields.Integer("Tamanho", required=True)
    largura = fields.Integer("Largura")
    altura = fields.Integer("Altura")
    sha256 = fields.Char("Conferência", required=True)
    chave = fields.Char("Arquivo", required=True)
    criado_em = fields.Datetime("Enviada em")


class Envio(_Empresa):
    _name = "site.envio"
    _description = "Mensagem do site"
    _order = "criado_em desc"
    _rec_name = "nome"

    site_id = fields.Many2one("site.site", "Site", required=True, check_company=True)
    pagina_id = fields.Many2one("site.pagina", "Página", check_company=True)
    bloco_id = fields.UUID("Bloco", required=True)
    nome = fields.Char("Nome", required=True)
    email = fields.Char("E-mail")
    parceiro_id = fields.Many2one("core.parceiro", "Cliente")
    mensagem = fields.Text("Mensagem", required=True)
    ip = fields.Char("IP")
    criado_em = fields.Datetime("Recebida em")

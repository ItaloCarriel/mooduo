"""Site da Mooduo: dados públicos, ramos do site, documentos legais e as publicações do snapshot.

O banco garante as travas (``migrations/0001_institucional.sql``); aqui ficam as mesmas regras com mensagem clara.
Documento publicado não muda nem se apaga (publica-se outra versão). A publicação do snapshot é feita pelo serviço
(``servico.py``), não por formulário.
"""

from __future__ import annotations

import re

from mooduo.addons.mooduo_core import segmentos
from mooduo.orm import Model, fields

TIPOS_DOCUMENTO = [("privacidade", "Política de privacidade"), ("termos", "Termos de uso")]
CAMINHO_RE = re.compile(r"^(/|/[a-z][a-z0-9]*(-[a-z0-9]+)*)$")
CAMINHOS_RESERVADOS = {"/health", "/tema.css", "/site.css", "/robots.txt", "/sitemap.xml"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RAMO_RE = re.compile(r"^[a-z0-9._-]+$")


class InstErro(ValueError):
    """Regra do site que o usuário precisa ver (ex.: documento publicado, publicação sem pendência)."""


def _checar_email(valor, rotulo: str) -> None:
    if valor and not EMAIL_RE.match(valor):
        raise InstErro(f"{rotulo}: e-mail inválido.")


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Dados(_Empresa):
    _name = "inst.dados"
    _description = "Dados públicos do site"
    _rec_name = "company_id"

    whatsapp = fields.Char("WhatsApp", help="Número com DDD. Ex.: (69) 99999-0000.")
    email_publico = fields.Char("E-mail público")
    telefone_publico = fields.Char("Telefone público")
    mostrar_endereco = fields.Boolean("Mostrar endereço", default=False,
                                      help="O endereço pode ser residencial: só aparece se marcado.")
    encarregado_nome = fields.Char("Encarregado de dados (nome)")
    encarregado_email = fields.Char("Encarregado de dados (e-mail)")
    encarregado_canal = fields.Char("Canal do encarregado", help="Ex.: formulário em /privacidade.")
    tema = fields.Json("Tema", help="Cores, fonte e cantos do site. Editado na tela Tema.")
    link_demo = fields.Char("Link da demonstração")
    link_entrar = fields.Char("Link de entrar")
    redes = fields.Text("Redes", help="Uma por linha: nome | endereço.")
    atualizado_em = fields.Datetime("Atualizado em", readonly=True)

    def create(self, row: dict):
        return super().create({"tema": {}, **row})

    def write(self, vals):
        _checar_email(vals.get("email_publico"), "E-mail público")
        _checar_email(vals.get("encarregado_email"), "Encarregado de dados")
        return super().write(vals)


class Ramo(_Empresa):
    _name = "inst.ramo"
    _description = "Ramo do site"
    _order = "ordem, ramo"
    _rec_name = "rotulo"

    ramo = fields.Selection(segmentos.OPCOES, "Ramo", required=True, help="Da lista de ramos do sistema.")
    rotulo = fields.Char("Rótulo comercial", required=True)
    ja_vem = fields.Text("Já vem com", help="Até 4 linhas, uma por item.")
    ordem = fields.Integer("Ordem", default=10)
    visivel = fields.Boolean("Visível no site", default=False)


class Documento(_Empresa):
    _name = "inst.documento"
    _description = "Documento legal"
    _order = "tipo, numero desc"
    _rec_name = "tipo"

    tipo = fields.Selection(TIPOS_DOCUMENTO, "Tipo", required=True)
    numero = fields.Integer("Número", required=True)
    texto = fields.Text("Texto", required=True,
                        help="Formatação restrita: '## ' abre um título; linhas em branco separam parágrafos.")
    vigente_de = fields.Date("Vigente de")
    publicado_em = fields.Datetime("Publicado em", readonly=True)
    sha256 = fields.Char("SHA-256 do texto", readonly=True)

    def write(self, vals):
        for doc in self:
            if doc.publicado_em:
                raise InstErro("Documento publicado não muda. Crie a versão seguinte com outro número.")
        return super().write(vals)

    def unlink(self):
        for doc in self:
            if doc.publicado_em:
                raise InstErro("Documento publicado não se apaga.")
        return super().unlink()


class Publicacao(_Empresa):
    _name = "inst.publicacao"
    _description = "Publicação do site"
    _order = "numero desc"
    _rec_name = "numero"

    numero = fields.Integer("Número", readonly=True)
    criado_em = fields.Datetime("Criada em", readonly=True)
    criado_por = fields.Char("Criada por", readonly=True)
    situacao = fields.Selection([("publicada", "Publicada"), ("revertida", "Revertida")], "Situação", readonly=True)
    manifesto_sha256 = fields.Char("Manifesto (SHA-256)", readonly=True)
    diretorio = fields.Char("Pasta do snapshot", readonly=True)

    def unlink(self):
        raise InstErro("Publicação do site não se apaga.")


class Pagina(_Empresa):
    _name = "inst.pagina"
    _description = "Página do site"
    _order = "ordem, nome"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True, help="Como aparece no menu e na aba do navegador.")
    caminho = fields.Char("Endereço", required=True,
                          help="'/' para o início, ou um nome curto: /planos, /sobre-nos.")
    inicial = fields.Boolean("Página inicial", default=False)
    no_menu = fields.Boolean("Fora do menu", default=False, help="Marcada: some do menu, mas continua no ar.")
    ordem = fields.Integer("Ordem no menu", default=10)
    ativo = fields.Boolean("Ativa", default=True, help="Desmarcada: sai do site. A página não é apagada.")
    titulo_seo = fields.Char("Título na busca")
    descricao_seo = fields.Text("Descrição na busca")
    modelo_codigo = fields.Char("Modelo de origem")                 # gravado pelo serviço; a tela mostra só leitura
    blocos = fields.Json("Blocos", help="Conteúdo da página. Editado no editor de blocos.")
    atualizado_em = fields.Datetime("Atualizado em")

    def _checar(self, vals: dict) -> None:
        if "caminho" in vals and not CAMINHO_RE.match(vals["caminho"] or ""):
            raise InstErro("Endereço: use / ou um nome curto, com letras minúsculas, números e hífen (ex.: /planos).")
        if vals.get("caminho") in CAMINHOS_RESERVADOS:
            raise InstErro("Este endereço é reservado do sistema. Escolha outro.")

    def create(self, row: dict):
        self._checar(row)
        return super().create({"blocos": [], **row})

    def write(self, vals: dict):
        self._checar(vals)
        return super().write(vals)

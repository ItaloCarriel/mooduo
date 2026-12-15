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
    link_demo = fields.Char("Link da demonstração")
    link_entrar = fields.Char("Link de entrar")
    redes = fields.Text("Redes", help="Uma por linha: nome | endereço.")
    atualizado_em = fields.Datetime("Atualizado em", readonly=True)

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
    ja_vem = fields.Text("Já vem com", help="Até 3 linhas, uma por item.")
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

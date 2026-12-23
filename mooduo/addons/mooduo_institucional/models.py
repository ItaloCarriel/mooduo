"""Site da Mooduo: dados públicos, ramos, documentos legais, rodapé e publicações.

Documento publicado e publicação gravada não mudam o conteúdo (o banco repete a trava).
Publicar e reverter ficam no serviço.
"""

from __future__ import annotations

import re

from mooduo.addons.mooduo_core import segmentos
from mooduo.orm import Model, fields

TIPOS_DOCUMENTO = [("privacidade", "Política de privacidade"), ("termos", "Termos de uso")]
PURGE = [("pendente", "Pendente"), ("ok", "Ok"), ("falhou", "Falhou")]
_MARCADOR = re.compile(r"\[[^\]\n]{1,80}\]")


class SiteErro(ValueError):
    """Regra do site da Mooduo (mensagem para a pessoa)."""


def tem_marcador(texto) -> bool:
    return bool(texto) and bool(_MARCADOR.search(str(texto)))


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Dados(_Empresa):
    _name = "inst.dados"
    _description = "Dados públicos do site"
    _order = "id"
    _rec_name = "email_publico"

    whatsapp = fields.Char("WhatsApp", help="Com DDD. Vira o link wa.me do site.")
    email_publico = fields.Char("E-mail público")
    telefone_publico = fields.Char("Telefone público")
    mostrar_endereco = fields.Boolean("Mostrar endereço completo", default=False,
                                      help="Ligado só se o endereço puder aparecer. Pode ser residencial.")
    encarregado_nome = fields.Char("Encarregado de dados")
    encarregado_email = fields.Char("E-mail do encarregado")
    encarregado_canal = fields.Char("Canal do encarregado")
    encarregado_designado = fields.Date("Designado em")
    demo_url = fields.Char("Link da demonstração", help="Vazio: o link some do site.")
    mostrar_entrar = fields.Boolean("Mostrar Entrar", default=True)
    teste_ativo = fields.Boolean("Teste grátis ativo", default=True)
    teste_dias = fields.Integer("Dias do teste", default=3)
    rede_instagram = fields.Char("Instagram")
    rede_linkedin = fields.Char("LinkedIn")
    rede_youtube = fields.Char("YouTube")

    def unlink(self):
        raise SiteErro("Os dados públicos não são apagados: esvazie os campos que não devem aparecer.")


class Ramo(_Empresa):
    _name = "inst.ramo"
    _description = "Ramo do site"
    _order = "ordem, rotulo"
    _rec_name = "rotulo"
    _vals_hooks = []

    atividade = fields.Selection(segmentos.OPCOES, "Ramo do cadastro", required=True)
    rotulo = fields.Char("Rótulo comercial", required=True, help="Ex.: Pet shop.")
    linha_1 = fields.Char("Já vem com (1)")
    linha_2 = fields.Char("Já vem com (2)")
    linha_3 = fields.Char("Já vem com (3)")
    ordem = fields.Integer("Ordem", default=10)
    visivel = fields.Boolean("Visível", default=True)
    card = fields.Boolean("Card na Home", default=False,
                          help="Até três ramos marcados viram os cards de Soluções. Os outros entram em Também para.")


def _ramo_valido(model, vals, rec):
    vals = dict(vals)
    for campo in ("rotulo", "linha_1", "linha_2", "linha_3"):
        if isinstance(vals.get(campo), str):
            vals[campo] = vals[campo].strip()
    atividade = vals.get("atividade") or (rec.atividade if rec else None)
    if atividade and atividade not in segmentos.ATIVIDADE:
        raise SiteErro(f"Ramo {atividade} não existe no cadastro.")
    return vals


Ramo._vals_hooks = [_ramo_valido]


def _numerar_documento(model, vals, rec):
    vals = dict(vals)
    if rec is None and not vals.get("numero"):
        tipo = vals.get("tipo") or "privacidade"
        vals["numero"] = model.env.conn.execute(
            "SELECT coalesce(max(numero), 0) + 1 FROM inst_documento WHERE company_id = %s AND tipo = %s",
            (model.env.company_id, tipo)).fetchone()[0]
    return vals


class Documento(_Empresa):
    _name = "inst.documento"
    _description = "Documento legal"
    _order = "tipo, numero desc"
    _rec_name = "numero"
    _vals_hooks = [_numerar_documento]

    tipo = fields.Selection(TIPOS_DOCUMENTO, "Tipo", required=True)
    numero = fields.Integer("Número")
    texto = fields.Text("Texto", required=True,
                        help="Títulos com ## no começo da linha, listas com - no começo da linha. Sem HTML.")
    vigente_de = fields.Date("Vigente desde", required=True)
    publicado_em = fields.Datetime("Publicado em", readonly=True)
    sha256 = fields.Char("SHA-256", readonly=True)

    def unlink(self):
        raise SiteErro("Documento publicado não se apaga. Rascunho se arquiva deixando de publicar.")


class Rodape(_Empresa):
    _name = "inst.rodape"
    _description = "Rodapé do site"
    _order = "id"
    _rec_name = "texto_legal"

    texto_legal = fields.Text("Texto legal")
    link_ids = fields.One2many("inst.rodape_link", "rodape_id", "Links", editable=True)


class RodapeLink(_Empresa):
    _name = "inst.rodape_link"
    _description = "Link do rodapé"
    _order = "ordem, rotulo"
    _rec_name = "rotulo"
    _embedded = True

    rodape_id = fields.Many2one("inst.rodape", "Rodapé", required=True)
    rotulo = fields.Char("Rótulo", required=True)
    url = fields.Char("Link", required=True)
    ordem = fields.Integer("Ordem", default=10)


class Publicacao(_Empresa):
    _name = "inst.publicacao"
    _description = "Publicação do site"
    _order = "numero desc"
    _rec_name = "numero"

    numero = fields.Integer("Número", readonly=True)
    criado_em = fields.Datetime("Criada em", readonly=True)
    criado_por = fields.Many2one("core.user", "Por", readonly=True)
    vigente = fields.Boolean("Vigente", readonly=True)
    purge = fields.Selection(PURGE, "Cache", readonly=True)
    sha256 = fields.Char("SHA-256", readonly=True)
    conteudo = fields.Json("Conteúdo", readonly=True)

    def unlink(self):
        raise SiteErro("Publicação não é apagada: use Reverter para voltar a uma anterior.")


import sys  # noqa: E402

if "mooduo.web.institucional_web" not in sys.modules:
    from mooduo.web import institucional_web as _institucional_web  # noqa: E402,F401

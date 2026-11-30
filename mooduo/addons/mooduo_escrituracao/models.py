"""Cadastro do contabilista, gerações do TXT e as marcas de escrituração na empresa."""

from __future__ import annotations

from mooduo.orm import Model, fields

from mooduo.addons.mooduo_core.models import Company

TIPOS = [("icms_ipi", "EFD ICMS/IPI"), ("contribuicoes", "EFD Contribuições")]
FINALIDADES = [("original", "Original"), ("retificadora", "Retificadora")]
STATUS = [("validando", "Validando"), ("invalido", "Inválido"), ("gerado", "Gerado")]
PERFIL = [("A", "A — detalhado"), ("B", "B — sintético"), ("C", "C — sintético, sem estoque")]
ATIVIDADE = [("0", "Industrial ou equiparado"), ("1", "Outros")]
APRO_CRED = [("1", "Apropriação direta"), ("2", "Rateio proporcional")]


class Contabilista(Model):
    """Um contabilista por empresa. O registro 0100 sai daqui; o parceiro do Mooduo não tem CRC."""

    _name = "escrituracao.contabilista"
    _description = "Contabilista"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    cpf = fields.Char("CPF", required=True)
    crc = fields.Char("CRC", required=True)
    email = fields.Char("E-mail")
    fone = fields.Char("Telefone")
    cnpj = fields.Char("CNPJ do escritório")
    cep = fields.Char("CEP")
    logradouro = fields.Char("Endereço")
    numero = fields.Char("Número")
    complemento = fields.Char("Complemento")
    bairro = fields.Char("Bairro")
    municipio_ibge = fields.Char("Município (IBGE)")


class Geracao(Model):
    """Uma tentativa de arquivo. Inválida guarda o relatório e não guarda o TXT."""

    _name = "escrituracao.geracao"
    _description = "Geração de SPED"
    _order = "criado_em desc"
    _rec_name = "tipo"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    tipo = fields.Selection(TIPOS, "Arquivo", required=True)
    dt_ini = fields.Date("Início", required=True)
    dt_fin = fields.Date("Fim", required=True)
    cod_ver = fields.Char("Código do leiaute", required=True)
    guia = fields.Char("Guia", required=True)
    finalidade = fields.Selection(FINALIDADES, "Finalidade", required=True, default="original")
    hash_anterior = fields.Char("Hash da escrituração anterior")
    status = fields.Selection(STATUS, "Situação", required=True, default="validando")
    txt = fields.Text("TXT")
    sha256 = fields.Char("SHA-256")
    relatorio = fields.Json("Relatório")
    resumo = fields.Text("O que o relatório apontou")
    usuario_id = fields.UUID("Usuário")
    criado_em = fields.Datetime("Gerado em")


class Registro(Model):
    """Linha gerada, com o código do registro e o texto. Serve para auditar e remontar o arquivo."""

    _name = "escrituracao.registro"
    _description = "Registro da escrituração"
    _order = "ordem"
    _rec_name = "codigo"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    geracao_id = fields.Many2one("escrituracao.geracao", "Geração", required=True)
    bloco = fields.Char("Bloco", required=True)
    codigo = fields.Char("Registro", required=True)
    ordem = fields.Integer("Ordem", required=True)
    linha = fields.Text("Linha", required=True)
    campos = fields.Json("Campos")


def _empresa_escrituracao(model, vals, rec):
    dia = vals.get("escrituracao_dia_fechamento")
    if dia not in (None, ""):
        try:
            n = int(dia)
        except (TypeError, ValueError):
            raise ValueError("O dia de fechamento fica entre 1 e 28.") from None
        if not 1 <= n <= 28:
            raise ValueError("O dia de fechamento fica entre 1 e 28.")
    return vals


if "escrituracao_perfil" not in Company._fields:
    Company._add_field("escrituracao_obrigada_icms", fields.Boolean(
        "Obrigada à EFD ICMS/IPI", default=False,
        help="No Simples, o arquivo só sai com esta marca. MEI não gera. Lucro Presumido e Lucro Real geram pelo regime."))
    Company._add_field("escrituracao_obrigada_contrib", fields.Boolean(
        "Obrigada à EFD Contribuições", default=False,
        help="No Simples, o arquivo só sai com esta marca. MEI não gera. Lucro Presumido e Lucro Real geram pelo regime."))
    Company._add_field("escrituracao_perfil", fields.Selection(PERFIL, "Perfil do declarante na EFD"))
    Company._add_field("escrituracao_atividade", fields.Selection(
        ATIVIDADE, "Atividade na EFD", default="1"))
    Company._add_field("escrituracao_ind_apro_cred", fields.Selection(
        APRO_CRED, "Apropriação do crédito de PIS/COFINS", default="1",
        help="Entra no registro 0110 quando o regime é não cumulativo. O regime em si continua o do cadastro."))
    Company._add_field("escrituracao_incluir_ibs", fields.Boolean(
        "Incluir IBS, CBS e IS no SPED", default=False,
        help="Desligado. O leiaute atual não tem registro para esses tributos; quando o guia publicar, o mesmo pacote passa a escrevê-los, ainda desligado até esta marca."))
    Company._add_field("escrituracao_dia_fechamento", fields.Integer(
        "Dia de fechamento do envio de XML",
        help="Dia do mês, de 1 a 28, em que o envio dos XML à contabilidade fecha. O envio em si entra numa etapa seguinte."))
    if _empresa_escrituracao not in Company._vals_hooks:
        Company._vals_hooks.append(_empresa_escrituracao)

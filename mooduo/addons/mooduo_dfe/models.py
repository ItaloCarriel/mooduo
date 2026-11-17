"""mooduo_dfe — documentos fiscais recebidos (NF-e e CT-e) buscados na SEFAZ.

Estado local do nó (nada é publicado na outbox):

* ``dfe.ponteiro``  o NSU de cada empresa **e serviço** (as sequências de NF-e e CT-e são independentes);
* ``dfe.documento`` um registro por documento baixado, com o XML (defesa contra duplicados por NSU e por chave);
* ``dfe.erro``      o que não deu para baixar, interpretar ou manifestar.
"""

from __future__ import annotations

from mooduo.orm import Model, fields

TIPOS_DOCUMENTO = [
    ("nfe", "NF-e"), ("resumo_nfe", "Resumo de NF-e"), ("evento", "Evento de NF-e"),
    ("resumo_evento", "Resumo de evento"), ("cte", "CT-e"), ("resumo_cte", "Resumo de CT-e"),
    ("evento_cte", "Evento de CT-e"), ("resumo_evento_cte", "Resumo de evento de CT-e"),
    ("desconhecido", "Desconhecido"),
]
SERVICOS = [("nfe", "NF-e"), ("cte", "CT-e")]
MANIFESTACOES = [("ciencia", "Ciência da operação"), ("confirmar", "Confirmação da operação"),
                 ("desconhecer", "Desconhecimento da operação"), ("nao_realizada", "Operação não realizada")]


class Ponteiro(Model):
    _name = "dfe.ponteiro"
    _description = "Ponteiro NSU"
    _order = "servico"
    _rec_name = "servico"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    servico = fields.Selection(SERVICOS, "Serviço", required=True)
    ult_nsu = fields.Char("Último NSU", default="000000000000000")
    max_nsu = fields.Char("Maior NSU", default="000000000000000")
    ultima_consulta = fields.Datetime("Última consulta")
    proxima_consulta = fields.Datetime("Próxima consulta")
    ultimo_cstat = fields.Integer("Último cStat")
    ultimo_motivo = fields.Char("Último motivo")


class Documento(Model):
    _name = "dfe.documento"
    _description = "Documento fiscal recebido"
    _order = "data_documento desc"
    _rec_name = "chave"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    servico = fields.Selection(SERVICOS, "Serviço", required=True)
    nsu = fields.Char("NSU", required=True)
    schema = fields.Char("Schema")
    tipo = fields.Selection(TIPOS_DOCUMENTO, "Tipo", required=True)
    chave = fields.Char("Chave de acesso")
    cnpj_emitente = fields.Char("CNPJ do emitente")
    nome_emitente = fields.Char("Emitente")
    numero = fields.Char("Número")
    serie = fields.Char("Série")
    valor = fields.Monetary("Valor")
    data_documento = fields.Datetime("Emissão")
    tp_evento = fields.Char("Tipo do evento")
    n_seq_evento = fields.Char("Sequência do evento")
    situacao = fields.Char("Situação")
    xml = fields.Text("XML", required=True)
    sha256 = fields.Char("SHA-256", required=True)
    baixado_em = fields.Datetime("Baixado em")
    manifestado_em = fields.Datetime("Manifestado em")
    manifestacao = fields.Selection(MANIFESTACOES, "Manifestação")
    pdf = fields.Binary("DANFE / DACTE (PDF)")
    pdf_em = fields.Datetime("PDF gerado em")


class Erro(Model):
    _name = "dfe.erro"
    _description = "Erro de documentos fiscais"
    _order = "momento desc"
    _rec_name = "mensagem"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    momento = fields.Datetime("Momento")
    etapa = fields.Char("Etapa", required=True)
    nsu = fields.Char("NSU")
    chave = fields.Char("Chave")
    mensagem = fields.Char("Mensagem", required=True)
    detalhe = fields.Text("Detalhe")
    conteudo = fields.Text("Conteúdo guardado")
    resolvido = fields.Boolean("Resolvido")


# --------------------------------------------------------------------------- certificado no cadastro da empresa
# Colunas criadas pela migração 0002 em core_company; a tela da empresa ganha a aba "Certificado digital".
from mooduo.addons.mooduo_core.models import Company  # noqa: E402


def _hook_certificado(model, vals: dict, rec) -> dict:
    """Confere o .pfx e a senha na hora de salvar a empresa e guarda só o que a tela precisa mostrar."""
    from . import cripto
    from .sefaz.certificado import Certificado, ErroCertificado

    senha = vals.pop("cert_senha", None)
    remover = vals.pop("cert_remover", False)
    if remover:
        vals.update(cert_pfx=None, cert_senha_enc=None, cert_titular=None, cert_cnpj=None, cert_validade=None)
        return vals
    pfx = vals.get("cert_pfx")
    if not pfx and not senha:
        return vals
    cur = dict(rec._records[0]) if rec else {}
    if not pfx:
        pfx = cur.get("cert_pfx")
        if not pfx:
            raise ValueError("Certificado digital: envie o arquivo .pfx junto com a senha.")
        pfx = bytes(pfx)
    if not senha:
        if not vals.get("cert_pfx") and cur.get("cert_senha_enc"):
            senha = cripto.decifrar(cur["cert_senha_enc"])
        else:
            raise ValueError("Certificado digital: informe a senha do certificado.")
    try:
        cert = Certificado("", senha, bruto=bytes(pfx))
        cert.validar(avisar_dias_antes=-1)
    except ErroCertificado as erro:
        raise ValueError(f"Certificado digital: {erro}") from None
    cnpj = "".join(c for c in str(vals.get("cnpj") or cur.get("cnpj") or "") if c.isdigit())
    if cert.cnpj and cnpj and cert.cnpj[:8] != cnpj[:8]:
        raise ValueError(f"Certificado digital: o certificado é do CNPJ {cert.cnpj}, que não é da mesma empresa "
                         f"(raiz {cnpj[:8]}). Use o certificado desta empresa ou da matriz.")
    vals.update(cert_pfx=bytes(pfx), cert_senha_enc=cripto.cifrar(senha), cert_cnpj=cert.cnpj or None,
                cert_titular=cert.nome_comum or None, cert_validade=cert.validade)
    return vals


if "cert_pfx" not in Company._fields:
    Company._add_field("cert_pfx", fields.Binary("Certificado digital (.pfx)", help="Arquivo do certificado A1 da empresa. "
                       "Uma filial sem certificado próprio usa o da matriz."))
    Company._add_field("cert_senha", fields.Char("Senha do certificado", store=False,
                       help="Só é pedida ao enviar ou trocar o certificado. Fica guardada cifrada."))
    Company._add_field("cert_remover", fields.Boolean("Remover certificado", store=False))
    Company._add_field("cert_senha_enc", fields.Char(readonly=True))
    Company._add_field("cert_titular", fields.Char("Titular", readonly=True))
    Company._add_field("cert_cnpj", fields.Char("CNPJ do certificado", readonly=True))
    Company._add_field("cert_validade", fields.Datetime("Válido até", readonly=True))
    Company._vals_hooks.append(_hook_certificado)

"""mooduo_frete — frota, condutores e viagens (a viagem é o que o MDF-e manifesta).

O frete RECEBIDO (CT-e tomado, de transportadora contratada) continua em Notas recebidas (``mooduo_dfe``); aqui fica
o frete ENVIADO: carga própria e serviço de transporte a terceiros. Os documentos transportados (NF-e/CT-e já
autorizados) entram na viagem e o MDF-e sai dela, pelo emissor fiscal (``mooduo_fiscal_br``).
"""

from __future__ import annotations

import re

from mooduo.orm import Model, fields

UFS = [(u, u) for u in ("AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE",
                        "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO")]
TIPOS_VEICULO = [("tracao", "Tração (cavalo/caminhão)"), ("reboque", "Reboque / semirreboque")]
TP_ROD = [("01", "Truck"), ("02", "Toco"), ("03", "Cavalo mecânico"), ("04", "VAN"), ("05", "Utilitário"),
          ("06", "Outros")]
TP_CAR = [("00", "Não aplicável"), ("01", "Aberta"), ("02", "Fechada/baú"), ("03", "Graneleira"),
          ("04", "Porta contêiner"), ("05", "Sider")]
EIXOS = [("02", "2 eixos"), ("04", "3 eixos"), ("06", "4 eixos"), ("07", "5 eixos"), ("08", "6 eixos"),
         ("10", "7 eixos"), ("11", "8 eixos"), ("12", "9 eixos"), ("13", "10 eixos"), ("14", "Acima de 10 eixos")]
TP_PROP = [("0", "TAC agregado"), ("1", "TAC independente"), ("2", "Outros")]
ESTADOS = [("rascunho", "Rascunho"), ("emitida", "MDF-e emitido"), ("encerrada", "Encerrada"),
           ("cancelada", "Cancelada")]
TP_EMIT = [("2", "Carga própria"), ("1", "Prestador de serviço de transporte (frete a terceiros)"),
           ("3", "CT-e globalizado")]
TP_TRANSP = [("1", "ETC (empresa de transporte de cargas)"), ("2", "TAC (transportador autônomo)"),
             ("3", "CTC (cooperativa)")]
TP_CARGA = [("01", "Granel sólido"), ("02", "Granel líquido"), ("03", "Frigorificada"), ("04", "Conteinerizada"),
            ("05", "Carga geral"), ("06", "Neogranel"), ("07", "Perigosa (granel sólido)"),
            ("08", "Perigosa (granel líquido)"), ("09", "Perigosa (frigorificada)"),
            ("10", "Perigosa (conteinerizada)"), ("11", "Perigosa (carga geral)"), ("12", "Granel pressurizada")]
UNIDADES = [("01", "KG"), ("02", "TON")]
TP_VALE = [("", ""), ("01", "TAG"), ("04", "Cupom / comprovante")]
TP_DOC = [("nfe", "NF-e"), ("cte", "CT-e")]

try:
    from mooduo.addons.mooduo_settings import sequencia as _seq

    _seq.registrar_padrao("frete.viagem", "Viagem (MDF-e)", "VG/{ano}/", modelo="frete.viagem")
except Exception:  # noqa: BLE001 — sem configurações a numeração usa o formato fixo
    pass


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Veiculo(_Empresa):
    _name = "frete.veiculo"
    _description = "Veículo da frota"
    _order = "placa"
    _rec_name = "placa"

    placa = fields.Char("Placa", required=True)
    tipo = fields.Selection(TIPOS_VEICULO, "Tipo", required=True, default="tracao")
    renavam = fields.Char("Renavam")
    uf = fields.Selection(UFS, "UF de licenciamento")
    tara = fields.Integer("Tara (kg)", required=True, default=0)
    cap_kg = fields.Integer("Capacidade (kg)", default=0)
    cap_m3 = fields.Integer("Capacidade (m³)", default=0)
    n_eixos = fields.Integer("Número de eixos do veículo", help="Para o CIOT: veículo automotor de 2 a 4 eixos, "
                             "implemento de 1 a 4.")
    tp_rod = fields.Selection(TP_ROD, "Tipo de rodado", default="03", help="Só vale para o veículo de tração.")
    tp_car = fields.Selection(TP_CAR, "Tipo de carroceria", default="00")
    eixos = fields.Selection(EIXOS, "Eixos (categoria do pedágio)")
    proprio = fields.Boolean("Veículo da empresa", default=True,
                             help="Desmarque para veículo de terceiro ou agregado: o proprietário vai no MDF-e.")
    prop_parceiro_id = fields.Many2one("core.parceiro", "Proprietário", check_company=True)
    prop_rntrc = fields.Char("RNTRC do proprietário")
    prop_tipo = fields.Selection(TP_PROP, "Tipo do proprietário", default="2")
    interno = fields.Char("Código interno")
    observacao = fields.Text("Observação")
    ativo = fields.Boolean("Ativo", default=True)


class Condutor(_Empresa):
    _name = "frete.condutor"
    _description = "Condutor"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True)
    cpf = fields.Char("CPF", required=True)
    telefone = fields.Char("Telefone")
    ativo = fields.Boolean("Ativo", default=True)


class Viagem(_Empresa):
    _name = "frete.viagem"
    _description = "Viagem"
    _order = "nome desc"
    _rec_name = "nome"

    nome = fields.Char("Viagem")
    estado = fields.Selection(ESTADOS, "Situação", required=True, default="rascunho")
    tp_emit = fields.Selection(TP_EMIT, "Quem emite", required=True, default="2")
    tp_transp = fields.Selection(TP_TRANSP, "Tipo de transportador",
                                 help="Só para prestador de serviço de transporte ou CT-e globalizado.")
    uf_ini = fields.Selection(UFS, "UF de início")
    uf_fim = fields.Selection(UFS, "UF de fim")
    cidade_carga_id = fields.Many2one("clientes.cidade", "Município de carregamento", check_company=True)
    inicio_viagem = fields.Datetime("Início da viagem")
    veiculo_id = fields.Many2one("frete.veiculo", "Veículo de tração", check_company=True,
                                 domain=[["tipo", "=", "tracao"], ["ativo", "=", True]])
    reboque_id = fields.Many2one("frete.veiculo", "Reboque 1", check_company=True,
                                 domain=[["tipo", "=", "reboque"], ["ativo", "=", True]])
    reboque2_id = fields.Many2one("frete.veiculo", "Reboque 2", check_company=True,
                                  domain=[["tipo", "=", "reboque"], ["ativo", "=", True]])
    reboque3_id = fields.Many2one("frete.veiculo", "Reboque 3", check_company=True,
                                  domain=[["tipo", "=", "reboque"], ["ativo", "=", True]])
    condutor_id = fields.Many2one("frete.condutor", "Condutor", check_company=True, domain=[["ativo", "=", True]])
    condutor2_id = fields.Many2one("frete.condutor", "Condutor 2", check_company=True, domain=[["ativo", "=", True]])
    rntrc = fields.Char("RNTRC do transportador")
    ciot = fields.Char("CIOT", help="Código gerado ANTES da viagem (instituição de pagamento ou ANTT).")
    ciot_responsavel = fields.Char("CPF/CNPJ de quem gerou o CIOT")
    ciot_estado = fields.Char("Situação do CIOT na ANTT")
    ciot_verificador = fields.Char("Código verificador do CIOT")
    ciot_protocolo = fields.Char("Protocolo da ANTT")
    ciot_aviso = fields.Char("Aviso da ANTT ao transportador")
    ciot_motivo = fields.Char("Retorno da ANTT")
    ciot_destinatario = fields.Char("CPF/CNPJ do destinatário da carga (CIOT)")
    ciot_fim_viagem = fields.Date("Previsão de fim da viagem (CIOT)")
    ciot_distancia = fields.Integer("Distância percorrida (km)")
    ciot_natureza = fields.Char("Código da natureza da carga (ANTT)")
    ciot_dispensado = fields.Boolean("CIOT dispensado", help="Só nas dispensas previstas na Portaria SUROC 6/2026, "
                                                            "art. 29 (ex.: transporte internacional).")
    vale_fornecedor = fields.Char("CNPJ da fornecedora do vale-pedágio")
    vale_valor = fields.Numeric("Valor do vale-pedágio", digits=(16, 2))
    vale_numero = fields.Char("Número do comprovante de compra")
    vale_tipo = fields.Selection(TP_VALE, "Tipo do vale-pedágio")
    contratante_id = fields.Many2one("core.parceiro", "Contratante do frete", check_company=True)
    contratado_id = fields.Many2one("core.parceiro", "Transportador contratado (pagamento)", check_company=True)
    valor_frete = fields.Numeric("Valor do frete contratado", digits=(16, 2))
    a_prazo = fields.Boolean("Pagamento a prazo")
    vencimento = fields.Date("Vencimento")
    adiantamento = fields.Numeric("Adiantamento", digits=(16, 2))
    pix = fields.Char("Chave PIX do transportador")
    seguradora = fields.Char("Seguradora")
    seguradora_cnpj = fields.Char("CNPJ da seguradora")
    apolice = fields.Char("Apólice")
    averbacao = fields.Char("Averbação")
    produto = fields.Char("Produto predominante")
    tp_carga = fields.Selection(TP_CARGA, "Tipo da carga", default="05")
    ncm = fields.Char("NCM")
    valor_carga = fields.Numeric("Valor total da carga", digits=(16, 2),
                                 help="Em branco: soma o valor dos documentos.")
    peso_carga = fields.Numeric("Peso total da carga", digits=(16, 4), help="Em branco: soma o peso dos documentos.")
    unidade = fields.Selection(UNIDADES, "Unidade do peso", default="01")
    doc_ids = fields.One2many("frete.viagem_doc", "viagem_id", "Documentos transportados", editable=True)
    mdfe_chave = fields.Char("Chave do MDF-e")
    mdfe_protocolo = fields.Char("Protocolo")
    mdfe_situacao = fields.Char("Situação na SEFAZ")
    mdfe_motivo = fields.Char("Retorno da SEFAZ")
    observacao = fields.Text("Informações complementares")


class ViagemDoc(_Empresa):
    _name = "frete.viagem_doc"
    _description = "Documento transportado"
    _order = "sequencia, id"
    _rec_name = "chave"

    viagem_id = fields.Many2one("frete.viagem", "Viagem", required=True, check_company=True)
    sequencia = fields.Integer("Ordem", default=10)
    emitido_id = fields.Many2one("fiscal.emitido", "Documento fiscal emitido", check_company=True,
                                 domain=[["situacao", "=", "autorizada"]],
                                 help="Escolha a NF-e/CT-e já autorizado: chave, valor, peso e município de descarga "
                                      "vêm dele.")
    tipo = fields.Selection(TP_DOC, "Tipo", required=True, default="nfe")
    chave = fields.Char("Chave de acesso")
    uf = fields.Selection(UFS, "UF de descarga", help="Escolha a UF primeiro: a lista de cidades mostra as do estado.")
    cidade_id = fields.Many2one("clientes.cidade", "Município de descarga", check_company=True,
                                help="Escolha a cidade: o código IBGE e o nome vêm dela. Com o documento fiscal escolhido, "
                                     "a cidade do destinatário já vem preenchida.")
    cod_municipio = fields.Char("Código IBGE do município de descarga")
    municipio = fields.Char("Município de descarga (nome)")
    valor = fields.Numeric("Valor", digits=(16, 2))
    peso = fields.Numeric("Peso", digits=(16, 4))


# --------------------------------------------------------------------------- ganchos de gravação
def _viagem_hook(model, vals, rec):
    from .servico import preparar_viagem

    return preparar_viagem(model, vals, rec)


def _doc_hook(model, vals, rec):
    from .servico import preparar_doc

    return preparar_doc(model, vals, rec)


PLACA = re.compile(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}")        # AAA9999 (antiga) e AAA9A99 (Mercosul)


def placa_valida(placa: str) -> bool:
    return bool(PLACA.fullmatch(placa or ""))


def _veiculo_hook(model, vals, rec):
    if vals.get("placa"):
        vals["placa"] = "".join(c for c in str(vals["placa"]).upper() if c.isalnum())
        if not placa_valida(vals["placa"]):
            raise ValueError(f"Placa inválida: {vals['placa']}. Use 7 caracteres, como ABC1234 ou ABC1D23.")
    return vals


Viagem._vals_hooks.append(_viagem_hook)
ViagemDoc._vals_hooks.append(_doc_hook)
Veiculo._vals_hooks.append(_veiculo_hook)


CFOP_FRETE = ["5351", "5352", "5353", "5354", "5355", "5356", "5357", "5359", "5931", "5932",
              "6351", "6352", "6353", "6354", "6355", "6356", "6357", "6359", "6931", "6932", "7358"]
TOMADORES = [("0", "Remetente"), ("3", "Destinatário")]
ICMS_CST = [("00", "00 - Tributado"), ("40", "40 - Isento"), ("41", "41 - Não tributado"), ("51", "51 - Diferido")]
ESTADOS_CTE = [("rascunho", "Rascunho"), ("emitido", "CT-e emitido"), ("cancelado", "Cancelado")]

try:
    _seq.registrar_padrao("frete.conhecimento", "Ficha de frete (CT-e)", "FR/{ano}/", modelo="frete.conhecimento")
except Exception:  # noqa: BLE001
    pass


class Conhecimento(_Empresa):
    """Ficha de frete: o que o CT-e precisa além da fatura de cliente (partes, carga e documentos)."""

    _name = "frete.conhecimento"
    _description = "Ficha de frete (CT-e)"
    _order = "nome desc"
    _rec_name = "nome"

    nome = fields.Char("Ficha")
    estado = fields.Selection(ESTADOS_CTE, "Situação", required=True, default="rascunho")
    movimento_id = fields.Many2one("fin.movimento", "Fatura de cliente", check_company=True)
    carrinho_id = fields.Many2one("ped.carrinho", "Carrinho (pedido de frete)", check_company=True)
    remetente_id = fields.Many2one("core.parceiro", "Remetente", check_company=True)
    destinatario_id = fields.Many2one("core.parceiro", "Destinatário", check_company=True)
    tomador = fields.Selection(TOMADORES, "Quem paga o frete (tomador)", required=True, default="0")
    cfop_id = fields.Many2one("entrada.cfop", "CFOP do frete", check_company=False, domain=[["codigo", "in", CFOP_FRETE]],
                              help="Escolha na tabela de CFOP: 5353 dentro do estado, 6353 para outro estado.")
    natureza = fields.Char("Natureza da operação", default="PRESTACAO DE SERVICO DE TRANSPORTE")
    valor_frete = fields.Numeric("Valor do frete", digits=(16, 2), help="Em branco: total da fatura.")
    pedagio = fields.Numeric("Pedágio (dentro do frete)", digits=(16, 2))
    icms_cst = fields.Selection(ICMS_CST, "ICMS", required=True, default="00",
                                help="No Simples Nacional o CT-e sai pelo grupo do Simples, sem estes campos.")
    icms_aliquota = fields.Numeric("Alíquota do ICMS (%)", digits=(8, 4))
    rntrc = fields.Char("RNTRC do transportador")
    produto = fields.Char("Produto predominante")
    carga_valor = fields.Numeric("Valor da carga", digits=(16, 2), help="Em branco: soma dos documentos.")
    carga_peso = fields.Numeric("Peso da carga", digits=(16, 4), help="Em branco: soma dos documentos.")
    unidade = fields.Selection(UNIDADES, "Unidade do peso", default="01")
    doc_ids = fields.One2many("frete.conhecimento_doc", "conhecimento_id", "NF-e transportadas", editable=True)
    observacao = fields.Text("Observações")
    cte_chave = fields.Char("Chave do CT-e")
    cte_protocolo = fields.Char("Protocolo")
    cte_situacao = fields.Char("Situação na SEFAZ")
    cte_motivo = fields.Char("Retorno da SEFAZ")


class ConhecimentoDoc(_Empresa):
    _name = "frete.conhecimento_doc"
    _description = "NF-e do CT-e"
    _order = "sequencia, id"
    _rec_name = "chave"

    conhecimento_id = fields.Many2one("frete.conhecimento", "Ficha", required=True, check_company=True)
    sequencia = fields.Integer("Ordem", default=10)
    emitido_id = fields.Many2one("fiscal.emitido", "NF-e emitida", check_company=True,
                                 domain=[["situacao", "=", "autorizada"], ["documento", "=", "nfe"]],
                                 help="Escolha a NF-e autorizada: chave, valor e peso vêm dela.")
    tipo = fields.Selection(TP_DOC, "Tipo", default="nfe")
    chave = fields.Char("Chave de acesso")
    valor = fields.Numeric("Valor", digits=(16, 2))
    peso = fields.Numeric("Peso", digits=(16, 4))


def _conhecimento_hook(model, vals, rec):
    from .servico import preparar_conhecimento

    return preparar_conhecimento(model, vals, rec)


Conhecimento._vals_hooks.append(_conhecimento_hook)
ConhecimentoDoc._vals_hooks.append(_doc_hook)


# --------------------------------------------------------------------------- logística (mooduo_frete 0.7.0)
class Tabela(_Empresa):
    _name = "frete.tabela"
    _description = "Tabela de frete"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Tabela de frete", required=True)
    contratante_id = fields.Many2one("core.parceiro", "Cliente da tabela", check_company=True,
                                     help="Em branco: tabela geral, usada para qualquer cliente.")
    vigencia_ini = fields.Date("Vigente desde")
    vigencia_fim = fields.Date("Vigente até")
    ativo = fields.Boolean("Ativa", default=True)
    observacao = fields.Text("Observações")
    linha_ids = fields.One2many("frete.tabela_linha", "tabela_id", "Linhas da tabela", editable=True)


class TabelaLinha(_Empresa):
    _name = "frete.tabela_linha"
    _description = "Linha da tabela de frete"
    _order = "id"
    _rec_name = "origem_cidade_id"

    tabela_id = fields.Many2one("frete.tabela", "Tabela", required=True, check_company=True)
    origem_cidade_id = fields.Many2one("clientes.cidade", "Origem", check_company=True,
                                       help="Em branco: qualquer origem.")
    destino_cidade_id = fields.Many2one("clientes.cidade", "Destino (cidade)", check_company=True,
                                        help="Em branco: qualquer cidade do destino (use a UF).")
    destino_uf = fields.Selection(UFS, "Destino (UF)", help="Usada quando a cidade de destino está em branco.")
    valor_fixo = fields.Numeric("Valor fixo (R$)", digits=(16, 2), default=0)
    valor_kg = fields.Numeric("R$ por kg", digits=(16, 4), default=0)
    valor_km = fields.Numeric("R$ por km", digits=(16, 4), default=0)
    minimo = fields.Numeric("Frete mínimo (R$)", digits=(16, 2), default=0)


class Trecho(_Empresa):
    _name = "frete.trecho"
    _description = "Trecho (distância entre cidades)"
    _order = "id"
    _rec_name = "origem_cidade_id"

    origem_cidade_id = fields.Many2one("clientes.cidade", "Origem", required=True, check_company=True)
    destino_cidade_id = fields.Many2one("clientes.cidade", "Destino", required=True, check_company=True)
    km = fields.Numeric("Distância (km)", digits=(10, 1), required=True)
    horas = fields.Numeric("Tempo estimado (h)", digits=(6, 2), default=0)


class Praca(_Empresa):
    _name = "frete.praca"
    _description = "Praça de pedágio"
    _order = "rodovia, nome"
    _rec_name = "nome"

    nome = fields.Char("Praça", required=True)
    rodovia = fields.Char("Rodovia")
    uf = fields.Selection(UFS, "UF")
    tarifa_2_eixos = fields.Numeric("Tarifa 2 eixos (R$)", digits=(16, 2), default=0,
                                    help="Copie da tabela oficial vigente da praça.")
    tarifa_eixo_extra = fields.Numeric("Acréscimo por eixo extra (R$)", digits=(16, 2), default=0)
    ativo = fields.Boolean("Ativa", default=True)


class ViagemPraca(_Empresa):
    _name = "frete.viagem_praca"
    _description = "Praça da rota da viagem"
    _order = "sequencia, id"
    _rec_name = "praca_id"

    viagem_id = fields.Many2one("frete.viagem", "Viagem", required=True, check_company=True)
    praca_id = fields.Many2one("frete.praca", "Praça", required=True, check_company=True)
    sequencia = fields.Integer("Ordem", default=10)


class Posicao(_Empresa):
    _name = "frete.posicao"
    _description = "Posição e evento da viagem"
    _order = "momento desc"
    _rec_name = "momento"

    viagem_id = fields.Many2one("frete.viagem", "Viagem", required=True, check_company=True)
    momento = fields.Datetime("Data e hora", required=True)
    latitude = fields.Numeric("Latitude", digits=(9, 6), required=True)
    longitude = fields.Numeric("Longitude", digits=(9, 6), required=True)
    velocidade = fields.Numeric("Velocidade (km/h)", digits=(6, 1))
    evento = fields.Selection([("posicao", "Posição"), ("saida", "Saída"), ("parada", "Parada"),
                               ("chegada", "Chegada"), ("entrega", "Entrega"), ("incidente", "Incidente")],
                              "Evento", default="posicao")
    descricao = fields.Char("Descrição")
    origem = fields.Char("Origem do dado", default="app", help="App, rastreador (API) ou manual.")


class ValePedagio(_Empresa):
    _name = "frete.vale_pedagio"
    _description = "Vale-pedágio da viagem"
    _order = "id desc"
    _rec_name = "viagem_id"

    viagem_id = fields.Many2one("frete.viagem", "Viagem", required=True, check_company=True)
    eixos = fields.Integer("Eixos da combinação")
    valor_estimado = fields.Numeric("Valor estimado (R$)", digits=(16, 2))
    situacao = fields.Selection([("estimado", "Estimado"), ("comprado", "Comprado"), ("erro", "Erro na compra")],
                                "Situação", default="estimado")
    operadora = fields.Char("Operadora")
    numero = fields.Char("Número do vale")
    fornecedor_cnpj = fields.Char("CNPJ da fornecedora")
    valor_comprado = fields.Numeric("Valor comprado (R$)", digits=(16, 2))
    erro = fields.Char("Motivo do erro")

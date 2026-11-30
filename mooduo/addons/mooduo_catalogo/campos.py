"""Lista de conferência do Cadastro de Produto: cada item da especificação → campo.

É a fonte única de três coisas: os campos acrescentados ao ``core.produto``
(``models.py``), o teste de cobertura (todo item tem campo no modelo e no
formulário) e o documento ``docs/specs/Cadastro_Produto_campos.md``.

Cada linha: (aba, bloco da especificação, item como está escrito na especificação,
nome do campo, definição do campo — ``None`` quando o campo já existia no núcleo).
Nomes descrevem o que o dado é; nenhum nome físico do banco antigo é usado.
"""

from __future__ import annotations

from decimal import Decimal

from ...orm import fields as F
from . import tabelas as T


def P(s, **kw):  # percentual (até 99.999,9999)
    return F.Numeric(s, digits=(9, 4), **kw)


def M(s, **kw):  # dinheiro
    return F.Monetary(s, **kw)


def Q(s, **kw):  # quantidade/peso (3 casas)
    return F.Numeric(s, digits=(14, 3), **kw)


def V4(s, **kw):  # valor unitário com 4 casas
    return F.Numeric(s, digits=(14, 4), **kw)


def B(s, **kw):
    return F.Boolean(s, default=False, **kw)


def C(s, **kw):
    return F.Char(s, **kw)


def S(sel, s, **kw):
    return F.Selection(sel, s, **kw)


def lookup(model, s, **kw):
    # check_company: a busca só aceita um registro que existe e que esta empresa enxerga
    return F.Many2one(model, s, check_company=True, **kw)


def grid(model, s):
    return F.One2many(model, "produto_id", s, editable=True)


def _reforma(campo: str, s: str, cls=None):
    """Campo da reforma tributária: vem do grupo de tributação, travado no produto.

    Guardado (aparece no evento e no PDV) e recalculado quando o produto troca de
    grupo ou quando o grupo muda (dependência ``grupo_tributacao_id.<campo>``).
    """
    def fn(rec):
        gid = rec._records[0].get("grupo_tributacao_id")
        if not gid:
            return None
        g = rec.env["fiscal.grupo_tributacao"].browse([gid])
        return g._records[0].get(campo) if g else None

    kind = cls or P
    return kind(s, compute=fn, depends=(f"grupo_tributacao_id.{campo}",), store=True,
                help="Vem do grupo de tributação; para mudar, troque o grupo.")


CUSTO_DEPENDS = ("valor_compra", "ipi_compra_percentual", "frete_percentual", "custo_fixo_percentual",
                 "custo_variavel_percentual", "comissao_varejo_percentual", "comissao_atacado_percentual",
                 "comissao_geral_percentual", "icms_compra_percentual", "icms_venda_percentual",
                 "fecoep_percentual", "icms_st_compra_valor")


def calc_custo(row: dict, tipo: str = "varejo") -> Decimal:
    """Custo de varejo/atacado.

    custo = valor de compra × (1 + (IPI + frete + custo fixo + custo variável + comissão
            (de varejo ou de atacado) + comissão geral + ICMS de venda + FECOEP − ICMS de compra) ÷ 100)
            + ICMS ST unitário de compra
    """
    def d(k):
        v = row.get(k)
        try:
            return Decimal(str(v)) if v not in (None, "") else Decimal(0)
        except Exception:  # noqa: BLE001
            return Decimal(0)

    base = d("valor_compra")
    if not base:
        return Decimal("0.00")
    pct = (d("ipi_compra_percentual") + d("frete_percentual") + d("custo_fixo_percentual")
           + d("custo_variavel_percentual") + d(f"comissao_{tipo}_percentual") + d("comissao_geral_percentual")
           + d("icms_venda_percentual") + d("fecoep_percentual") - d("icms_compra_percentual"))
    return (base * (1 + pct / 100) + d("icms_st_compra_valor")).quantize(Decimal("0.01"))


def _custo(tipo):
    def fn(rec):
        return calc_custo(rec._records[0], tipo)
    return fn


CAMPOS: list[tuple] = [
    # ------------------------------------------------------------------ CADASTRO
    ("Cadastro", "Identificação", "Código interno (gerado pelo sistema)", "codigo_interno",
     F.Integer("Código interno", generated=True, help="Número gerado pelo sistema; não muda.")),
    ("Cadastro", "Identificação", "Código visível ao operador", "sku", None),
    ("Cadastro", "Identificação", "Nome", "nome", None),
    ("Cadastro", "Identificação", "Código de barras", "gtin", None),
    ("Cadastro", "Identificação", "Código da empresa", "codigo_empresa", C("Código da empresa")),
    ("Cadastro", "Identificação", "Código original", "codigo_original", C("Código original", help="Código do fabricante.")),
    ("Cadastro", "Identificação", "Código do fornecedor", "codigo_fornecedor", C("Código do fornecedor")),
    ("Cadastro", "Identificação", "Referência do fornecedor", "referencia_fornecedor", C("Referência do fornecedor")),
    ("Cadastro", "Fiscal", "NCM", "ncm_id", lookup("fiscal.ncm", "NCM")),
    ("Cadastro", "Fiscal", "CEST", "cest_id", lookup("fiscal.cest", "CEST")),
    ("Cadastro", "Fiscal", "Grupo de tributação", "grupo_tributacao_id",
     lookup("fiscal.grupo_tributacao", "Grupo de tributação", domain=[{"ou": [["uf", "vazio", None], ["uf", "=", "$uf_empresa"]]},
         {"ou": [["regime", "vazio", None], ["regime", "=", "$regime_grupo"]]}])),
    ("Cadastro", "Embalagem", "Grade", "grade", C("Grade", help="Ex.: P/M/G, 38 a 44.")),
    ("Cadastro", "Embalagem", "Unidade", "uom", None),
    ("Cadastro", "Embalagem", "Embalagem", "embalagem", C("Embalagem", help="Ex.: CX, FD, PCT.")),
    ("Cadastro", "Embalagem", "Quantidade por embalagem", "quantidade_embalagem", Q("Quantidade por embalagem")),
    ("Cadastro", "Embalagem", "Peso líquido", "peso_liquido", Q("Peso líquido (kg)")),
    ("Cadastro", "Embalagem", "Peso bruto", "peso_bruto", Q("Peso bruto (kg)")),
    ("Cadastro", "Classificação", "Fabricante", "fabricante_id", lookup("catalogo.fabricante", "Fabricante")),
    ("Cadastro", "Classificação", "Marca", "marca_id", lookup("catalogo.marca", "Marca")),
    ("Cadastro", "Classificação", "Linha", "linha_id", lookup("catalogo.linha", "Linha")),
    ("Cadastro", "Classificação", "Sublinha", "sublinha_id", lookup("catalogo.sublinha", "Sublinha")),
    ("Cadastro", "Outros dados", "Cor", "cor", C("Cor")),
    ("Cadastro", "Outros dados", "Localização", "localizacao", C("Localização", help="Onde fica na loja ou no estoque.")),
    ("Cadastro", "Fiscal", "Tipo de produto", "tipo_produto", lookup(
        "catalogo.tipo_produto", "Tipo de produto",
        help="Cadastro em Catálogo › Tabelas › Tipos de produto. As contas desse tipo entram na fatura.")),
    ("Cadastro", "Outros dados", "Classe de desconto", "classe_desconto", C("Classe de desconto")),
    ("Cadastro", "Outros dados", "Classe de comissão", "classe_comissao", C("Classe de comissão")),
    ("Cadastro", "Classificação", "Categoria", "categoria_id", lookup(
        "catalogo.categoria", "Categoria", help="Organiza o catálogo e o cardápio do restaurante. Cadastro em Catálogo › Tabelas › Categorias, com foto.")),
    ("Cadastro", "Observação", "Observação", "observacao", F.Text("Observação")),
    # --------------------------------------------------------- FORMAÇÃO DE PREÇO
    ("Formação de Preço", "Custos", "Valor de compra", "valor_compra", M("Valor de compra")),
    ("Formação de Preço", "Custos", "Compra média", "custo_medio_compra", M("Compra média")),
    ("Formação de Preço", "Custos", "Compra anterior", "valor_compra_anterior", M("Compra anterior")),
    ("Formação de Preço", "Custos", "IPI de compra", "ipi_compra_percentual", P("IPI de compra (%)")),
    ("Formação de Preço", "Custos", "Custo fixo", "custo_fixo_percentual", P("Custo fixo (%)")),
    ("Formação de Preço", "Custos", "Custo variável", "custo_variavel_percentual", P("Custo variável (%)")),
    ("Formação de Preço", "Custos", "Frete", "frete_percentual", P("Frete (%)")),
    ("Formação de Preço", "Custos", "Comissão de varejo", "comissao_varejo_percentual", P("Comissão de varejo (%)")),
    ("Formação de Preço", "Custos", "Comissão de atacado", "comissao_atacado_percentual", P("Comissão de atacado (%)")),
    ("Formação de Preço", "Custos", "Comissão geral", "comissao_geral_percentual", P("Comissão geral (%)")),
    ("Formação de Preço", "Custos", "ICMS de compra", "icms_compra_percentual", P("ICMS de compra (%)")),
    ("Formação de Preço", "Custos", "ICMS de venda", "icms_venda_percentual", P("ICMS de venda (%)")),
    ("Formação de Preço", "Custos", "FECOEP", "fecoep_percentual", P("FECOEP (%)")),
    ("Formação de Preço", "Custos", "ICMS ST unitário de compra", "icms_st_compra_valor", V4("ICMS ST unitário de compra")),
    ("Formação de Preço", "Custos", "Custo de varejo", "custo_varejo",
     M("Custo de varejo", compute=_custo("varejo"), depends=CUSTO_DEPENDS, store=True,
       help="Valor de compra + percentuais de custo + ICMS ST.")),
    ("Formação de Preço", "Custos", "Custo de atacado", "custo_atacado",
     M("Custo de atacado", compute=_custo("atacado"), depends=CUSTO_DEPENDS, store=True,
       help="Igual ao de varejo, com a comissão de atacado.")),
    ("Formação de Preço", "Preços", "Preço de varejo", "preco_base", None),
    ("Formação de Preço", "Preços", "Preço de atacado", "preco_atacado", M("Preço de atacado")),
    ("Formação de Preço", "Preços", "Preço a prazo", "preco_prazo", M("Preço a prazo")),
    ("Formação de Preço", "Preços", "Preço de caixa", "preco_caixa", M("Preço de caixa", help="Por caixa/embalagem fechada.")),
    ("Formação de Preço", "Preços", "Preço de revendedor", "preco_revendedor", M("Preço de revendedor")),
    ("Formação de Preço", "Preços", "Margem de varejo", "margem_varejo", P("Margem de varejo (%)")),
    ("Formação de Preço", "Preços", "Margem de atacado", "margem_atacado", P("Margem de atacado (%)")),
    ("Formação de Preço", "Preços", "Margem de revenda", "margem_revenda", P("Margem de revenda (%)")),
    ("Formação de Preço", "Preços", "Percentual de atacado", "percentual_atacado",
     P("Desconto do atacado (%)", help="Preenchido, o preço de atacado = varejo menos este percentual.")),
    ("Formação de Preço", "Preços", "Quantidade mínima de atacado", "quantidade_minima_atacado",
     Q("Quantidade mínima de atacado")),
    ("Formação de Preço", "Preços", "Desconto à vista", "desconto_avista_percentual", P("Desconto à vista (%)")),
    ("Formação de Preço", "Preços extras", "Preço de varejo extra 1", "preco_varejo_extra_1", M("Varejo extra 1")),
    ("Formação de Preço", "Preços extras", "Preço de varejo extra 2", "preco_varejo_extra_2", M("Varejo extra 2")),
    ("Formação de Preço", "Preços extras", "Preço de atacado extra 1", "preco_atacado_extra_1", M("Atacado extra 1")),
    ("Formação de Preço", "Preços extras", "Preço de atacado extra 2", "preco_atacado_extra_2", M("Atacado extra 2")),
    ("Formação de Preço", "Promoção", "Em promoção", "em_promocao", B("Em promoção")),
    ("Formação de Preço", "Promoção", "Valor da promoção", "preco_promocao", M("Preço promocional")),
    ("Formação de Preço", "Promoção", "Percentual da promoção", "percentual_promocao", P("Desconto da promoção (%)")),
    ("Formação de Preço", "Promoção", "Data inicial", "promocao_inicio", F.Date("Começa em")),
    ("Formação de Preço", "Promoção", "Data final", "promocao_fim", F.Date("Termina em")),
    # ------------------------------------------------------- TRIBUTAÇÃO DE SAÍDA
    ("Tributação de Saída", "ICMS", "Origem", "origem_mercadoria", S(T.ORIGEM, "Origem da mercadoria", default="0")),
    ("Tributação de Saída", "ICMS", "CST/CSOSN", "icms_cst_csosn", S(T.CST_CSOSN, "CST / CSOSN do ICMS")),
    ("Tributação de Saída", "ICMS", "Classificação fiscal", "classificacao_fiscal", C("Classificação fiscal")),
    ("Tributação de Saída", "ICMS", "Alíquota", "icms_aliquota", C("Alíquota de ICMS", help="Um percentual (19, 19,5, 20…) ou a sigla FF (substituição tributária), II (isento) ou NN (não tributado).")),
    ("Tributação de Saída", "ICMS", "Alíquota de crédito", "icms_aliquota_credito",
     P("Alíquota de crédito (%)", help="Crédito de ICMS informado ao cliente do Simples Nacional.")),
    ("Tributação de Saída", "ICMS", "FECOEP", "icms_fecoep_percentual", P("FECOEP na venda (%)")),
    ("Tributação de Saída", "ICMS", "Redução da base de cálculo", "icms_reducao_base_percentual",
     P("Redução da base do ICMS (%)",
       help="Percentual que sai da base de cálculo (CST 20). A NF-e leva pRedBC e a base reduzida, e o ICMS sai sobre ela. "
            "Só vale em operação interna e para empresa do regime normal: no Simples Nacional o CSOSN fica 102, sem redução.")),
    ("Tributação de Saída", "ICMS", "Fundamento da redução", "icms_reducao_base_fundamento",
     C("Fundamento da redução", help="Norma, anexo e item de onde vem a redução (ex.: RICMS/RO, Anexo II, Parte 2, item 08).")),
    ("Tributação de Saída", "ICMS", "Condição da redução", "icms_reducao_base_condicao",
     F.Text("Condição da redução", help="O que a lei exige para a redução valer e o sistema não confere (destinação, "
                                        "origem, espécie…). Quem emite confere antes de vender.")),
    ("Tributação de Saída", "ICMS", "Código do selo", "codigo_selo", C("Código do selo de controle")),
    ("Tributação de Saída", "ICMS", "Enquadramento de IPI", "ipi_enquadramento", C("Enquadramento do IPI")),
    ("Tributação de Saída", "Redução por UF", "Grade de redução por UF (UF, redução ICMS, redução ST, "
     "consumidor/contribuinte/produtor rural)", "reducoes_uf_ids",
     grid("catalogo.produto_reducao_uf", "Redução por UF")),
    ("Tributação de Saída", "ICMS próprio/ST", "Modalidade ICMS", "icms_modalidade_bc",
     S(T.MODALIDADE_BC, "Base de cálculo do ICMS")),
    ("Tributação de Saída", "ICMS próprio/ST", "Modalidade ST", "icms_st_modalidade_bc",
     S(T.MODALIDADE_BC_ST, "Base de cálculo da ST")),
    ("Tributação de Saída", "ICMS próprio/ST", "MVA", "icms_st_mva_percentual", P("MVA (%)")),
    ("Tributação de Saída", "ICMS próprio/ST", "Alíquota ST", "icms_st_aliquota", P("Alíquota da ST (%)")),
    ("Tributação de Saída", "Monofásico/combustível", "Ad rem retido", "combustivel_ad_rem_icms_retido",
     V4("ICMS ad rem retido (R$ por unidade)")),
    ("Tributação de Saída", "Monofásico/combustível", "% biodiesel", "biodiesel_percentual", P("Biodiesel na mistura (%)")),
    ("Tributação de Saída", "Monofásico/combustível", "Grade origem do combustível (indicador, UF, percentual)",
     "origens_combustivel_ids", grid("catalogo.produto_origem_combustivel", "Origem do combustível")),
    ("Tributação de Saída", "Desoneração", "Motivo", "desoneracao_motivo",
     S(T.MOTIVO_DESONERACAO, "Motivo da desoneração")),
    ("Tributação de Saída", "Desoneração", "Alíquota", "desoneracao_aliquota", P("Alíquota desonerada (%)")),
    ("Tributação de Saída", "Desoneração", "Deduz ICMS desonerado", "deduz_icms_desonerado",
     B("Deduzir o ICMS desonerado do valor do item")),
    ("Tributação de Saída", "IBPT", "Nacional", "ibpt_aliquota_nacional", P("IBPT nacional (%)")),
    ("Tributação de Saída", "IBPT", "Importada", "ibpt_aliquota_importada", P("IBPT importado (%)")),
    ("Tributação de Saída", "Reforma tributária", "CST IBS/CBS", "ibs_cbs_cst",
     _reforma("ibs_cbs_cst", "CST do IBS/CBS", lambda s, **kw: F.Selection(T.CST_IBS_CBS, s, **kw))),
    ("Tributação de Saída", "Reforma tributária", "Classe tributária", "ibs_cbs_classe_tributaria",
     _reforma("ibs_cbs_classe_tributaria", "Classificação tributária (cClassTrib)", C)),
    ("Tributação de Saída", "Reforma tributária", "% CBS", "cbs_percentual", _reforma("cbs_percentual", "CBS (%)")),
    ("Tributação de Saída", "Reforma tributária", "Redução CBS", "cbs_reducao_percentual",
     _reforma("cbs_reducao_percentual", "Redução da CBS (%)")),
    ("Tributação de Saída", "Reforma tributária", "Redução IBS UF", "ibs_uf_reducao_percentual",
     _reforma("ibs_uf_reducao_percentual", "Redução do IBS estadual (%)")),
    ("Tributação de Saída", "Reforma tributária", "Redução IBS município", "ibs_municipio_reducao_percentual",
     _reforma("ibs_municipio_reducao_percentual", "Redução do IBS municipal (%)")),
    ("Tributação de Saída", "Reforma tributária", "CST IS", "imposto_seletivo_cst",
     C("CST do Imposto Seletivo", help="3 números. Só para itens com Imposto Seletivo.")),
    ("Tributação de Saída", "Reforma tributária", "Classe IS", "imposto_seletivo_classe_tributaria",
     C("Classificação do Imposto Seletivo")),
    ("Tributação de Saída", "Reforma tributária", "Usar tributação padrão", "usar_tributacao_padrao",
     B("Usar o grupo de tributação padrão", help="Ligado, o produto sempre usa o grupo marcado como padrão.")),
    # ------------------------------------------------------------ PIS/COFINS/IPI
    ("PIS/COFINS/IPI", "Saída", "CST PIS", "pis_cst_saida", S(T.CST_PIS_COFINS_SAIDA, "CST do PIS")),
    ("PIS/COFINS/IPI", "Saída", "CST COFINS", "cofins_cst_saida", S(T.CST_PIS_COFINS_SAIDA, "CST da COFINS")),
    ("PIS/COFINS/IPI", "Saída", "% PIS", "pis_percentual_saida", P("PIS (%)")),
    ("PIS/COFINS/IPI", "Saída", "% COFINS", "cofins_percentual_saida", P("COFINS (%)")),
    ("PIS/COFINS/IPI", "Saída", "CST IPI", "ipi_cst_saida", S(T.CST_IPI_SAIDA, "CST do IPI")),
    ("PIS/COFINS/IPI", "Saída", "Tipo alíquota IPI", "ipi_tipo_aliquota_saida",
     S(T.TIPO_ALIQUOTA_IPI, "Tipo de alíquota do IPI")),
    ("PIS/COFINS/IPI", "Saída", "CFOP", "cfop_saida", C("CFOP de venda", help="4 números. Ex.: 5102.")),
    ("PIS/COFINS/IPI", "Saída", "Natureza da receita", "natureza_receita",
     C("Natureza da receita", help="3 números, para PIS/COFINS sem cobrança.")),
    ("PIS/COFINS/IPI", "Entrada", "CST PIS", "pis_cst_entrada", S(T.CST_PIS_COFINS_ENTRADA, "CST do PIS")),
    ("PIS/COFINS/IPI", "Entrada", "CST COFINS", "cofins_cst_entrada", S(T.CST_PIS_COFINS_ENTRADA, "CST da COFINS")),
    ("PIS/COFINS/IPI", "Entrada", "% PIS", "pis_percentual_entrada", P("PIS (%)")),
    ("PIS/COFINS/IPI", "Entrada", "% COFINS", "cofins_percentual_entrada", P("COFINS (%)")),
    ("PIS/COFINS/IPI", "Entrada", "CST IPI", "ipi_cst_entrada", S(T.CST_IPI_ENTRADA, "CST do IPI")),
    ("PIS/COFINS/IPI", "Entrada", "Tipo alíquota IPI", "ipi_tipo_aliquota_entrada",
     S(T.TIPO_ALIQUOTA_IPI, "Tipo de alíquota do IPI")),
    ("PIS/COFINS/IPI", "Entrada", "% IPI", "ipi_percentual_entrada", P("IPI (%)")),
    ("PIS/COFINS/IPI", "Entrada", "CFOP", "cfop_entrada", C("CFOP de compra", help="4 números. Ex.: 1102.")),
    # -------------------------------------------------------------------- OUTROS
    ("Outros", "Estoque/prazo", "Estoque máximo", "estoque_maximo", Q("Estoque máximo")),
    ("Outros", "Estoque/prazo", "Estoque mínimo", "estoque_minimo", Q("Estoque mínimo")),
    ("Outros", "Estoque/prazo", "Dias de venda", "dias_venda", F.Integer("Dias de venda")),
    ("Outros", "Estoque/prazo", "Dias de reposição", "dias_reposicao", F.Integer("Dias de reposição")),
    ("Outros", "Estoque/prazo", "Dias do período", "dias_periodo", F.Integer("Dias do período")),
    ("Outros", "Estoque/prazo", "Saídas do período", "saidas_periodo", Q("Saídas no período")),
    ("Outros", "Estoque/prazo", "Dias de vencimento na balança", "dias_validade_balanca",
     F.Integer("Validade na etiqueta da balança (dias)")),
    ("Outros", "Estoque/prazo", "Data da última compra", "ultima_compra_data", F.Date("Última compra em")),
    ("Outros", "Estoque/prazo", "Quantidade da última compra", "ultima_compra_quantidade",
     Q("Quantidade da última compra")),
    ("Outros", "Estoque/prazo", "Desconto máximo", "desconto_maximo_percentual", P("Desconto máximo (%)")),
    ("Outros", "Estoque/prazo", "Registro Anvisa", "registro_anvisa", C("Registro na Anvisa")),
    ("Outros", "ANP/GLP", "Descrição ANP", "anp_descricao", C("Descrição ANP")),
    ("Outros", "ANP/GLP", "% GLP", "glp_percentual", P("GLP derivado de petróleo (%)")),
    ("Outros", "ANP/GLP", "% gás nacional", "gas_natural_nacional_percentual", P("Gás natural nacional (%)")),
    ("Outros", "ANP/GLP", "% gás importado", "gas_natural_importado_percentual", P("Gás natural importado (%)")),
    ("Outros", "ANP/GLP", "Valor por kg", "glp_valor_kg", V4("Valor por kg")),
    ("Outros", "Espécies de pagamento", "Grade de espécies de pagamento", "especies_pagamento_ids",
     grid("catalogo.produto_especie_pagamento", "Formas de pagamento aceitas")),
    # ------------------------------------------------------------------- OPÇÕES
    ("Opções Sim/Não", "Situação", "Inativo", "inativo", B("Inativo", help="Some do caixa e das buscas de venda.")),
    ("Opções Sim/Não", "Situação", "Data em que ficou inativo", "inativo_desde",
     F.Datetime("Inativo desde", readonly=True)),
    ("Opções Sim/Não", "Controles", "Controla validade", "controla_validade", B("Controla validade")),
    ("Opções Sim/Não", "Controles", "Controla lote", "controla_lote",
     B("Controla lote", help="Medicamento ou vacina: a entrada exige lote e validade, e a saída usa o lote que vence primeiro.")),
    ("Opções Sim/Não", "Controles", "Controla série", "controla_serie", B("Controla número de série")),
    ("Opções Sim/Não", "Venda", "Permite alterar descrição na venda", "permite_alterar_descricao",
     B("Permite mudar a descrição na venda")),
    ("Opções Sim/Não", "Tipo", "Mão de obra", "mao_de_obra", B("Mão de obra")),
    ("Opções Sim/Não", "Farmácia", "Controlado", "controlado", B("Controlado")),
    ("Opções Sim/Não", "Tipo", "Combustível", "combustivel", B("Combustível")),
    ("Opções Sim/Não", "Farmácia", "Antibiótico", "antibiotico", B("Antibiótico")),
    ("Opções Sim/Não", "Farmácia", "Farmácia Popular", "farmacia_popular", B("Farmácia Popular")),
    ("Opções Sim/Não", "Tipo", "De terceiros", "de_terceiros", B("De terceiros")),
    ("Opções Sim/Não", "Balança", "Balança", "balanca", B("Vai para a balança")),
    ("Opções Sim/Não", "Balança", "Balança checkout", "balanca_checkout", B("Balança no caixa")),
    ("Opções Sim/Não", "Balança", "Balança por peso", "balanca_por_peso", B("Vendido por peso")),
    ("Opções Sim/Não", "Balança", "Fracionado", "fracionado", B("Fracionado")),
    ("Opções Sim/Não", "Tipo", "Diversos", "diversos", B("Diversos")),
    ("Opções Sim/Não", "Comissão", "Não gera comissão", "nao_gera_comissao", B("Não gera comissão")),
    ("Opções Sim/Não", "Comissão", "Não gera comissão na promoção", "nao_gera_comissao_promocao",
     B("Não gera comissão na promoção")),
    ("Opções Sim/Não", "Comissão", "Não gera comissão na Farmácia Popular", "nao_gera_comissao_farmacia_popular",
     B("Não gera comissão na Farmácia Popular")),
    ("Opções Sim/Não", "Comissão", "Usa comissão variável", "usa_comissao_variavel", B("Usa comissão variável")),
    ("Opções Sim/Não", "Comissão", "Usa comissão do produto", "usa_comissao_produto", B("Usa a comissão do produto")),
    ("Opções Sim/Não", "Venda", "Não valida estoque", "nao_valida_estoque", B("Vende mesmo sem estoque")),
    ("Opções Sim/Não", "Venda", "Não valida GTIN", "nao_valida_gtin", B("Não confere o código de barras (GTIN)")),
    ("Opções Sim/Não", "Venda", "Não permite desconto", "nao_permite_desconto", B("Não permite desconto")),
    ("Opções Sim/Não", "Caixa (PAF)", "IPPT", "ippt", S(T.IPPT, "Produção (IPPT)")),
    ("Opções Sim/Não", "Caixa (PAF)", "IAT", "iat", S(T.IAT, "Arredondamento ou truncamento (IAT)")),
    ("Opções Sim/Não", "Farmácia", "Código da guia da farmácia", "codigo_guia_farmacia", C("Código da guia da farmácia")),
    ("Opções Sim/Não", "Controles", "Agrotóxico", "agrotoxico", B("Agrotóxico")),
    ("Opções Sim/Não", "Caixa (PAF)", "Situação ABC", "situacao_abc", S(T.ABC, "Curva ABC")),
    ("Opções Sim/Não", "Controles", "Quantidade de produção", "quantidade_producao", Q("Quantidade por produção")),
    ("Opções Sim/Não", "Controles", "Não desconta na OS", "nao_desconta_ordem_servico",
     B("Não baixa estoque na ordem de serviço")),
    ("Opções Sim/Não", "Venda", "Código de barras para abatimento na nota", "codigo_barras_abatimento",
     C("Código de barras do abatimento na nota")),
    # ------------------------------------------------------------------- GRADES
    ("Grades do Produto", "Semelhantes", "Semelhantes (código de barras, descrição, quantidade, valor unitário, "
     "principal)", "semelhantes_ids", grid("catalogo.produto_semelhante", "Produtos semelhantes")),
    ("Grades do Produto", "Replicação de preço por filial", "Replicação de preço por filial (% e valor de varejo "
     "e de atacado)", "precos_filial_ids", grid("catalogo.produto_preco_filial", "Preço por filial")),
    ("Grades do Produto", "Referência de fornecedor", "Referência de fornecedor (aberta por botão)",
     "referencias_fornecedor_ids", grid("catalogo.produto_referencia_fornecedor", "Referências de fornecedor")),
    # ---------------------------------------------------------- SOMENTE LEITURA
    ("Somente Leitura", "Registro", "Data de cadastro", "local_created_at", None),
    ("Somente Leitura", "Registro", "Firma", "empresa_cadastro_id",
     F.Many2one("core.company", "Empresa que cadastrou", readonly=True)),
    ("Somente Leitura", "Registro", "Data da última alteração", "local_updated_at", None),
    ("Somente Leitura", "Registro", "Data da última alteração de preço", "preco_alterado_em",
     F.Datetime("Último preço alterado em", readonly=True)),
    ("Somente Leitura", "Estoque", "Estoque atual", "estoque_atual", Q("Estoque atual", readonly=True)),
    ("Somente Leitura", "Replicação", "Marca de enviado na replicação", "enviado_replicacao",
     F.Boolean("Enviado na replicação", compute=lambda rec: rec._records[0].get("sync_status") == "synced",
               depends=("sync_status",))),
    ("Somente Leitura", "Estoque", "Data da última importação de estoque", "estoque_importado_em",
     F.Datetime("Estoque importado em", readonly=True)),
]

PRICE_FIELDS = ("preco_base", "preco_atacado", "preco_prazo", "preco_caixa", "preco_revendedor",
                "preco_varejo_extra_1", "preco_varejo_extra_2", "preco_atacado_extra_1", "preco_atacado_extra_2",
                "preco_promocao")


# Campos de tributação que o grupo de tributação também tem: ao escolher o grupo no produto (ou ao escolher
# NCM/CEST que apontam para um grupo), o produto recebe estes valores; ao gravar o grupo, os produtos dele
# são atualizados. (Os da reforma tributária já vêm do grupo por campo calculado.)
GRUPO_ENTRADA = ("cfop_entrada", "pis_cst_entrada", "cofins_cst_entrada", "pis_percentual_entrada",
                 "cofins_percentual_entrada", "ipi_cst_entrada", "ipi_tipo_aliquota_entrada", "ipi_percentual_entrada")
GRUPO_SAIDA = ("origem_mercadoria", "cfop_saida", "pis_cst_saida", "cofins_cst_saida", "pis_percentual_saida",
               "cofins_percentual_saida", "ipi_cst_saida", "ipi_tipo_aliquota_saida", "icms_aliquota", "icms_cst_csosn",
               "classificacao_fiscal", "icms_aliquota_credito", "icms_fecoep_percentual")
GRUPO_ADICIONAL = ("icms_modalidade_bc", "icms_st_modalidade_bc", "icms_st_mva_percentual", "icms_st_aliquota",
                   "icms_reducao_base_percentual", "icms_reducao_base_fundamento", "icms_reducao_base_condicao")
REDUCAO_BASE = ("icms_reducao_base_percentual", "icms_reducao_base_fundamento", "icms_reducao_base_condicao")
GRUPO_COPIA = GRUPO_ENTRADA + GRUPO_SAIDA + GRUPO_ADICIONAL

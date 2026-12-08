"""Lista de conferência do Cadastro de Cliente: cada item da especificação → campo.

Fonte única dos campos acrescentados a ``core.parceiro``. Cada linha:

(item como está na especificação, nome do campo, definição ou ``None`` se o campo
já existia, aba na pessoa física ou ``None``, aba na pessoa jurídica ou ``None``).

``Cabeçalho`` fica fora do notebook. Nomes descrevem o dado; nenhum nome físico
do banco antigo entra aqui.
"""

from __future__ import annotations

from ...orm import fields as F
from . import tabelas as T


DEPRECIADO = "Depreciado: a conta bancária fica na grade Contas bancárias da ficha."


def P(s, **kw):
    return F.Numeric(s, digits=(9, 4), **kw)


def M(s, **kw):
    return F.Monetary(s, **kw)


def B(s, **kw):
    kw.setdefault("default", False)
    return F.Boolean(s, **kw)


def C(s, **kw):
    return F.Char(s, **kw)


def S(sel, s, **kw):
    return F.Selection(sel, s, **kw)


def lookup(model, s, **kw):
    return F.Many2one(model, s, check_company=True, **kw)


def grid(model, s):
    return F.One2many(model, "pessoa_id", s, editable=True)


UF = lambda s: S(T.UFS, s)  # noqa: E731

# Listas novas: ativo e com a marca. Funcionário entra junto porque consultas antigas ainda leem esse texto.
DOMINIO_VENDEDOR = [["ativo", "=", True], ["eh_funcionario", "=", True], ["eh_vendedor", "=", True]]
DOMINIO_COMPRADOR = [["ativo", "=", True], ["eh_funcionario", "=", True], ["eh_comprador", "=", True]]
DOMINIO_COBRADOR = [["ativo", "=", True], ["eh_funcionario", "=", True], ["cobrador", "=", True]]
DOMINIO_REPRESENTANTE = [["eh_representante", "=", True]]
DOMINIO_TRANSPORTE = [["eh_transporte", "=", True]]

# (item, campo, definição, aba pessoa física, aba pessoa jurídica)
CAMPOS: list[tuple] = [
    ("Código", "codigo", F.Integer("Código", generated=True, help="Número gerado pelo sistema. A consulta na venda busca por ele."),
     "Cabeçalho", "Cabeçalho"),
    ("Nome", "nome", None, "Cabeçalho", None),
    ("Razão social", "razao_social", C("Razão social"), None, "Cabeçalho"),
    # ---------------------------------------------------------------- pessoa física · Cliente
    ("Apelido", "apelido", C("Apelido"), "Cliente", None),
    ("CPF", "cpf", C("CPF", help="11 números, sem pontos."), "Cliente", None),
    ("RG", "rg", C("RG"), "Cliente", None),
    ("Órgão expedidor", "orgao_expedidor", C("Órgão expedidor"), "Cliente", None),
    ("UF do documento", "uf_documento", UF("UF do documento"), "Cliente", None),
    ("Data de expedição", "data_expedicao", F.Date("Data de expedição"), "Cliente", None),
    ("Inscrição estadual", "inscricao_estadual", C("Inscrição estadual"), "Cliente", "Cadastro"),
    ("Sexo", "sexo", S(T.SEXO, "Sexo"), "Cliente", None),
    ("Estado civil", "estado_civil", S(T.ESTADO_CIVIL, "Estado civil"), "Cliente", None),
    ("Nascimento", "nascimento", F.Date("Nascimento"), "Cliente", None),
    ("Local de nascimento", "local_nascimento", C("Local de nascimento"), "Cliente", None),
    ("UF de nascimento", "uf_nascimento", UF("UF de nascimento"), "Cliente", None),
    ("Pai", "pai", C("Pai"), "Cliente", None),
    ("Mãe", "mae", C("Mãe"), "Cliente", None),
    ("Telefone", "telefone", None, "Cliente", "Cadastro"),
    ("Segundo telefone", "telefone_2", C("Segundo telefone"), "Cliente", "Cadastro"),
    ("E-mail", "email", None, "Cliente", "Cadastro"),
    ("CEP", "cep", C("CEP"), "Cliente", "Cadastro"),
    ("Logradouro", "logradouro", C("Logradouro"), "Cliente", "Cadastro"),
    ("Número", "numero", C("Número"), "Cliente", "Cadastro"),
    ("Bairro", "bairro", C("Bairro"), "Cliente", "Cadastro"),
    ("Cidade", "cidade", C("Cidade"), None, None),
    ("Cidade", "cidade_id", lookup("clientes.cidade", "Cidade"), "Cliente", "Cadastro"),
    ("Estado", "estado", UF("Estado"), "Cliente", "Cadastro"),
    ("Endereço anterior", "endereco_anterior", C("Endereço anterior"), "Cliente", None),
    ("Data de cadastro", "local_created_at", None, "Cliente", "Cadastro"),
    ("Cadastro vence", "cadastro_vence", B("O cadastro vence"), "Cliente", None),
    ("Data de vencimento", "data_vencimento_cadastro", F.Date("Data de vencimento"), "Cliente", None),
    ("Vendedor", "vendedor_id", lookup("core.parceiro", "Vendedor", domain=DOMINIO_VENDEDOR), "Cliente", "Cadastro"),
    ("Classe fiscal", "classe_fiscal_id", lookup("clientes.classe_fiscal", "Classe fiscal"), "Cliente", "Cadastro"),
    ("Classe de cliente", "classe_cliente_id", lookup("clientes.classe", "Classe de cliente"), "Cliente", "Cadastro"),
    ("Grupo de cliente", "grupo_cliente_id", lookup("clientes.grupo", "Grupo de cliente"), "Cliente", "Cadastro"),
    ("Documento padrão", "documento_padrao", C("Documento padrão"), "Cliente", "Cadastro"),
    ("Observação", "observacao", F.Text("Observação"), "Cliente", "Cadastro"),
    # ---------------------------------------------------------------- Tipo
    ("Cliente", "eh_cliente", B("Cliente", default=True), "Tipo", None),
    ("Funcionário", "eh_funcionario", B(
        "Funcionário", help="Só na pessoa física. Vendedor e cobrador só entram na lista se também tiverem esta marca."),
     "Tipo", None),
    ("Fornecedor", "eh_fornecedor", B("Fornecedor"), "Tipo", None),
    ("Transporte", "eh_transporte", B("Transporte"), "Tipo", None),
    ("Representante", "eh_representante", B("Representante"), "Tipo", None),
    ("Vendedor", "eh_vendedor", B("Vendedor", help="A pessoa vende. A lista de vendedores pede esta marca, a de funcionário e o cadastro ativo."),
     "Trabalho", None),
    ("Comprador", "eh_comprador", B("Comprador", help="A pessoa compra. A lista de compradores (responsável da entrada de NF-e, comprador do pedido de compra) pede esta marca, a de funcionário e o cadastro ativo."),
     "Trabalho", None),
    ("Cobrador", "cobrador", B("Cobrador"), "Trabalho", None),
    ("Técnico", "tecnico", B("Técnico"), "Trabalho", None),
    ("Comissionado", "comissionado", B("Comissionado"), "Trabalho", None),
    ("Trabalha para a empresa", "trabalha_para_empresa", B("Trabalha para a empresa"), "Trabalho", "Cadastro"),
    ("Ativo", "ativo", B("Ativo", default=True), "Trabalho", None),
    ("Enquadramento fiscal", "enquadramento_fiscal", S(
        T.ENQUADRAMENTO, "Enquadramento fiscal",
        help="Contribuinte é quem tem a inscrição estadual conferida, quando a validação está ligada. "
             "Produtor rural só na pessoa física e usa a redução de base do grupo de tributação."),
     "Tipo", "Cadastro"),
    # ---------------------------------------------------------------- Trabalho
    ("Renda extra", "renda_extra", M("Renda extra"), "Trabalho", None),
    ("Local de trabalho", "local_trabalho", C("Local de trabalho"), "Trabalho", None),
    ("Endereço do trabalho", "endereco_trabalho", C("Endereço do trabalho"), "Trabalho", None),
    ("Cargo", "cargo", C("Cargo"), "Trabalho", None),
    ("Salário", "salario", M("Salário"), "Trabalho", None),
    ("Profissão", "profissao", C("Profissão"), "Trabalho", None),
    ("Código de funcionário", "codigo_funcionario", C("Código de funcionário"), "Trabalho", "Cadastro"),
    ("Data de admissão", "data_admissao", F.Date("Data de admissão"), "Trabalho", None),
    ("Comissão extra de venda", "comissao_extra_venda", P("Comissão extra de venda (%)"), "Trabalho", None),
    ("Comissão extra de serviço", "comissao_extra_servico", P("Comissão extra de serviço (%)"), "Trabalho", None),
    ("Expediente", "expediente", C("Expediente", help="Ex.: comercial, 12x36."), "Trabalho", None),
    ("Entrada", "entrada", C("Entrada", help="Ex.: 08:00."), "Trabalho", None),
    ("Saída", "saida", C("Saída", help="Ex.: 18:00."), "Trabalho", None),
    ("Primeiro turno", "primeiro_turno", C("Primeiro turno", help="Ex.: 08:00–12:00."), "Trabalho", None),
    ("Segundo turno", "segundo_turno", C("Segundo turno", help="Ex.: 14:00–18:00."), "Trabalho", None),
    ("Foto", "foto", F.Binary("Foto"), "Trabalho", None),
    ("Classe de pontuação", "classe_pontuacao", C("Classe de pontuação"), "Trabalho", "Cadastro"),
    ("ANTT", "antt", C("ANTT"), "Trabalho", "Cadastro"),
    ("Placa", "placa", C("Placa"), "Trabalho", "Cadastro"),
    ("Usuário", "usuario", C("Usuário"), "Trabalho", None),
    ("Cota", "cota", C("Cota"), "Trabalho", None),
    ("Identificador do posto", "identificador_posto", C("Identificador do posto"), "Trabalho", None),
    ("Meta de comissão", "meta_comissao", P("Meta de comissão (%)"), "Trabalho", None),
    # ---------------------------------------------------------------- Cônjuge
    ("Nome do cônjuge", "conjuge_nome", C("Nome do cônjuge"), "Cônjuge", None),
    ("CPF do cônjuge", "conjuge_cpf", C("CPF do cônjuge"), "Cônjuge", None),
    ("RG do cônjuge", "conjuge_rg", C("RG do cônjuge"), "Cônjuge", None),
    ("Salário do cônjuge", "conjuge_salario", M("Salário do cônjuge"), "Cônjuge", None),
    ("Quantidade de filhos", "quantidade_filhos", F.Integer("Quantidade de filhos"), "Cônjuge", None),
    # ---------------------------------------------------------------- Referências
    ("Referências comerciais", "referencias_comerciais_ids", grid("clientes.referencia_comercial", "Referências comerciais"),
     "Referências", None),
    ("Pessoas autorizadas", "pessoas_autorizadas_ids", grid("clientes.pessoa_autorizada", "Pessoas autorizadas"),
     "Referências", None),
    ("Referências pessoais", "referencias_pessoais_ids", grid("clientes.referencia_pessoal", "Referências pessoais"),
     "Referências", None),
    # ---------------------------------------------------------------- Movimento / Outros dados
    ("Conta de recebimento", "conta_recebimento_id", lookup(
        "fin.conta", "Conta de recebimento",
        domain=[["codigo", "contém", "1.1.02.001."], ["tipo", "=", "asset_receivable"]],
        help="Só contas de cliente desta empresa, no grupo Clientes a receber."), "Movimento", "Cadastro"),
    ("Conta de pagamento", "conta_pagamento_id", lookup(
        "fin.conta", "Conta de pagamento",
        domain=[["codigo", "contém", "2.1.01.001."], ["tipo", "=", "liability_payable"]],
        help="Só contas de fornecedor desta empresa, no grupo Fornecedores."), "Movimento", "Cadastro"),
    ("Crédito autorizado", "credito_autorizado", B("Crédito autorizado"), "Movimento", "Cadastro"),
    ("Limite de crédito", "limite_credito", M("Limite de crédito"), "Movimento", "Cadastro"),
    ("Usa requisição", "usa_requisicao", B("Usa requisição"), "Movimento", "Cadastro"),
    ("Dia de pagamento", "dia_pagamento", F.Integer("Dia de pagamento"), "Movimento", "Cadastro"),
    ("Casa própria", "casa_propria", B("Casa própria"), "Movimento", None),
    ("Tipo da casa", "tipo_casa", C("Tipo da casa"), "Movimento", None),
    ("Valor do aluguel", "valor_aluguel", M("Valor do aluguel"), "Movimento", None),
    ("Possui veículo", "possui_veiculo", B("Possui veículo"), "Movimento", None),
    ("Marca do veículo", "veiculo_marca", C("Marca do veículo"), "Movimento", None),
    ("Modelo do veículo", "veiculo_modelo", C("Modelo do veículo"), "Movimento", None),
    ("Cartão de crédito", "cartao_credito", C("Cartão de crédito"), "Movimento", None),
    ("Bandeira", "cartao_bandeira", C("Bandeira"), "Movimento", None),
    ("Código de barras do cartão", "cartao_codigo_barras", C("Código de barras do cartão"), "Movimento", None),
    ("Administradora", "administradora", C("Administradora"), "Movimento", "Outros dados"),
    ("Dia de vencimento", "dia_vencimento", F.Integer("Dia de vencimento"), "Movimento", "Cadastro"),
    ("Senha para venda a prazo", "senha_venda_prazo", C("Senha para venda a prazo"), "Movimento", "Cadastro"),
    ("Acréscimo da forma de pagamento", "acrescimo_forma_pagamento_percentual", P("Acréscimo da forma de pagamento (%)"),
     "Movimento", "Outros dados"),
    ("Acréscimo a prazo no PDV", "acrescimo_prazo_pdv_percentual", P("Acréscimo a prazo no PDV (%)"),
     "Movimento", "Outros dados"),
    ("Documento padrão do PDV", "documento_padrao_pdv", C("Documento padrão do PDV"), "Movimento", "Outros dados"),
    ("Tipo de preço", "tipo_preco", S(T.TIPO_PRECO, "Tipo de preço"), "Movimento", "Outros dados"),
    ("Emissor de cheque", "emissor_cheque", B("Emissor de cheque"), "Movimento", "Outros dados"),
    ("Carência", "carencia_dias", F.Integer("Carência (dias)", help="Dias até bloquear por conta atrasada."),
     "Movimento", "Outros dados"),
    ("Dias para atualizar o cadastro", "dias_atualizar_cadastro", F.Integer("Dias para atualizar o cadastro"),
     "Movimento", "Outros dados"),
    ("Exigir placa na venda", "exigir_placa_venda", B("Exigir placa do veículo na venda"), "Movimento", "Outros dados"),
    ("Solicitar autorização na venda", "solicitar_autorizacao_venda", B("Solicitar autorização na venda"),
     "Movimento", "Outros dados"),
    # Conta bancária solta: DEPRECADA. A ficha usa só a grade "Contas bancárias" (contas_bancarias_ids); a migração
    # 0010_conta_bancaria_na_grade copiou estes valores para a grade. As colunas ficam no banco, fora das telas.
    ("Banco", "banco", C("Banco (depreciado)", help=DEPRECIADO), None, None),
    ("Agência", "agencia", C("Agência (depreciado)", help=DEPRECIADO), None, None),
    ("Conta", "conta", C("Conta (depreciado)", help=DEPRECIADO), None, None),
    ("Dígitos", "digitos", C("Dígitos (depreciado)", help=DEPRECIADO), None, None),
    ("Documento do favorecido", "documento_favorecido", C("CPF ou CNPJ do favorecido (depreciado)", help=DEPRECIADO), None, None),
    ("Favorecido é a própria pessoa", "favorecido_proprio", B("O favorecido é a própria pessoa (depreciado)", help=DEPRECIADO),
     None, None),
    # ---------------------------------------------------------------- Avalista
    ("Nome do avalista", "avalista_nome", C("Nome do avalista"), "Avalista", None),
    ("Pai do avalista", "avalista_pai", C("Pai do avalista"), "Avalista", None),
    ("Mãe do avalista", "avalista_mae", C("Mãe do avalista"), "Avalista", None),
    ("Referências do avalista", "avalista_referencias_ids", grid("clientes.avalista_referencia", "Referências do avalista"),
     "Avalista", None),
    ("Observações do avalista", "avalista_observacao", F.Text("Observações do avalista"), "Avalista", None),
    # ---------------------------------------------------------------- pessoa jurídica
    ("Nome fantasia", "nome_fantasia", C("Nome fantasia"), None, "Cadastro"),
    ("CNPJ", "cnpj", C("CNPJ", help="14 números, sem pontos."), None, "Cadastro"),
    ("Inscrição municipal", "inscricao_municipal", C("Inscrição municipal"), None, "Cadastro"),
    ("SUFRAMA", "suframa", C("SUFRAMA"), None, "Cadastro"),
    ("Fax", "fax", C("Fax"), None, "Cadastro"),
    ("Site", "site", C("Site"), None, "Cadastro"),
    ("Representante 1", "representante_1_id", lookup("core.parceiro", "Representante 1", domain=DOMINIO_REPRESENTANTE), None, "Cadastro"),
    ("Representante 2", "representante_2_id", lookup("core.parceiro", "Representante 2", domain=DOMINIO_REPRESENTANTE), None, "Cadastro"),
    ("Tipo de representação", "tipo_representacao", C("Tipo de representação"), None, "Cadastro"),
    ("Ramo de atividade", "ramo_atividade", C("Ramo de atividade"), None, "Cadastro"),
    ("Regime de tributação especial", "regime_tributacao_especial", C("Regime de tributação especial"), None, "Cadastro"),
    ("Empresa matriz", "empresa_matriz_id", lookup("core.parceiro", "Empresa matriz", help="Outra pessoa jurídica, a matriz deste CNPJ."),
     None, "Cadastro"),
    ("UF da placa", "placa_uf", UF("UF"), "Trabalho", "Cadastro"),
    ("Percentual de comissão", "percentual_comissao", P("Percentual de comissão (%)"), None, "Cadastro"),
    # ---------------------------------------------------------------- ligações (as duas telas)
    ("Propriedade rural", "propriedades_rurais_ids", grid("clientes.propriedade_rural", "Propriedades rurais"), "Ligações", "Ligações"),
    ("Prescrição", "prescricoes_ids", grid("clientes.prescricao", "Prescrições"), "Ligações", "Ligações"),
    ("Senha", "senhas_ids", grid("clientes.pessoa_senha", "Senhas"), "Ligações", "Ligações"),
    ("Observação livre", "observacoes_livres_ids", grid("clientes.observacao_livre", "Observações livres"), "Ligações", "Ligações"),
    ("Envio de e-mail", "emails_ids", grid("clientes.email_envio", "E-mails"), "Ligações", "Ligações"),
    ("Referência com colaborador", "referencias_colaborador_ids",
     grid("clientes.referencia_colaborador", "Referências com colaborador"), "Ligações", "Ligações"),
    ("Conta bancária", "contas_bancarias_ids", grid("clientes.conta_bancaria", "Contas bancárias"), "Ligações", "Ligações"),
    ("Tanque de leite", "tanques_leite_ids", grid("clientes.tanque_leite", "Tanques de leite"), "Ligações", "Ligações"),
]

# Quantas linhas cada grade aceita (a especificação fixa o máximo).
LIMITE_GRADE = {
    "referencias_comerciais_ids": (3, "referências comerciais"),
    "pessoas_autorizadas_ids": (2, "pessoas autorizadas"),
    "referencias_pessoais_ids": (3, "referências pessoais"),
    "avalista_referencias_ids": (2, "referências comerciais do avalista"),
}

PAPEIS = ("eh_cliente", "eh_funcionario", "eh_fornecedor", "eh_transporte", "eh_representante")

"""Catálogo de liberações operacionais da Mooduo, independente da apresentação.

Identificadores estáveis que serão vinculados aos grupos existentes. Cadastrar
uma opção neste catálogo não concede direito, tampouco comprova que o ponto
de execução já usa a política: a lista de operações verificadas é separada.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Operacao:
    codigo: str
    modulo: str
    rotulo: str
    ajuda: str


def _grupo(modulo: str, prefixo: str, itens: tuple[tuple[str, str, str], ...]) -> tuple[Operacao, ...]:
    return tuple(Operacao(f"{prefixo}.{chave}", modulo, rotulo, ajuda) for chave, rotulo, ajuda in itens)


OPERACOES = (
    *_grupo("mooduo_catalogo", "catalogo", (
        ("ver_custo", "Ver custo da mercadoria", "Acessar valores de compra, custo médio, custos calculados e histórico."),
        ("ver_margem", "Ver margem de lucro", "Acessar valores e percentuais de margem e lucro."),
        ("alterar_custo", "Alterar custo", "Modificar valores e parâmetros de custo."),
        ("alterar_preco", "Alterar preço de venda", "Modificar preços e tabelas do produto."),
        ("promocao", "Configurar promoções", "Criar ou modificar condições e descontos comerciais."),
        ("tributacao", "Alterar tributação do produto", "Modificar classificações e parâmetros fiscais do catálogo."),
    )),
    *_grupo("mooduo_fatura", "vendas", (
        ("desconto", "Aplicar desconto na venda", "Conceder desconto manual, respeitando os limites aplicáveis."),
        ("confirmar", "Confirmar pedido de venda", "Confirmar uma cotação ou pedido de cliente."),
        ("faturar", "Faturar pedido de venda", "Gerar a fatura do pedido."),
        ("cancelar", "Cancelar pedido de venda", "Cancelar um pedido quando permitido pelas regras de estado."),
        ("devolver", "Registrar devolução de venda", "Registrar retorno de mercadoria com seus efeitos financeiros."),
        ("estornar_devolucao", "Estornar devolução de venda", "Reverter uma devolução já registrada."),
    )),
    *_grupo("mooduo_fatura", "compras", (
        ("confirmar", "Confirmar pedido de compra", "Confirmar pedido de fornecedor."),
        ("faturar", "Faturar pedido de compra", "Registrar fatura de fornecedor."),
        ("cancelar", "Cancelar pedido de compra", "Cancelar pedido conforme situação."),
        ("devolver", "Registrar devolução de compra", "Registrar retorno ao fornecedor."),
        ("negociar_custo", "Alterar valor negociado de compra", "Modificar valores unitários da compra."),
    )),
    *_grupo("mooduo_pos_retail", "pdv", (
        ("desconto", "Aplicar desconto manual no PDV", "Conceder desconto de item ou cupom, respeitando os limites."),
        ("autorizar_desconto", "Autorizar desconto acima do limite", "Liberar somente operações autorizadas sem ignorar o limite individual."),
        ("retirar_item", "Excluir item da venda", "Retirar um item antes de concluir a venda."),
        ("reduzir_quantidade", "Reduzir quantidade", "Diminuir a quantidade de um item já lançado."),
        ("alterar_preco", "Alterar preço no PDV", "Modificar preço unitário antes da cobrança."),
        ("suspender", "Suspender venda", "Guardar temporariamente uma venda em andamento."),
        ("retomar", "Retomar venda", "Retomar uma venda suspensa conforme o escopo permitido."),
        ("descartar", "Descartar venda", "Encerrar uma venda não paga sem gerar faturamento."),
        ("finalizar", "Finalizar venda", "Concluir venda e registrar pagamento autorizado."),
        ("cancelar", "Cancelar venda paga", "Cancelar venda concluída com motivo, respeitando as regras fiscais."),
        ("conciliar_offline", "Conciliar venda recuperada", "Revisar venda registrada offline após o fechamento original."),
        ("reimprimir", "Reimprimir cupom", "Reimprimir comprovante de uma venda autorizada."),
    )),
    *_grupo("mooduo_pos_base", "caixa", (
        ("abrir", "Abrir caixa", "Iniciar sessão de operação do caixa."),
        ("fechar", "Fechar caixa", "Conferir e fechar uma sessão."),
        ("sangria", "Realizar sangria", "Retirar numerário do caixa."),
        ("suprimento", "Realizar suprimento", "Adicionar numerário ao caixa."),
        ("transferir", "Transferir numerário", "Transferir valores entre caixas permitidos."),
        ("receber", "Receber títulos", "Registrar recebimento de parcelas autorizadas."),
        ("estornar", "Estornar movimentação do caixa", "Reverter movimentação financeira com justificativa."),
        ("ver_totais", "Ver totais e diferenças do caixa", "Consultar valores contabilizados e diferenças do fechamento."),
        ("gerenciar_terminal", "Gerenciar terminais de caixa", "Vincular e transferir controle de terminais."),
    )),
    *_grupo("mooduo_pos_restaurant", "restaurante", (
        ("comanda", "Abrir comanda", "Criar comanda de atendimento."),
        ("item", "Lançar item na comanda", "Adicionar produto ou serviço à comanda."),
        ("cancelar_item", "Cancelar item da comanda", "Cancelar item conforme o estágio de produção."),
        ("preparo", "Controlar preparo", "Registrar andamento e conclusão dos preparos."),
        ("transferir_mesa", "Transferir comanda", "Alterar mesa e itens de comanda."),
        ("receber", "Receber comanda", "Registrar pagamento da comanda."),
        ("cancelar", "Cancelar comanda", "Cancelar comanda ou atendimento com justificativa."),
        ("gerencia", "Ver painel gerencial do restaurante", "Acessar indicadores e totais gerenciais."),
    )),
    *_grupo("mooduo_financeiro", "financeiro", (
        ("ver_contabilidade", "Ver contabilidade", "Consultar lançamentos e relatórios contábeis autorizados."),
        ("configurar_contas", "Configurar contas e diários", "Modificar plano de contas, grupos, diários e regras contábeis."),
        ("ajustar_regra_contabil", "Ajustar contas de regra contábil", "Ajustar débito, crédito e justificativa de uma regra existente da empresa ativa."),
        ("renomear_diario", "Renomear diário", "Alterar somente o nome de um diário existente da empresa ativa."),
        ("editar_observacao_conta", "Editar nota interna de conta", "Alterar somente as notas internas de uma conta contábil existente da empresa ativa."),
        ("ver_saldos", "Ver saldos financeiros", "Consultar saldos de contas, bancos e indicadores financeiros."),
        ("lancar", "Confirmar lançamento financeiro", "Confirmar lançamentos e faturas."),
        ("desconto_baixa", "Conceder desconto na baixa", "Conceder abatimento autorizado ao liquidar título."),
        ("pagar", "Registrar pagamento", "Registrar quitação de obrigação."),
        ("receber", "Registrar recebimento", "Registrar quitação de crédito."),
        ("conciliar", "Conciliar movimentos", "Conciliar extratos bancários e parcelas."),
        ("estornar", "Estornar lançamento", "Reverter lançamento confirmado com justificativa."),
        ("cancelar", "Cancelar lançamento", "Cancelar lançamento conforme regras de estado."),
    )),
    *_grupo("mooduo_fiscal_br", "fiscal", (
        ("ver_documentos", "Ver documentos fiscais", "Consultar documentos fiscais e seus dados."),
        ("emitir", "Emitir documento fiscal", "Solicitar emissão fiscal conforme ambiente autorizado."),
        ("cancelar", "Cancelar documento fiscal", "Solicitar cancelamento fiscal dentro das regras aplicáveis."),
        ("inutilizar", "Inutilizar numeração fiscal", "Solicitar inutilização de numeração não utilizada."),
        ("retransmitir", "Retransmitir documento fiscal", "Reprocessar transmissão pendente autorizada."),
        ("configurar", "Configurar emissão fiscal", "Alterar ambiente fiscal e parâmetros de emissão."),
        ("certificado", "Gerenciar certificado digital", "Configurar certificado sem expor segredo ou senha."),
        ("exportar_xml", "Exportar XML fiscal", "Exportar documentos fiscais selecionados."),
    )),
    *_grupo("mooduo_dfe", "dfe", (
        ("manifestar", "Manifestar nota recebida", "Registrar manifestação do destinatário."),
        ("importar", "Importar documento recebido", "Receber e importar documentos fiscais."),
    )),
    *_grupo("mooduo_entrada", "entrada", (
        ("importar", "Importar entrada de mercadoria", "Importar documento de entrada."),
        ("conferir", "Conferir entrada", "Conferir produtos e quantidades recebidas."),
        ("confirmar", "Confirmar entrada", "Efetivar recebimento autorizado."),
        ("estornar", "Estornar entrada", "Reverter entrada confirmada."),
    )),
    *_grupo("mooduo_estoque", "estoque", (
        ("valorizacao", "Ver valorização de estoque", "Consultar custos e valores de estoque."),
        ("informar_custo", "Informar custo de compra manual", "Informar o preço pago na entrada manual de estoque."),
        ("ajustar", "Realizar ajuste de estoque", "Registrar ajuste de saldo com motivo."),
        ("transferir", "Transferir estoque", "Registrar movimentação entre depósitos autorizados."),
        ("inventario", "Confirmar inventário", "Confirmar contagem e diferenças de estoque."),
        ("estornar", "Estornar movimentação de estoque", "Reverter movimentação com justificativa."),
    )),
    *_grupo("mooduo_clientes", "clientes", (
        ("dados_sensiveis", "Ver dados pessoais restritos", "Consultar dados pessoais necessários ao trabalho autorizado."),
        ("credito", "Alterar limite de crédito", "Modificar limite e condições de crédito de cliente."),
        ("exportar", "Exportar cadastro de clientes", "Exportar somente dados de clientes autorizados."),
    )),
    *_grupo("mooduo_service", "servicos", (
        ("aprovar", "Aprovar orçamento de serviço", "Confirmar orçamento conforme responsabilidade."),
        ("desconto", "Aplicar desconto em serviço", "Conceder desconto manual em ordem de serviço."),
        ("comissao", "Ver e alterar comissão", "Administrar valores de comissão conforme autorização."),
        ("fechar", "Finalizar ordem de serviço", "Concluir atendimento conforme situação."),
        ("receber", "Receber ordem de serviço", "Registrar recebimento autorizado."),
        ("cancelar", "Cancelar ordem de serviço", "Cancelar ordem conforme situação."),
        ("reabrir", "Reabrir ordem de serviço", "Reabrir ordem cancelada sem faturamento; não autoriza estorno."),
        ("estornar", "Estornar ordem de serviço", "Reverter recebimento e efeitos de uma ordem faturada, após validações próprias."),
    )),
    *_grupo("mooduo_petshop", "petshop", (
        ("prontuario", "Ver prontuário do pet", "Consultar registros de saúde e atendimento autorizados."),
        ("vacina", "Registrar vacinação", "Registrar aplicação de vacina."),
        ("pacote", "Registrar e descontar pacote", "Administrar sessões de pacote contratado."),
    )),
    *_grupo("mooduo_ponto", "ponto", (
        ("ver_equipe", "Ver ponto da equipe", "Consultar marcações de colaboradores sob gestão autorizada."),
        ("gerenciar_vinculo", "Gerenciar jornadas e vínculos", "Criar e editar jornadas e vínculos autorizados."),
        ("ajustar", "Ajustar registro de ponto", "Registrar ajuste auditado sem apagar marcações originais."),
        ("ver_foto", "Ver evidência fotográfica", "Consultar foto de ponto quando necessário e autorizado."),
        ("exportar", "Exportar registros de ponto", "Exportar relatórios e dados de jornada autorizados."),
    )),
    *_grupo("mooduo_entregas", "entregas", (
        ("atribuir", "Atribuir entrega", "Atribuir responsável ou transportadora."),
        ("ocorrencia", "Registrar ocorrência", "Registrar problema ou alteração operacional."),
        ("cancelar", "Cancelar entrega", "Cancelar entrega conforme situação."),
    )),
    *_grupo("mooduo_frete", "frete", (
        ("ver_custo", "Ver custo de frete", "Consultar valores negociados e custos de viagem."),
        ("confirmar", "Confirmar viagem", "Confirmar viagem e motorista autorizados."),
        ("cancelar", "Cancelar viagem", "Cancelar viagem conforme situação."),
    )),
    *_grupo("mooduo_locacao", "locacao", (
        ("aprovar", "Aprovar contrato de locação", "Confirmar condições do contrato."),
        ("retirar", "Registrar retirada", "Entregar o bem locado ao cliente."),
        ("devolver", "Registrar devolução de locação", "Registrar retorno do bem."),
        ("cancelar", "Cancelar contrato de locação", "Cancelar contrato conforme situação."),
    )),
    *_grupo("mooduo_website", "site", (
        ("editar", "Editar site", "Alterar conteúdo e layout do site."),
        ("publicar", "Publicar site", "Publicar as alterações aprovadas."),
        ("configurar", "Configurar domínio e portal", "Gerenciar parâmetros do site."),
    )),
    *_grupo("mooduo_ecommerce", "ecommerce", (
        ("configurar_pagamento", "Configurar pagamentos online", "Configurar meios de pagamento sem expor segredos."),
        ("estornar", "Estornar pagamento online", "Solicitar estorno autorizado."),
    )),
    *_grupo("mooduo_mensagens", "chat", (
        ("moderar", "Moderar canal", "Administrar conteúdo e participantes autorizados."),
        ("criar_canal", "Criar canal", "Criar canal de comunicação."),
    )),
    *_grupo("mooduo_whatsapp", "whatsapp", (
        ("enviar", "Enviar mensagens WhatsApp", "Enviar mensagens pelos canais autorizados."),
        ("modelos", "Gerenciar modelos WhatsApp", "Gerenciar templates aprovados."),
        ("contas", "Gerenciar conta WhatsApp", "Configurar conexão da conta autorizada."),
    )),
    *_grupo("mooduo_3d", "3d", (
        ("importar", "Importar modelos 3D", "Importar modelos para o catálogo autorizado."),
        ("publicar", "Publicar modelos 3D", "Publicar modelo revisado onde autorizado."),
        ("exportar", "Exportar modelos e projetos 3D", "Exportar arquivos que o usuário pode acessar."),
    )),
    *_grupo("mooduo_mcp", "mcp", (
        ("conexoes", "Gerenciar conexões MCP", "Criar ou revogar conexões autorizadas."),
        ("escrita", "Autorizar operações de escrita via MCP", "Autorizar operações que também respeitem direitos do usuário."),
    )),
    *_grupo("mooduo_sync", "sincronizacao", (
        ("reprocessar", "Reprocessar sincronização", "Reprocessar evento autorizado."),
        ("gerenciar", "Gerenciar nós de sincronização", "Administrar conexões e escopo de sincronização."),
    )),
    *_grupo("mooduo_settings", "dados", (
        ("importar", "Importar dados", "Importar campos e registros para os quais existe permissão de gravação."),
        ("exportar", "Exportar dados", "Exportar apenas campos e registros autorizados."),
        ("relatorios", "Imprimir relatórios", "Gerar relatórios dentro do escopo e dos campos autorizados."),
        ("usuarios", "Gerenciar usuários e grupos", "Atribuir permissões sem exceder a autoridade administrativa."),
        ("auditoria", "Consultar auditoria", "Consultar histórico de operações e alterações de acesso."),
    )),
    *_grupo("mooduo_core", "apps", (
        ("instalar", "Instalar aplicativos", "Instalar aplicativo contratado e autorizado."),
        ("desinstalar", "Desinstalar aplicativos", "Desativar aplicativo conforme dependências."),
    )),
)

POR_CODIGO = {op.codigo: op for op in OPERACOES}
if len(POR_CODIGO) != len(OPERACOES):
    raise RuntimeError("Catálogo de operações contém identificadores repetidos.")

# Esta primeira entrega não ativa opções ainda não verificadas nos serviços.
# Acrescentar apenas depois de validar todas as entradas da operação.
CONECTADAS_NO_LAB = frozenset({"pdv.retirar_item", "pdv.reduzir_quantidade", "pdv.descartar", "pdv.desconto", "pdv.autorizar_desconto"})


def disponiveis(instalados, desativados=(), *, conectadas=False) -> tuple[Operacao, ...]:
    """Só opções de módulos instalados e habilitados; não apaga grupos existentes."""
    ativos = set(instalados) - set(desativados)
    return tuple(op for op in OPERACOES if op.modulo in ativos
                 and (not conectadas or op.codigo in CONECTADAS_NO_LAB))

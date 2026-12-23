"""Textos do site aprovados no plano (Parte A) e nas imagens do Design.

Nada aqui é dado de cliente. Preço não tem número decidido: a tela mostra o marcador.
"""

PRECO = "[preço a definir]"

HERO_ROTULO = "Sistema de gestão para empresas brasileiras"
HERO_TITULO = "Gestão completa, do caixa ao contábil."
HERO_SUB = "Vendas, estoque, fiscal e financeiro em um só sistema, com apps para o seu ramo."
HERO_NOTA = "Três passos: empresa, apps e acesso. O acesso chega no seu e-mail."

PROPOSTA_ROTULO = "A Mooduo"
PROPOSTA_TITULO = "Um sistema só, organizado como a sua empresa."
PROPOSTA_TEXTO = ("Para quem precisa vender, emitir nota e fechar o mês no mesmo lugar. "
                 "Cada ramo liga os apps que usa, e todos compartilham o mesmo cadastro.")
PILARES = (
    ("01", "Apps por ramo", "Restaurante, varejo, loja de roupas e serviços, cada um com telas próprias."),
    ("02", "Fiscal brasileiro", "NF-e e NFC-e, com NCM, CEST e tributação no cadastro do produto."),
    ("03", "Do caixa ao contábil", "Faturas, extrato e conciliação até a DRE e o balanço, com PDF."),
)

SOLUCOES_ROTULO = "Soluções"
SOLUCOES_TITULO = "Telas pensadas para cada ramo."
SOLUCOES_TEXTO = "Comece pelo app do seu negócio. Vendas, fiscal e financeiro já vêm junto."
CARDS = (
    ("restaurante", "Restaurante", "Mapa do salão, comandas e fechamento de conta com taxa de serviço."),
    ("servicos", "Serviços", "Agenda e ordens de serviço para oficina, refrigeração, salão, barbearia e pet shop."),
    ("varejo", "Varejo e loja de roupas", "Caixa com leitor de código de barras, grade de cores e tamanhos."),
)
TAMBEM = "Também para pet shop, salão de beleza, barbearia, oficina e refrigeração."
MODULOS = (
    ("Vendas", "Pedidos, entregas e devoluções."),
    ("Compras", "Pedidos, recebimentos e notas de entrada."),
    ("Catálogo e estoque", "Produtos com NCM, CEST e tributação."),
    ("Clientes", "Cadastro único para todo o sistema."),
    ("Financeiro", "Faturas, extrato e conciliação."),
    ("Fiscal", "NF-e e NFC-e, eventos e rejeições."),
    ("Frete", "Cotação e controle de frete."),
    ("Site", "O site da sua empresa, sem código."),
)

DIF_ROTULO = "Diferenciais"
DIF_TITULO = "Feito para a rotina brasileira."
DIF_TEXTO = "O que a Mooduo já entrega hoje, sem promessa para depois."
INDICADORES = (
    ("8", "ramos com telas próprias"),
    ("5", "relatórios contábeis com PDF"),
    ("1", "cadastro para vendas, fiscal e financeiro"),
)
DIFERENCIAIS = (
    ("Um cadastro para tudo", "Produto, cliente e empresa cadastrados uma vez e usados em vendas, compras, fiscal e financeiro."),
    ("Matriz e filiais", "Cada CNPJ com os seus dados, e a troca de empresa no topo da tela."),
    ("Relatórios contábeis prontos", "DRE, balanço, balancete, razão e livro de caixa, com período e PDF."),
    ("Também no celular", "Listas e relatórios se ajustam à tela pequena, sem aplicativo à parte."),
)

PLANOS_ROTULO = "Planos"
PLANOS_TITULO = "Escolha como começar."
PLANOS_TEXTO = "Valores e itens cadastrados pela Mooduo."
PLANOS_VAZIO = "Fale com a Mooduo para conhecer os planos."

CTA_TITULO = "Teste a Mooduo com a sua empresa."
CTA_TEXTO = "Em três passos você cria a sua base e recebe o acesso por e-mail. São {dias} dias para usar com os seus dados."
CTA_SEM = "Fale com a Mooduo."

SLOGAN = "Gestão para empresas brasileiras."

# Sugestão visual do passo 2 (tabela 6.2 do plano, ainda a confirmar como mapa definitivo).
APPS_POR_RAMO = {
    "restaurante": ("Restaurante", "Estoque", "Compras", "Financeiro", "Fiscal"),
    "varejo": ("PDV Varejo", "Estoque", "Compras", "Entrada de mercadoria", "Financeiro", "Fiscal"),
    "varejo.vestuario": ("Loja de roupas", "PDV", "Estoque", "Financeiro", "Fiscal"),
    "servicos.salao": ("Salão de beleza", "Financeiro", "Fiscal"),
    "servicos.barbearia": ("Barbearia", "Financeiro", "Fiscal"),
    "varejo.petshop": ("Pet shop", "PDV", "Estoque", "Financeiro", "Fiscal"),
    "varejo.oficina": ("Oficina", "Estoque", "Compras", "Financeiro", "Fiscal"),
    "varejo.refrigeracao": ("Refrigeração", "Estoque", "Financeiro", "Fiscal"),
}
RAMOS_TESTE = (
    ("restaurante", "Restaurante"),
    ("varejo", "Varejo"),
    ("varejo.vestuario", "Loja de roupas"),
    ("servicos.salao", "Salão de beleza"),
    ("servicos.barbearia", "Barbearia"),
    ("varejo.petshop", "Pet shop"),
    ("varejo.oficina", "Oficina"),
    ("varejo.refrigeracao", "Refrigeração"),
    ("servicos", "Outro ramo"),
)
SEMPRE = "Sempre incluídos: Catálogo, Clientes e Configurações."

RESERVADOS = frozenset({
    "www", "cloud", "interno", "demo", "teste", "api", "sync", "envio", "mail", "ssh-cloud",
    "status", "admin", "app", "erp", "site", "sites", "s", "static", "cdn", "mooduo", "bounce",
})

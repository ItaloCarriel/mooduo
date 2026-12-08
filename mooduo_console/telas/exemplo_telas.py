"""Dados FICTÍCIOS das telas da lateral (os do protótipo do Design). Só para ver o visual: ``MOODUO_CONSOLE_DADOS=exemplo``."""

from __future__ import annotations

# (id, nome, ramo, sub, cnpj, cidade, plano, mensal, situacao, saude, versao, sinc, a1, rej, vend, sup)
CLIENTES = [
    ("1", "Barbearia Navalha Fina", "Serviços · Barbearia", "navalhafina", "00.418.233/0001-07", "Porto Velho/RO", "Essencial", 149, "Ativo", "Crítico", "2026.11.2", "há 38 min", "em 12 dias", 9, "MS", "CM"),
    ("2", "Mercadinho Aurora", "Varejo · Mercado", "aurora", "00.512.904/0001-31", "Porto Velho/RO", "Profissional", 249, "Ativo", "Saudável", "2026.12.1", "há 4 min", "em 214 dias", 0, "MS", "CM"),
    ("3", "Restaurante Sabor do Rio", "Restaurante", "sabordorio", "00.731.660/0001-52", "Ji-Paraná/RO", "Completo", 399, "Ativo", "Atenção", "2026.12.1", "há 12 min", "em 96 dias", 1, "DA", "CM"),
    ("4", "Oficina Irmãos Pacheco", "Serviços · Oficina", "irmaospacheco", "00.204.118/0001-90", "Ariquemes/RO", "Profissional", 249, "Ativo", "Crítico", "2026.12.1", "há 6 min", "vencido há 3 dias", 2, "DA", "BC"),
    ("5", "Studio Bella Donna", "Serviços · Salão", "belladonna", "00.886.017/0001-24", "Porto Velho/RO", "Essencial", 149, "Ativo", "Atenção", "2026.11.2", "há 1 dia", "em 160 dias", 0, "MS", "BC"),
    ("6", "Padaria Trigo Dourado", "Varejo · Padaria", "trigodourado", "00.390.442/0001-68", "Cacoal/RO", "Profissional", 249, "Em implantação", "Sem sincronização", "—", "nunca", "em 300 dias", None, "MS", "CM"),
    ("7", "Gelo Norte Refrigeração", "Serviços · Refrigeração", "gelonorte", "00.657.381/0001-03", "Porto Velho/RO", "Profissional", 249, "Em implantação", "Sem sincronização", "—", "nunca", "—", None, "DA", "BC"),
    ("8", "Auto Peças Boa Vista", "Varejo · Autopeças", "boavistapecas", "00.143.775/0001-45", "Vilhena/RO", "Completo", 399, "Ativo", "Saudável", "2026.12.1", "há 2 min", "em 41 dias", 0, "DA", "CM"),
    ("9", "Café Ipê Amarelo", "Restaurante · Café", "cafeipe", "00.922.508/0001-86", "Porto Velho/RO", "Profissional", 249, "Ativo", "Saudável", "2026.12.1", "há 9 min", "em 188 dias", 0, "MS", "BC"),
    ("10", "Pet Shop Amigo Fiel", "Serviços · Pet shop", "amigofiel", "00.275.699/0001-12", "Jaru/RO", "Essencial", 149, "Ativo", "Saudável", "2026.12.1", "há 21 min", "em 77 dias", 0, "MS", "CM"),
    ("11", "Loja Ponto Fashion", "Varejo · Loja de roupas", "pontofashion", "00.468.130/0001-77", "Porto Velho/RO", "Profissional", 249, "Em implantação", "Sem sincronização", "—", "nunca", "em 250 dias", None, "DA", "BC"),
    ("12", "Açaí da Praça", "Restaurante · Lanchonete", "acaidapraca", "00.809.254/0001-39", "Guajará-Mirim/RO", "Essencial", 149, "Suspenso", "Sem sincronização", "2026.10.3", "há 23 dias", "em 58 dias", 0, "MS", "CM"),
]
EQUIPE = {"MS": "Marina Souza", "DA": "Diego Alves", "RL": "Rafael Lima", "PR": "Paulo Reis", "CM": "Carla Mendes", "BC": "Bruna Costa", "HP": "Helena Prado"}

# coluna -> cartões (id, empresa, ramo, mensal, próximo passo, quando, tom, resp, tags)
FUNIL = [
    ("Lead", [("v1", "Hamburgueria Brasa 88", "Restaurante · Porto Velho", 249, "Primeiro contato", "atrasado 2 dias", "atras", "DA", []),
              ("v2", "Mercearia São Jorge", "Varejo · Candeias do Jamari", 249, "Ligar para apresentar", "hoje", "av", "MS", []),
              ("v3", "Clínica Pet Vida", "Serviços · Pet shop", 149, "Enviar material", "09/12", "", "MS", ["Indicação"]),
              ("v4", "Lava-Rápido Gota Azul", "Serviços · Lava-rápido", 149, "Qualificar", "10/12", "", "DA", ["Site"])], (2, 1, 1)),
    ("Demo", [("v5", "Restaurante Tempero Caboclo", "Restaurante · 2 caixas e KDS", 399, "Demo no local", "hoje 16:30", "av", "MS", ["Indicação"]),
              ("v6", "Empório Castanha", "Varejo · Empório", 399, "Demo online", "08/12 14:00", "", "MS", []),
              ("v7", "Salão Espelho Meu", "Serviços · Salão", 149, "Remarcar demo", "atrasado 1 dia", "atras", "DA", [])], (2, 0, 1)),
    ("Proposta", [("v8", "Farmácia Bem Viver", "Varejo · Farmácia", 399, "Retorno da proposta", "10/12", "", "DA", ["2 lojas"]),
                  ("v9", "Oficina Motor Forte", "Serviços · Oficina", 249, "Aguardando assinatura", "11/12", "", "MS", []),
                  ("v10", "Sorveteria Polo Norte", "Restaurante · Sorveteria", 149, "Retorno da proposta", "atrasado 1 dia", "atras", "DA", [])], (2, 0, 1)),
    ("Fechado", [("v11", "Padaria Trigo Dourado", "Varejo · Padaria", 249, "Ganha em", "02/12", "ok", "MS", []),
                 ("v12", "Loja Ponto Fashion", "Varejo · Loja de roupas", 249, "Ganha em", "05/12", "ok", "DA", [])], (2, 0, 0)),
]

ETAPAS_IMPL = ["Certificado A1", "Importação", "Homologação", "Treinamento", "Produção"]
# id, cliente, ramo, etapa(1-5), resp, inicio, previsao, prazo, tom, situacao, tom_sit
IMPL = [
    ("i1", "Gelo Norte Refrigeração", "Serviços · Refrigeração", 1, "RL", "28/11", "12/12", "atrasado 2 dias", "atras", "Aguardando cliente", "aviso"),
    ("i2", "Loja Ponto Fashion", "Varejo · Loja de roupas", 1, "RL", "05/12", "22/12", "em dia", "ok", "Em andamento", "info"),
    ("i3", "Padaria Trigo Dourado", "Varejo · Padaria", 2, "RL", "02/12", "14/12", "em dia", "ok", "Em andamento", "info"),
    ("i4", "Pet Shop Amigo Fiel", "Serviços · Pet shop", 4, "PR", "20/11", "09/12", "em dia", "ok", "Em andamento", "info"),
    ("i5", "Café Ipê Amarelo", "Restaurante · Café", 5, "RL", "10/11", "05/12", "acompanhamento até 12/12", "", "Em produção", "ok"),
]
FEITAS = [
    ("i6", "Auto Peças Boa Vista", "Varejo · Autopeças", 5, "RL", "20/10", "18/11", "concluída 18/11", "", "Concluída", "ok"),
    ("i7", "Barbearia Navalha Fina", "Serviços · Barbearia", 5, "RL", "14/03", "02/04", "concluída 02/04", "", "Concluída", "ok"),
]

# n, cliente, assunto, prio, tom_prio, sla, tom_sla, resp, canal, situacao, tom_sit, aberto, campo
FILA = [
    ("1042", "Barbearia Navalha Fina", "NFC-e rejeitada: erro 539 ao vender", "Urgente", "urgente", "atrasado 1 h 40", "atras", "CM", "WhatsApp", "Em atendimento", "info", "13:20", True),
    ("1041", "Restaurante Sabor do Rio", "Cozinha não recebe os pedidos do salão", "Alta", "aviso", "atrasado 25 min", "atras", "CM", "Telefone", "Em atendimento", "info", "14:05", True),
    ("1039", "Oficina Irmãos Pacheco", "Certificado A1 vencido: não emite NF-e", "Alta", "aviso", "restam 2 h 10", "av", "PR", "E-mail", "Em atendimento", "info", "10:12", True),
    ("1036", "Studio Bella Donna", "Sincronização parada desde ontem", "Alta", "aviso", "restam 3 h 30", "", "", "Portal", "Novo", "neutro", "15:40", False),
    ("1038", "Mercadinho Aurora", "Dúvida sobre a tributação do NCM 2202", "Normal", "neutro", "restam 5 h", "", "", "WhatsApp", "Novo", "neutro", "15:52", False),
    ("1033", "Auto Peças Boa Vista", "Trocar a impressora do caixa", "Normal", "neutro", "pausado", "", "RL", "Telefone", "Aguardando cliente", "aviso", "05/12", True),
    ("1031", "Café Ipê Amarelo", "Como emitir a 2ª via da fatura?", "Baixa", "neutro", "pausado", "", "BC", "E-mail", "Aguardando cliente", "aviso", "04/12", False),
]

# dia(0-5), ini, fim, tipo, titulo, sub
EVENTOS = [
    (0, 9, 10, "trein", "Treinamento · Café Ipê Amarelo", "Paulo Reis · relatórios"),
    (0, 14.5, 15.5, "visita", "Visita · Oficina Irmãos Pacheco", "Paulo Reis · instalar o A1 novo"),
    (0, 16.5, 17.5, "demo", "Demo · Restaurante Tempero Caboclo", "Marina Souza · no local"),
    (1, 8.5, 10, "visita", "Visita · Gelo Norte Refrigeração", "Rafael Lima · cadastro e A1"),
    (1, 14, 15, "demo", "Demo · Empório Castanha", "Marina Souza · online"),
    (2, 10, 12, "trein", "Treinamento · Pet Shop Amigo Fiel", "Paulo Reis · caixa e agenda"),
    (2, 15, 16, "demo", "Demo · Salão Espelho Meu", "Diego Alves · online"),
    (3, 9, 10, "visita", "Visita · Mercadinho Aurora", "Paulo Reis · balança nova"),
    (3, 13.5, 14.5, "demo", "Demo · Farmácia Bem Viver", "Diego Alves · 2ª loja"),
    (4, 8, 12, "trein", "Treinamento · Padaria Trigo Dourado", "Paulo Reis e Rafael Lima"),
    (4, 16, 17, "demo", "Demo · Hamburgueria Brasa 88", "Diego Alves · no local"),
    (5, 9, 10.5, "visita", "Visita · Studio Bella Donna", "Paulo Reis · sincronização"),
]

# D4: só as demos compartilhadas (as "reservadas por negociação" do protótipo ficaram de fora)
DEMOS = [
    ("demo-varejo", "Demo Varejo", "demo-varejo", "Varejo · mercado e loja", "No ar", "ok", "hoje 03:00", "todo dia às 03:00", "3 pessoas hoje"),
    ("demo-restaurante", "Demo Restaurante", "demo-restaurante", "Restaurante · salão, KDS e delivery", "No ar", "ok", "hoje 03:00", "todo dia às 03:00", "Marina às 16:30"),
    ("demo-servicos", "Demo Serviços", "demo-servicos", "Barbearia, salão, oficina e refrigeração", "Reiniciando", "info", "agora", "todo dia às 03:00", "—"),
]


def _cli(t):
    ks = "id nome ramo sub cnpj cidade plano mensal situacao saude versao sinc a1 rej vend sup".split()
    return dict(zip(ks, t, strict=True))


class FonteExemploTelas:
    """Mistura com a fonte de exemplo do painel."""

    def clientes(self, ctx):
        return [_cli(c) for c in CLIENTES]

    def cliente(self, cid, ctx):
        return next((c for c in self.clientes(ctx) if c["id"] == cid), None)

    def chamados(self, ctx):
        ks = "id cliente assunto prio tom_prio sla tom_sla resp canal situacao tom_sit aberto campo".split()
        return [dict(zip(ks, f, strict=True)) for f in FILA]

    def chamado(self, cid, ctx):
        return _com_cliente(next((c for c in self.chamados(ctx) if c["id"] == cid), None))

    def agenda(self, ctx):
        return [dict(zip("dia ini fim tipo titulo sub".split(), e, strict=True)) for e in EVENTOS]

    def funil(self, ctx):
        ks = "id empresa ramo mensal passo quando tom resp tags".split()
        return [dict(etapa=n, cartoes=[dict(zip(ks, c, strict=True)) for c in cs], prog=p) for n, cs, p in FUNIL]

    def negociacao(self, nid, ctx):
        for col in self.funil(ctx):
            for c in col["cartoes"]:
                if c["id"] == nid:
                    return dict(c, etapa=col["etapa"])
        return None

    def implantacoes(self, ctx):
        ks = "id cliente ramo etapa resp inicio previsao prazo tom situacao tom_sit".split()
        return [dict(zip(ks, i, strict=True)) for i in IMPL] + [dict(zip(ks, i, strict=True)) for i in FEITAS]

    def implantacao(self, iid, ctx):
        return _com_cliente(next((i for i in self.implantacoes(ctx) if i["id"] == iid), None))

    def demos(self, ctx):
        ks = "id nome sub ramo situacao tom ultimo auto uso".split()
        return [dict(zip(ks, d, strict=True)) for d in DEMOS]

    def demo(self, did, ctx):
        return next((d for d in self.demos(ctx) if d["id"] == did), None)

    def acesso_liberado(self, alvo, ctx):
        return "liberado até 17:41" if alvo == "1" else None  # D2: só quando a fonte sabe

    def destino_login(self, alvo):
        for c in CLIENTES:
            if c[0] == alvo:
                return f"https://{c[3]}.mooduo.com.br/login", "cliente"
        for d in DEMOS:
            if d[0] == alvo:
                return f"https://{d[2]}.mooduo.com.br/login", "demo"
        return None


def _com_cliente(x):
    """Liga o chamado/a implantação ao cliente pelo nome (só no exemplo): id e subdomínio para a caixa "Abrir o login"."""
    if x is None:
        return None
    for c in CLIENTES:
        if c[1] == x.get("cliente"):
            return dict(x, cliente_id=c[0], sub=c[3])
    return x

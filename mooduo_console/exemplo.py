"""Fonte de EXEMPLO: empresas e pessoas FICTÍCIAS (as do protótipo aprovado). Só para ver o visual.

Não é fonte de verdade nem molde de tabela: o formato dos dicionários abaixo é só o que ``painel.py`` desenha.
Ligue com ``MOODUO_CONSOLE_DADOS=exemplo``.
"""

from __future__ import annotations


from .componentes import hl
from .dados import Contexto, KpiValor
from .telas.exemplo_telas import FonteExemploTelas

_AGENDA_VENDEDOR = [
    dict(dia="07", mes="dez", hoje=True, titulo="Demo · Mercadinho Aurora", apoio="14:00 · Varejo · online", tom="info", tag="Demo"),
    dict(dia="07", mes="dez", hoje=True, titulo="Demo · Padaria Trigo Dourado", apoio="16:30 · Varejo · presencial", tom="info", tag="Demo"),
    dict(dia="08", mes="dez", hoje=False, titulo="Visita técnica · Oficina Irmãos Pacheco", apoio="09:00 · Paulo Reis", tom="neutro", tag="Visita"),
    dict(dia="09", mes="dez", hoje=False, titulo="Demo · Restaurante Sabor do Rio", apoio="10:00 · Restaurante · online", tom="info", tag="Demo"),
    dict(dia="10", mes="dez", hoje=False, titulo="Treinamento · Barbearia Navalha Fina", apoio="15:00 · Rafael Lima", tom="ok", tag="Implantação"),
]
_AGENDA_SUPORTE = [
    dict(dia="07", mes="dez", hoje=True, titulo="Visita · Oficina Irmãos Pacheco", apoio="16:00 · Paulo Reis · impressora da OS", tom="info", tag="Visita"),
    dict(dia="07", mes="dez", hoje=True, titulo="Demo · Padaria Trigo Dourado", apoio="16:30 · Marina Souza", tom="info", tag="Demo"),
    dict(dia="08", mes="dez", hoje=False, titulo="Treinamento · Mercadinho Aurora", apoio="09:00 · Rafael Lima", tom="ok", tag="Implantação"),
    dict(dia="09", mes="dez", hoje=False, titulo="Renovar certificado · Barbearia Navalha Fina", apoio="Cliente envia o novo A1", tom="aviso", tag="Prazo"),
]
_IMPL = dict(
    cliente="Padaria Trigo Dourado",
    sub="Fechada em 02/12 · plano Varejo · entrada em produção em 14/12",
    linhas=[
        ("Contrato assinado", "02/12 · mensalidade R$ 790,00", "Marina Souza", "MS", "feito"),
        ("Cadastro da empresa e certificado A1", "Dados fiscais e ambiente de homologação", "Rafael Lima", "RL", "feito"),
        ("Importar produtos e clientes", "Planilha enviada pelo cliente · 1.240 itens", "Rafael Lima", "RL", "atual"),
        ("Treinamento da equipe", "Previsto para 10/12 · 2 horas", "Paulo Reis", "PR", "pend"),
        ("Entrada em produção e acompanhamento", "Primeira semana com suporte reforçado", "Rafael Lima", "RL", "pend"),
    ],
)
_FILA = dict(
    total=23,
    itens=[
        dict(num="#1042", cliente="Barbearia Navalha Fina", assunto="NFC-e rejeitada: erro 539 ao vender", prio="Urgente", prio_tom="urgente", sla="atrasado 1 h 40", atrasado=True, resp="Carla", sit="Atrasado", sit_tom="perigo", campo=True),
        dict(num="#1041", cliente="Restaurante Sabor do Rio", assunto="Cozinha não recebe os pedidos do salão", prio="Alta", prio_tom="aviso", sla="atrasado 25 min", atrasado=True, resp="Carla", sit="Atrasado", sit_tom="perigo", campo=True),
        dict(num="#1039", cliente="Oficina Irmãos Pacheco", assunto="Não consigo imprimir a OS", prio="Alta", prio_tom="aviso", sla="restam 2 h 10", atrasado=False, resp="Paulo", sit="Em atendimento", sit_tom="info", campo=True),
        dict(num="#1038", cliente="Mercadinho Aurora", assunto="Dúvida sobre a tributação do NCM 2202", prio="Normal", prio_tom="neutro", sla="restam 5 h", atrasado=False, resp="Carla", sit="Em atendimento", sit_tom="info"),
        dict(num="#1036", cliente="Studio Bella Donna", assunto="Sincronização parada desde ontem", prio="Alta", prio_tom="aviso", sla="restam 3 h 30", atrasado=False, resp="", sit="Novo", sit_tom="neutro"),
        dict(num="#1033", cliente="Auto Peças Boa Vista", assunto="Trocar a impressora do caixa", prio="Normal", prio_tom="neutro", sla="aguardando o cliente", atrasado=False, resp="Rafael", sit="Aguardando cliente", sit_tom="aviso", campo=True),
    ],
)
_SAUDE = [
    dict(cliente="Mercadinho Aurora", versao="2026.12.1", sincronizou="há 4 min", a1="em 214 dias", a1_tom="ok", nfe="0", sit="Saudável", tom="ok"),
    dict(cliente="Restaurante Sabor do Rio", versao="2026.12.1", sincronizou="há 12 min", a1="em 98 dias", a1_tom="ok", nfe="1", sit="Saudável", tom="ok"),
    dict(cliente="Barbearia Navalha Fina", versao="2026.11.2", sincronizou="há 38 min", a1="em 12 dias", a1_tom="av", nfe="9", sit="Crítico", tom="perigo"),
    dict(cliente="Studio Bella Donna", versao="2026.11.2", sincronizou="há 1 dia", a1="em 160 dias", a1_tom="ok", nfe="0", sit="Atenção", tom="aviso"),
    dict(cliente="Oficina Irmãos Pacheco", versao="2026.12.1", sincronizou="há 6 min", a1="vencido há 3 dias", a1_tom="atras", nfe="2", sit="Crítico", tom="perigo"),
    dict(cliente="Padaria Trigo Dourado", versao="—", sincronizou="nunca", a1="em 300 dias", a1_tom="ok", nfe="—", sit="Sem sincronização", tom="neutro"),
]
_ACESSO = [
    dict(nome="Demo Varejo", descricao="Loja, PDV e NFC-e · base de exemplo", tom="ok", situacao="No ar"),
    dict(nome="Demo Restaurante", descricao="Salão, comandas e cozinha", tom="ok", situacao="No ar"),
    dict(nome="Demo Serviços", descricao="Barbearia, oficina e refrigeração", tom="aviso", situacao="Reiniciando"),
]
_NEG = [
    dict(cliente="Mercadinho Aurora", ramo="Varejo", tom="info", etapa="Demo", mensalidade=890.0, proximo="Demo online", quando="Hoje 14:00"),
    dict(cliente="Restaurante Sabor do Rio", ramo="Restaurante", tom="aviso", etapa="Proposta", mensalidade=1290.0, proximo="Retorno da proposta", quando="Hoje"),
    dict(cliente="Auto Peças Boa Vista", ramo="Oficina", tom="aviso", etapa="Proposta", mensalidade=690.0, proximo="Ajustar valor do plano", quando="08/12"),
    dict(cliente="Studio Bella Donna", ramo="Salão", tom="neutro", etapa="Lead", mensalidade=490.0, proximo="Primeiro contato", quando="09/12"),
    dict(cliente="Gelo Norte Refrigeração", ramo="Refrigeração", tom="perigo", etapa="Sem retorno", mensalidade=750.0, proximo="Ligar de novo", quando="atrasado 6 dias", atrasado=True),
]

_KPIS = {
    "vendedor": {
        "leads": KpiValor("18", hl("▲ 4", "sobre a semana anterior", "up")),
        "demos": KpiValor("6", "2 hoje · 4 até sexta"),
        "propostas": KpiValor("11", hl("3 sem retorno", "há mais de 5 dias", "wa")),
        "fechados": KpiValor("7", hl("R$ 24 mil", "de mensalidade", "up")),
    },
    "suporte": {
        "abertos": KpiValor("23", "9 meus · 14 na fila"),
        "atrasados": KpiValor("4", hl("1 urgente", "estourou o prazo", "dn")),
        "atencao": KpiValor("5", hl("2 certificados A1", "vencem em 15 dias", "wa")),
        "demos_hoje": KpiValor("3", "1 visita técnica · 2 demos"),
    },
    "implantador": {
        "impl_andamento": KpiValor("5", "2 entram em produção até 14/12"),
        "etapas_atrasadas": KpiValor("2", hl("1 há mais de 3 dias", "", "dn")),
        "treinamentos": KpiValor("3", "1 hoje · 2 até sexta"),
        "sem_sincronizar": KpiValor("2", hl("1 nunca sincronizou", "", "wa")),
    },
    "tecnico": {
        "visitas_hoje": KpiValor("2", "primeira às 09:00"),
        "chamados_campo": KpiValor("4", hl("1 urgente", "", "dn")),
        "equipamentos": KpiValor("3", "impressoras e balanças"),
        "retornos": KpiValor("1", hl("1 atrasado", "", "wa")),
    },
}

_FAIXA = {
    "vendedor": dict(
        texto="Você tem 2 demos hoje e 3 propostas esperando retorno.",
        acoes=[("Novo lead", "branco"), ("Agendar demo", "contorno")],
        meta=dict(rotulo="Meta de dezembro · fechamentos", valor="7", de="de 10", pct=70, nota="Faltam 3 em 24 dias úteis · mensalidade fechada R$ 24 mil"),
    ),
    "suporte": dict(
        texto="Há 4 chamados atrasados; o mais antigo é da Barbearia Navalha Fina.",
        acoes=[("Pegar o próximo da fila", "branco"), ("Novo chamado", "contorno")],
        meta=dict(rotulo="SLA cumprido nos últimos 7 dias", valor="94%", de="meta 95%", pct=94, nota="1ª resposta em 18 min, em média · 11 resolvidos hoje"),
    ),
    "implantador": dict(
        texto="Você tem 5 implantações em andamento; a da Padaria Trigo Dourado entra em produção em 14/12.",
        acoes=[("Abrir implantações", "branco"), ("Agendar treinamento", "contorno")],
        meta=None,
    ),
    "tecnico": dict(
        texto="Você tem 2 visitas hoje; a primeira é às 09:00.",
        acoes=[("Ver visitas de hoje", "branco"), ("Registrar visita", "contorno")],
        meta=None,
    ),
}


class FonteExemplo(FonteExemploTelas):
    def faixa(self, ctx: Contexto):
        return _FAIXA.get(ctx.papel)

    def kpis(self, ctx: Contexto):
        return _KPIS.get(ctx.papel, {})

    def contadores(self, ctx: Contexto):
        return {"clientes": "48", "vendas": "11", "impl": "5", "suporte": "23", "demo": "6"}

    def bloco(self, nome: str, ctx: Contexto):
        if nome == "funil":
            return dict(
                sub="Dezembro/2026 · seus negócios · mensalidade prevista por etapa",
                etapas=[("Lead", 42, "R$ 98 mil"), ("Demo", 19, "R$ 61 mil"), ("Proposta", 11, "R$ 38 mil"), ("Fechado", 7, "R$ 24 mil")],
                conversoes=[("45%", "lead → demo"), ("58%", "demo → proposta"), ("64%", "proposta → fechado"), ("17%", "lead → fechado")],
            )
        if nome == "agenda":
            if ctx.papel == "tecnico":  # técnico: só visitas e treinamentos, sem demos
                return sorted((i for i in _AGENDA_SUPORTE + _AGENDA_VENDEDOR if i["tag"] in ("Visita", "Implantação")), key=lambda i: i["dia"])
            return _AGENDA_SUPORTE if ctx.papel == "suporte" else _AGENDA_VENDEDOR
        if nome == "negociacoes":
            return _NEG
        if nome == "implantacao":
            return _IMPL
        if nome == "fila":
            return _FILA
        if nome == "situacao":
            return dict(fatias=[("Novo", 4, "#8A8A8E"), ("Em atendimento", 8, "#0B6B57"), ("Aguardando cliente", 7, "#86C2B2"), ("Atrasado", 4, "#B42318")], centro="23", rotulo="abertos")
        if nome == "saude":
            return _SAUDE
        if nome == "chamados_dia":
            return dict(abertos=[9, 12, 8, 14, 11, 4, 3, 10, 13, 9, 12, 15, 7, 11], resolvidos=[8, 10, 9, 11, 12, 5, 3, 9, 11, 10, 10, 12, 9, 11])
        if nome == "acesso":
            return _ACESSO
        return None


__all__ = ["FonteExemplo"]

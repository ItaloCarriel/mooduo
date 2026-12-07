"""Configurações (D8: só gerente/admin). D9: planos, SLA e metas ficam no estado vazio, sem inventar valores."""

from __future__ import annotations

from markupsafe import Markup

from .. import componentes as c
from ..equipe import Membro
from . import ui

S, N = "✓", "—"
# Matriz do plano do cloud 5.10.4-2 (proposta do Design)
MATRIZ = [
    ("Painel", S, S, S, S, S),
    ("Clientes", "próprios", "próprios", "com chamado", S, S),
    ("Vendas", S, N, N, N, S),
    ("Implantação", "ver", S, "ver", "ver", S),
    ("Suporte", N, "ver", "de campo", S, S),
    ("Agenda", S, S, S, S, S),
    ("Demos", S, S, S, S, S),
    ("Configurações", N, N, N, N, S),
    ("Abrir o login de um cliente", "só demo", "em implantação", "com chamado dele", "com chamado aberto", S),
]
COLS = ["Vendedor", "Implantador", "Técnico", "Suporte", "Gerente"]
ROTULO = {"vendedor": "Vendedor", "implantador": "Implantador", "tecnico": "Técnico", "suporte": "Suporte", "admin": "Gerente"}
ETAPAS_IMPL = [("Certificado A1", "Implantador"), ("Importação", "Implantador"), ("Homologação", "Implantador"), ("Treinamento", "Técnico"), ("Produção", "Implantador")]


def _secao(id_: str, titulo: str, texto: str, conteudo: Markup, acao: Markup | str = "") -> Markup:
    return c.M('<section class="cd-conf" id="{i}"><header><h3>{t}</h3><p>{p}</p>{a}</header><div class="cont">{c}</div></section>', i=id_, t=titulo, p=texto, a=acao, c=conteudo)


def pagina(equipe: list[Membro]) -> Markup:
    abas = c.M('<nav class="cd-conf-abas" aria-label="Seções"><a href="#equipe" aria-current="true">Equipe e papéis</a><a href="#funil">Funil de vendas</a>'
               '<a href="#impl">Implantação</a><a href="#sla">SLA</a><a href="#metas">Metas</a></nav>')
    if equipe:
        rows = c.juntar(
            c.M('<tr><td><span class="resp" style="display:inline-flex;gap:8px;align-items:center">{a}<b style="font-weight:600">{n}</b></span></td><td class="esc-cel">{e}</td>'
                '<td class="l2">{p}</td><td class="esc-cel cd-num">—</td><td class="esc-cel"><span class="cd-sw on"><i></i>Ativo</span></td></tr>',
                a=ui.av(m.iniciais), n=m.nome, e=m.email, p=c.juntar(c.pil("info" if p == "admin" else "neutro", ROTULO.get(p, p)) for p in m.papeis))
            for m in equipe
        )
        eq = c.M('<table class="cd-sub cel-lista"><thead><tr><th>Nome</th><th>E-mail</th><th>Papéis</th><th>Último acesso</th><th>Situação</th></tr></thead><tbody>{r}</tbody></table>', r=rows)
    else:
        eq = ui.vz("pessoa", "Ainda sem dados", "A lista da equipe aparece quando a tabela equipe existir (etapa C3). Hoje ela vem da configuração do serviço.", "", "neutro")
    equipe_s = _secao("equipe", "Equipe", "Quem entra no console e com quais papéis. O e-mail também precisa estar na lista do Cloudflare Access; os papéis ficam aqui.", eq)

    mrows = c.juntar(c.M('<tr><td>{a}</td>{c}</tr>', a=a, c=c.juntar(c.M('<td class="c">{x}</td>', x=x) for x in r)) for a, *r in MATRIZ)
    cel_m = c.juntar(
        c.M('<li><b>{c}</b><small>{t}</small></li>', c=col, t=" · ".join(f"{a}: {r[k]}" for a, *r in MATRIZ if r[k] != N)) for k, col in enumerate(COLS)
    )
    papeis = _secao("papeis", "Papéis", "O que cada papel vê. Uma pessoa pode ter mais de um papel; quem tem mais de um vê o seletor “Visão” no Painel.",
                    c.M('<ul class="cd-matriz-cel">{c}</ul><table class="cd-matriz"><thead><tr><th></th>{h}</tr></thead><tbody>{r}</tbody></table>',
                        c=cel_m, h=c.juntar(c.M('<th class="c">{c}</th>', c=x) for x in COLS), r=mrows))

    funil = _secao("funil", "Etapas do funil", "Colunas do kanban de Vendas, na ordem.",
                   ui.vz("vendas", "Ainda sem dados", "As etapas do funil aparecem quando o módulo de oportunidades (mooduo_crm) existir.", "", "neutro"))

    il = c.juntar(
        c.M('<li><span class="h">⋮⋮</span><span class="n">{i}</span><span><b style="font-weight:600">{n}</b></span><small>Responsável padrão: {r}</small></li>', i=i, n=n, r=r)
        for i, (n, r) in enumerate(ETAPAS_IMPL, 1)
    )
    impl = _secao("impl", "Etapas da implantação", "As 5 etapas (D6): Certificado A1, Importação, Homologação, Treinamento e Produção. O contrato fica em Vendas.",
                  c.M('<ul class="cd-ord">{l}</ul>', l=il))

    sla = _secao("sla", "SLA", "Prazo de 1ª resposta e de solução por prioridade.",
                 ui.vz("relogio", "Nenhum SLA definido", "Os prazos por prioridade, o horário de atendimento e a meta de SLA aparecem aqui quando forem definidos.", "", "neutro"))
    metas = _secao("metas", "Metas do mês", "Aparecem na faixa do Painel de cada pessoa.",
                   ui.vz("estrela", "Nenhuma meta definida", "Sem meta, a faixa do Painel mostra só os números do mês.", "", "neutro"))
    return c.M("{a}{e}{p}{f}{i}{s}{m}", a=abas, e=equipe_s, p=papeis, f=funil, i=impl, s=sla, m=metas)


def controle() -> Markup:
    return ui.cp_simples("Configurações")

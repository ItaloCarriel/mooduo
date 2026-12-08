"""Demos: cartões (padrão, D1). D4: só as demos compartilhadas."""

from __future__ import annotations

from markupsafe import Markup

from .. import componentes as c
from . import ui

NOTA = "Todas as demos rodam em homologação forçada, só com dados de exemplo. Nenhuma emite nota de verdade."


def cartoes(demos: list[dict]) -> Markup:
    out = []
    for d in demos:
        reiniciando = d["situacao"] == "Reiniciando"
        abrir = (
            c.M('<form method="post" action="/acesso/{a}" target="_blank" style="display:contents"><button class="cd-bt sec" type="submit">Abrir o login {e}</button></form>', a=d["id"], e=c.ic("ext"))
            if d["situacao"] == "No ar"
            else c.M('<a class="cd-bt sec" href="#" aria-disabled="true">Abrir o login {e}</a>', e=c.ic("ext"))
        )
        rein = c.M('<a class="cd-bt sec" href="#" aria-disabled="true">{i}Reiniciando…</a>', i=c.ic("reiniciar")) if reiniciando else c.M('<a class="cd-bt sec" href="#" aria-disabled="true" title="Ainda não ligado">{i}Reiniciar</a>', i=c.ic("reiniciar"))
        out.append(c.M(
            '<article class="cd-demo"><header><div><h4><a href="/demos/{id}" data-nav style="color:inherit">{n}</a></h4><span class="end">{s}.mooduo.com.br</span></div>{st}</header>'
            '<dl><dt>Ramo</dt><dd>{r}</dd><dt>Ambiente</dt><dd>{h}</dd><dt>Último reinício</dt><dd>{u}</dd><dt>Reinício automático</dt><dd>{a}</dd><dt>Uso</dt><dd>{us}</dd></dl>'
            '<div class="bts">{ab}{re}</div></article>',
            id=d["id"], n=d["nome"], s=d["sub"], st=c.pil(d["tom"], d["situacao"]), r=d["ramo"], h=c.pil("neutro", "Homologação"), u=d["ultimo"], a=d["auto"], us=d["uso"], ab=abrir, re=rein,
        ))
    return c.M('<p class="cd-muted" style="margin:0">{n}</p><div class="cd-demos">{c}</div>', n=NOTA, c=c.juntar(out))


def vazio(fonte_ligada: bool) -> Markup:
    if not fonte_ligada:
        return c.M('<div class="cd-folha">{v}</div>', v=ui.fonte_nao_ligada("A lista de demos"))
    return c.M('<div class="cd-folha">{v}</div>', v=ui.vz("demo", "Nenhum ambiente de demonstração", "Os ambientes são criados pela infraestrutura do cloud. Peça ao responsável pela infraestrutura.", "", "neutro"))


def ficha(d: dict) -> Markup:
    titulo = ui.titulo_sheet("Ambiente de demonstração", d["nome"], c.juntar([c.pil(d["tom"], d["situacao"]), c.pil("neutro", "Homologação")]), f"{d['sub']}.mooduo.com.br")
    g = c.M('<div class="cd-grupos">{a}{b}</div>', a=ui.grupo("Ambiente", [
        ui.campo("Nome", d["nome"], True),
        ui.campo("Endereço", c.M('<span><span class="lnk">{s}</span><span class="suf">.mooduo.com.br</span></span>', s=d["sub"]), True),
        ui.campo("Ramo", d["ramo"], True, "Define o pacote de dados de exemplo."),
        ui.campo("Dados de exemplo", "—", dica="Gerados do zero a cada reinício. Nenhum dado de cliente real."),
    ]), b=ui.grupo("Funcionamento", [
        ui.campo("Reinício automático", d.get("auto", "—")),
        ui.campo("Homologação forçada", c.M('<span class="cd-sw on"><i></i>Sempre ligada</span> {c}', c=c.ic("cadeado")), ro=True, dica="Trava do plano (Etapa 7d): a demo nunca emite em produção nem usa A1 real."),
    ]))
    usuarios = c.M('<section class="cd-grupo largo"><h3>Usuários de demonstração <em>a senha fica no cofre da equipe, nunca nesta tela</em></h3>{vz}</section>',
                   vz=ui.vz("pessoa", "Ainda sem dados", "A lista de usuários de demonstração aparece quando a fonte for ligada.", "", "neutro mini"))
    sheet = c.M('<div class="cd-sheet"><div class="cd-sheet-topo">{t}</div>{g}{u}</div>', t=titulo, g=g, u=usuarios)
    abrir = c.M('<form method="post" action="/acesso/{a}" target="_blank" style="display:inline"><button class="cd-bt pri" type="submit">Abrir o login {e}</button></form>', a=d["id"], e=c.ic("ext"))
    botoes = c.juntar([abrir, c.M('<a class="cd-bt sec" href="#" aria-disabled="true" title="Ainda não ligado">{i}Reiniciar agora</a>', i=c.ic("reiniciar"))])
    return ui.ficha(ui.fluxo(botoes), sheet, ui.hist([], extra_bt=False))

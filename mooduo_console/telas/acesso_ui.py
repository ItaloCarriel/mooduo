"""Caixa "Base do cliente" com o botão "Abrir o login" (POST /acesso/{alvo}: registra quem e quando e responde 303 para o /login)."""

from __future__ import annotations

from markupsafe import Markup

from .. import componentes as c


def caixa_acesso(alvo: str, sub: str, liberado: str | None, pode_abrir: bool, nome: str = "", destaque: bool = False) -> Markup:
    """``liberado``: texto "liberado até hh:mm" quando a fonte sabe (D2); ``None`` = sem fonte, a caixa não mostra status.
    D3: o botão continua clicável mesmo sem acesso liberado, com aviso âmbar. Vendedor não vê o botão em base de cliente (8.25)."""
    endereco = f"{sub}.mooduo.com.br" if sub else "endereço ainda não ligado"
    if liberado:
        pilula = c.pil("ok", f"Acesso de suporte {liberado}")
        aviso = ""
        texto = "O botão abre só a tela de login do cliente, em nova aba. Para entrar, use o usuário de suporte que o cliente liberou. O console registra quem abriu e quando."
    else:
        pilula = ""
        aviso = " aviso"
        texto = "O cliente precisa liberar o acesso de suporte em Configurações › Acesso do suporte Mooduo para o seu usuário entrar. O botão abre só a tela de login, em nova aba; o console registra quem abriu e quando."
    if not pode_abrir:
        botao = c.M('<p class="cd-muted" style="font-size:12px;margin:0">Seu papel abre só as demos. Para entrar na base deste cliente, chame o suporte.</p>')
    elif not sub:
        botao = c.M('<a class="cd-bt sec" href="#" aria-disabled="true">Abrir o login {e}</a>', e=c.ic("ext"))
    else:
        botao = c.M(
            '<form method="post" action="/acesso/{a}" target="_blank" style="display:contents">{b}</form>',
            a=alvo,
            b=c.M('<button class="cd-bt {c}" type="submit">Abrir o login {e}</button>', c="pri" if destaque else "sec", e=c.ic("ext")),
        )
    return c.M(
        '<div class="cd-acesso{av}"><div><b>Base do cliente · {e}</b> {p}</div><p>{t}</p>{b}</div>',
        av=aviso, e=endereco, p=pilula, t=texto, b=botao,
    )

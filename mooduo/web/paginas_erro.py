"""Páginas de erro do Mooduo no estado vazio padrão: ícone de traço, título, dica e botão de ação.

Página autocontida (CSS e JS inline, sem CDN, sem base.html): funciona mesmo quando o banco ou os estáticos estão
fora, e o stub de nuvem usa o mesmo módulo. O ``rid`` (código do erro) aparece na tela para o suporte achar o log.
Sem mascote nem ilustração (regra "sem estética Claude"): o ícone de traço é o mesmo dos estados vazios do ERP.
"""

from __future__ import annotations

import html

# status → (rótulo pequeno, título, texto de apoio, ação principal)
#   ação: "inicio" = link para a página inicial; "tentar" = recarregar a tela
_COPY = {
    400: ("Erro 400 · Pedido inválido", "Esse pedido veio meio torto.",
          "Confere os dados e tenta de novo.", "inicio"),
    403: ("Erro 403 · Acesso negado", "Calma aí! Essa área é só para convidados VIP.",
          "Você ainda não tem o passe. Se acha que deveria ter acesso, fala com quem administra sua conta Mooduo.",
          "inicio"),
    404: ("Erro 404 · Página não encontrada", "Ops! Essa página deu um “duo” e sumiu.",
          "Não encontramos o que você procurava. Pode ser um link antigo ou um endereço digitado com pressa.",
          "inicio"),
    429: ("Erro 429 · Muitas requisições", "Calma, rápido demais!",
          "Respira e tenta de novo em alguns segundos.", "tentar"),
    500: ("Erro 500 · Erro no servidor", "Eita! Nosso servidor tropeçou no próprio cabo.",
          "Já estamos consertando. Nada do que você fez causou isso, e seus dados estão salvos.", "tentar"),
    502: ("Erro 502 · Bad Gateway", "Ops! A ponte caiu no meio do caminho.",
          "O Mooduo está reiniciando ou atualizando e já está voltando. "
          "Isso costuma se resolver sozinho em instantes.", "tentar"),
    503: ("Erro 503 · Em manutenção", "Estamos trocando a lâmpada do servidor.",
          "O Mooduo está voltando já. Voltamos logo, prometemos.", "tentar"),
    504: ("Erro 504 · Tempo esgotado", "A resposta demorou demais.",
          "Tenta de novo em um minutinho.", "tentar"),
}
_SUPORTE = "Se o problema persistir, fale com a equipe Mooduo."

# Ícone de traço por tipo de erro (24×24, traço 1,75, como os estados vazios do ERP)
_ICONES = {
    "busca": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.3-4.3"/><path d="M9.2 9.2a2 2 0 1 1 2.6 2.4c-.5.2-.8.6-.8 1.1"/>'
             '<path d="M11 14.6h.01"/>',
    "cadeado": '<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/><path d="M12 14.5v2"/>',
    "alerta": '<path d="M12 3.5 21.5 20h-19z"/><path d="M12 10v4.5"/><path d="M12 17.3h.01"/>',
    "ponte": '<path d="M9 15l-1.6 1.6a3.5 3.5 0 0 1-5-5L4 10"/><path d="M15 9l1.6-1.6a3.5 3.5 0 0 1 5 5L20 14"/>'
             '<path d="M8 4v2.5M4 8h2.5M16 20v-2.5M20 16h-2.5"/>',
    "relogio": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "ferramenta": '<path d="M14.7 6.3a4 4 0 0 0-5.3 5.3L4 17l3 3 5.4-5.4a4 4 0 0 0 5.3-5.3l-2.4 2.4-2.6-.6-.6-2.6z"/>',
    "info": '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
}


def _icone(nome: str) -> str:
    return ('<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_ICONES[nome]}</svg>')


_CSS = """
:root{--bg:#F5F5F7;--surface:#FFFFFF;--text:#1D1D1F;--muted:#636366;--line:#E1E1E6;--line-strong:#8A8A8E;
  --primary:#0B6B57;--primary-hover:#08513F;--on-primary:#FFFFFF;--focus:#0062CC}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#121214;--surface:#1C1C1E;
  --text:#F5F5F7;--muted:#A1A1A6;--line:#38383A;--line-strong:#636366;--primary:#3FB596;--primary-hover:#5CC7AA;
  --on-primary:#08130F;--focus:#7DB5FF}}
:root[data-theme="dark"]{--bg:#121214;--surface:#1C1C1E;--text:#F5F5F7;--muted:#A1A1A6;--line:#38383A;
  --line-strong:#636366;--primary:#3FB596;--primary-hover:#5CC7AA;--on-primary:#08130F;--focus:#7DB5FF}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:40px 16px;
  background:var(--bg);color:var(--text);font:400 13px/1.5 "Inter",-apple-system,BlinkMacSystemFont,system-ui,"Segoe UI",sans-serif}
main{width:100%;max-width:440px;display:flex;flex-direction:column;align-items:center;text-align:center;gap:6px}
.ic{width:48px;height:48px;color:var(--muted);margin-bottom:8px}
.rotulo{margin:0;font-size:12px;font-weight:600;color:var(--muted)}
h1{margin:4px 0 0;font-size:24px;line-height:1.25;font-weight:600;letter-spacing:-.01em}
.apoio{margin:4px 0 0;font-size:13px;line-height:1.5;color:var(--muted)}
.acoes{margin-top:14px;display:flex;flex-wrap:wrap;gap:8px;justify-content:center}
.botao{display:inline-flex;align-items:center;justify-content:center;height:34px;padding:0 16px;border-radius:4px;
  font-family:inherit;font-size:13px;font-weight:600;text-decoration:none;cursor:pointer;border:1px solid var(--line-strong);
  background:var(--surface);color:var(--text)}
.botao:hover{border-color:var(--text)}
.botao.principal{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}
.botao.principal:hover{background:var(--primary-hover);border-color:var(--primary-hover)}
.botao:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.codigo{display:inline-block;margin-top:18px;padding:4px 10px;border-radius:4px;background:var(--surface);
  border:1px solid var(--line);font:600 13px/1.2 ui-monospace,Menlo,Consolas,monospace;color:var(--muted);user-select:all}
.suporte{margin:14px 0 0;font-size:12px;line-height:1.5;color:var(--muted)}
"""


def error_page(rid: str, status: int = 500, motivo: str = "", tema: str | None = None) -> str:
    """HTML da página de erro. ``rid`` é o código do erro ("-" quando não há requisição registrada).
    ``tema`` é a escolha da pessoa ("light" ou "dark"); sem ela (ou "system") a página segue o sistema."""
    tema_attr = f' data-theme="{tema}"' if tema in ("light", "dark") else ""
    if status in _COPY:
        rotulo, titulo, texto, acao = _COPY[status]
    elif status < 500:  # 4xx sem texto próprio: não é erro do servidor
        rotulo, titulo = f"Erro {status}", "Algo não saiu como esperado."
        texto, acao = "Confere o que você fez e tenta de novo.", "inicio"
    else:
        rotulo, titulo, texto, acao = _COPY[500]
    if status == 403 and motivo:
        texto = motivo  # AccessError e CSRF trazem o motivo específico, que já é mensagem para o usuário
    if status == 404:
        icone = "busca"
    elif status == 403:
        icone = "cadeado"
    elif status == 502:
        icone = "ponte"
    elif status in (429, 504):
        icone = "relogio"
    elif status == 503:
        icone = "ferramenta"
    elif status >= 500:
        icone = "alerta"
    else:
        icone = "info"
    if acao == "tentar":
        botoes = ('<button class="botao principal" type="button" onclick="location.reload()">Tentar novamente</button>'
                  '<a class="botao" href="/">Voltar para o início</a>')
    else:
        botoes = '<a class="botao principal" href="/">Voltar para o início</a>'
    codigo = (f'<div class="codigo">Código: {html.escape(rid)}</div>'
              if rid and rid != "-" else "")
    aviso_suporte = ("Informe este código ao suporte." if rid and rid != "-" and status >= 500 else "")
    # 502/503/504 costumam ser o app reiniciando (deploy): a página se recarrega sozinha até ele voltar.
    # A mesma página, gerada sem código, fica em deploy/erro/ para o proxy servir com o app fora do ar.
    recarrega = ""
    if status in (502, 503, 504):
        recarrega = ('<p class="suporte" id="recarrega">Recarregando automaticamente em '
                     '<span id="segundos">10</span> segundos…</p>\n'
                     '<script>(function(){var s=10,e=document.getElementById("segundos");'
                     'var t=setInterval(function(){s-=1;if(s<=0){clearInterval(t);location.reload();}'
                     'else if(e){e.textContent=s;}},1000);})();</script>')
    return f"""<!doctype html>
<html lang="pt-BR"{tema_attr}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(titulo)} · Mooduo</title>
<style>{_CSS}</style>
</head>
<body data-request-id="{html.escape(rid)}">
<main>
  {_icone(icone)}
  <p class="rotulo">{html.escape(rotulo)}</p>
  <h1>{html.escape(titulo)}</h1>
  <p class="apoio">{html.escape(texto)}</p>
  <div class="acoes">{botoes}</div>
  {codigo}
  <p class="suporte">{html.escape(_SUPORTE)} {html.escape(aviso_suporte)}</p>
  {recarrega}
</main>
</body>
</html>"""

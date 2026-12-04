"""Páginas de erro do Mooduo: a Duca (preguiça que cochilou no ponto) explica o problema com bom humor.

Página autocontida (CSS e JS inline, sem CDN, sem base.html): funciona mesmo quando o banco ou os estáticos estão
fora, e o stub de nuvem usa o mesmo módulo. O ``rid`` (código do erro) aparece na tela para o suporte achar o log.
Textos e direção de arte: ver o conceito "Duca" (pagina-404-mooduo.html).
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
          "Não encontramos o que você procurava. Pode ser um link antigo ou um endereço digitado com pressa. "
          "Relaxa: a Duca já está procurando.", "inicio"),
    429: ("Erro 429 · Muitas requisições", "Calma, rápido demais!",
          "Respira e tenta de novo em alguns segundos.", "tentar"),
    500: ("Erro 500 · Erro no servidor", "Eita! Nosso servidor tropeçou no próprio cabo.",
          "Já estamos consertando. Nada do que você fez causou isso, e seus dados estão salvos.", "tentar"),
    502: ("Erro 502 · Bad Gateway", "Ops! A ponte caiu no meio do caminho.",
          "Nosso servidor não conseguiu falar com o de trás. Isso costuma se resolver sozinho em instantes.",
          "tentar"),
    503: ("Erro 503 · Em manutenção", "Estamos trocando a lâmpada do servidor.",
          "Voltamos logo, prometemos.", "tentar"),
    504: ("Erro 504 · Tempo esgotado", "A resposta demorou tanto que a Duca cochilou de vez.",
          "Tenta de novo em um minutinho.", "tentar"),
}
_SUPORTE = "Se o problema persistir, fale com a equipe Mooduo. Prometemos responder com um meme."

# Acessório da Duca por tipo de erro (desenhado no mesmo viewBox 300×300 do mascote)
_ACESSORIO = {
    "404": '<circle class="tinta" cx="232" cy="200" r="20" fill="none" stroke-width="5"/>'
           '<line class="tinta" x1="246" y1="214" x2="262" y2="232" stroke-width="6" stroke-linecap="round"/>',
    "500": '<path d="M98 112 Q150 40 202 112 Z" fill="#FFD60A" stroke="#E0B500" stroke-width="3"/>'
           '<rect x="92" y="108" width="116" height="9" rx="4" fill="#E0B500"/>',
    "403": '<line x1="236" y1="62" x2="236" y2="104" stroke="#8B6B4A" stroke-width="4"/>'
           '<rect x="216" y="104" width="40" height="22" rx="7" fill="#0A7AFF"/>'
           '<text x="236" y="120" text-anchor="middle" font-size="13" font-weight="700" fill="#FFFFFF">VIP</text>',
    "502": '<path d="M16 262 H118 M182 262 H284" stroke="#8B6B4A" stroke-width="10" stroke-linecap="round"/>'
           '<path d="M124 262 L132 274 L140 262 L148 274 L156 262 L164 274 L176 262" fill="none" '
           'stroke="#7A5C3E" stroke-width="3" stroke-dasharray="2 4"/>',
}


def _duca(acessorio: str) -> str:
    """Mascote em SVG: galho, Duca pendurada de olhos fechados e o acessório do erro (se houver)."""
    return f"""<svg viewBox="0 0 300 300" class="duca" role="img" aria-hidden="true">
  <path d="M0 40 Q150 16 300 46" stroke="#8B6B4A" stroke-width="14" stroke-linecap="round" fill="none"/>
  <g class="balanco">
    <path d="M118 46 Q104 92 124 122" stroke="#7A5C3E" stroke-width="11" fill="none" stroke-linecap="round"/>
    <path d="M182 46 Q196 92 176 122" stroke="#7A5C3E" stroke-width="11" fill="none" stroke-linecap="round"/>
    <ellipse cx="150" cy="196" rx="62" ry="72" fill="#C9B79C"/>
    <ellipse cx="150" cy="208" rx="32" ry="40" fill="#EFE3D0"/>
    <ellipse cx="150" cy="122" rx="50" ry="46" fill="#C9B79C"/>
    <ellipse cx="150" cy="130" rx="34" ry="28" fill="#EFE3D0"/>
    <path d="M126 120 q8 7 16 0" stroke="#3A2E24" stroke-width="3.5" fill="none" stroke-linecap="round"/>
    <path d="M158 120 q8 7 16 0" stroke="#3A2E24" stroke-width="3.5" fill="none" stroke-linecap="round"/>
    <circle cx="120" cy="138" r="6" fill="#F4A6A0" opacity=".6"/>
    <circle cx="180" cy="138" r="6" fill="#F4A6A0" opacity=".6"/>
    <path d="M141 140 q9 6 18 0" stroke="#3A2E24" stroke-width="3" fill="none" stroke-linecap="round"/>
    <ellipse cx="150" cy="130" rx="5" ry="3.5" fill="#3A2E24"/>
    {acessorio}
  </g>
  <text class="zz" x="200" y="70" font-size="26" font-weight="700">z</text>
  <text class="zz z2" x="222" y="52" font-size="20" font-weight="700">z</text>
</svg>"""


_CSS = """
:root{--bg:#F5F5F7;--surface:#FFFFFF;--text:#1D1D1F;--muted:#636366;--accent:#0A7AFF;--line:#E1E1E6;
  --fur:#C9B79C;--fur-claro:#EFE3D0;--tinta:#3A2E24}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#121214;--surface:#1C1C1E;
  --text:#F5F5F7;--muted:#A1A1A6;--line:#38383A;--fur:#A8967C;--fur-claro:#D9C7AC;--tinta:#F5F5F7}}
:root[data-theme="dark"]{--bg:#121214;--surface:#1C1C1E;--text:#F5F5F7;--muted:#A1A1A6;--line:#38383A;
  --fur:#A8967C;--fur-claro:#D9C7AC;--tinta:#F5F5F7}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:40px 16px;
  background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Inter",system-ui,"Segoe UI",sans-serif}
main{width:100%;max-width:440px;text-align:center}
.duca{display:block;width:240px;height:240px;margin:0 auto}
.balanco{transform-origin:150px 40px;animation:balanco 4s ease-in-out infinite}
@keyframes balanco{0%,100%{transform:rotate(-4deg)}50%{transform:rotate(4deg)}}
.zz{fill:var(--accent);opacity:0;animation:zz 3.2s ease-in infinite}
.zz.z2{animation-delay:1.1s}
@keyframes zz{0%{transform:translate(0,0);opacity:0}40%{opacity:1}100%{transform:translate(12px,-26px);opacity:0}}
.rotulo{margin:24px 0 0;font-size:13px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--accent)}
h1{margin:8px 0 0;font-size:28px;line-height:1.2;font-weight:700;letter-spacing:-.02em}
.apoio{margin:12px 0 0;font-size:16px;line-height:1.5;color:var(--muted)}
.duca .tinta{stroke:var(--tinta)}
.acoes{margin-top:28px;display:flex;flex-wrap:wrap;gap:12px;justify-content:center}
.botao{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 22px;border-radius:999px;
  font-family:inherit;font-size:15px;font-weight:600;text-decoration:none;cursor:pointer;border:1px solid var(--line);background:var(--surface);
  color:var(--text);transition:transform .15s cubic-bezier(.25,.1,.25,1)}
.botao:active{transform:scale(.97)}
.botao.principal{background:var(--accent);border-color:var(--accent);color:#FFFFFF}
.botao.fuga{transition:transform .35s cubic-bezier(.34,1.56,.64,1)}
.codigo{display:inline-block;margin-top:24px;padding:6px 12px;border-radius:8px;background:var(--surface);
  border:1px solid var(--line);font:600 14px/1.2 ui-monospace,Menlo,Consolas,monospace;color:var(--muted);user-select:all}
.suporte{margin:20px 0 0;font-size:14px;line-height:1.5;color:var(--muted)}
.toast{position:fixed;left:50%;bottom:24px;transform:translate(-50%,16px);opacity:0;padding:12px 18px;border-radius:16px;
  background:var(--surface);color:var(--text);border:1px solid var(--line);font-size:14px;font-weight:500;
  box-shadow:0 8px 24px rgba(0,0,0,.12);transition:opacity .3s,transform .35s cubic-bezier(.34,1.56,.64,1);
  max-width:calc(100% - 32px)}
.toast.on{opacity:1;transform:translate(-50%,0)}
@media (prefers-reduced-motion: reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
"""

_JS = """
(function(){
  var toast=document.getElementById('toast'),tt;
  function avisar(m){toast.textContent=m;toast.classList.add('on');clearTimeout(tt);
    tt=setTimeout(function(){toast.classList.remove('on')},2800);}
  var duca=document.getElementById('duca'),cliques=0;
  if(duca)duca.addEventListener('click',function(){cliques++;
    if(cliques===5)avisar('Duca acordou! Ela estava só de olhos fechados, pensando.');});
  var fuga=document.getElementById('fuga'),fugas=0;
  if(fuga){
    if(matchMedia('(pointer: fine)').matches)fuga.addEventListener('mouseenter',function(){
      if(fugas>=3)return;fugas++;
      fuga.style.transform='translate('+Math.round(Math.random()*160-80)+'px,'+Math.round(Math.random()*40-20)+'px)';
      if(fugas===3)setTimeout(function(){avisar('Tá bom, você venceu. Pode clicar em qualquer coisa.')},400);});
    fuga.addEventListener('click',function(){avisar('Eu avisei! Use o botão “Voltar para o início”.')});
  }
})();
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
        acessorio = _ACESSORIO["404"]
    elif status == 403:
        acessorio = _ACESSORIO["403"]
    elif status == 502:
        acessorio = _ACESSORIO["502"]
    elif status >= 500:
        acessorio = _ACESSORIO["500"]
    else:
        acessorio = ""
    if status == 404:
        botoes = ('<a class="botao principal" href="/">Voltar para o início</a>'
                  '<button id="fuga" class="botao fuga" type="button">Não clique aqui</button>')
    elif acao == "tentar":
        botoes = ('<button class="botao principal" type="button" onclick="location.reload()">Tentar novamente</button>'
                  '<a class="botao" href="/">Voltar para o início</a>')
    else:
        botoes = '<a class="botao principal" href="/">Voltar para o início</a>'
    codigo = (f'<div class="codigo">Código: {html.escape(rid)}</div>'
              if rid and rid != "-" else "")
    aviso_suporte = ("Informe este código ao suporte." if rid and rid != "-" and status >= 500 else "")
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
  <button id="duca" type="button" aria-label="Acordar a Duca" style="background:none;border:0;padding:0;cursor:pointer">{_duca(acessorio)}</button>
  <p class="rotulo">{html.escape(rotulo)}</p>
  <h1>{html.escape(titulo)}</h1>
  <p class="apoio">{html.escape(texto)}</p>
  <div class="acoes">{botoes}</div>
  {codigo}
  <p class="suporte">{html.escape(_SUPORTE)} {html.escape(aviso_suporte)}</p>
</main>
<div id="toast" class="toast" role="status"></div>
<script>{_JS}</script>
</body>
</html>"""

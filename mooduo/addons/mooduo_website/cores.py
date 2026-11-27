"""Cores finais do site: o tema do site combinado com as cores da empresa.

Com a paleta "empresa" (padrão dos sites novos), a primária e a secundária são as mesmas dos documentos
(Configurações › Layout de documentos: ``report_cor_primaria`` e ``report_cor_secundaria``, com herança da matriz).
Assim, mudar a cor da empresa muda o site e os documentos juntos, sem republicar nada.
"""

from __future__ import annotations

from .blocos import PALETA_EMPRESA, paleta, tema_limpo
from .servico_erro import SiteErro


def _rgb(cor: str) -> tuple[int, int, int]:
    n = (cor or "#000000").lstrip("#")
    return int(n[0:2], 16), int(n[2:4], 16), int(n[4:6], 16)


def misturar(cor: str, outra: str, peso: float) -> str:
    """``peso`` de ``cor`` sobre ``outra`` (0 a 1), em #rrggbb."""
    a, b = _rgb(cor), _rgb(outra)
    return "#" + "".join(f"{round(x * peso + y * (1 - peso)):02x}" for x, y in zip(a, b))


def tinta(cor: str) -> str:
    """Texto legível em cima da cor: branco ou grafite (mesma regra dos documentos)."""
    r, g, b = _rgb(cor)
    return "#1c1c1c" if (r * 299 + g * 587 + b * 114) / 1000 > 160 else "#ffffff"


def cores_da_empresa(env) -> dict | None:
    """Primária e secundária do layout de documentos da empresa ativa (ou da matriz). None se não der para ler."""
    try:
        from mooduo.addons.mooduo_settings.relatorio import layout_efetivo

        lay = layout_efetivo(env)
    except Exception:
        return None
    return {"primaria": lay["cor_primaria"], "secundaria": lay["cor_secundaria"], "empresa": lay.get("empresa") or {}}


def tema_css(env, tema) -> dict:
    """Variáveis --site-* que o site_publico.html escreve no :root."""
    try:
        limpo = tema_limpo(tema if isinstance(tema, dict) else {})
    except SiteErro:
        limpo = tema_limpo({})
    cores = {k: limpo[k] for k in ("primaria", "secundaria", "superficie", "texto", "fundo")}
    if limpo["paleta"] == PALETA_EMPRESA:
        empresa = cores_da_empresa(env) if env is not None else None
        base = empresa or paleta("mata")
        cores["primaria"] = base["primaria"].lower()
        cores["secundaria"] = base["secundaria"].lower()
        cores["superficie"] = misturar(cores["primaria"], cores["fundo"], 0.06)
    cores["primaria_escura"] = misturar(cores["primaria"], "#000000", 0.82)
    cores["primaria_suave"] = misturar(cores["primaria"], cores["fundo"], 0.12)
    cores["secundaria_suave"] = misturar(cores["secundaria"], cores["fundo"], 0.14)
    cores["tinta"] = tinta(cores["primaria"])
    cores["tinta_secundaria"] = tinta(cores["secundaria"])
    cores["linha"] = misturar(cores["texto"], cores["fundo"], 0.12)
    cores["suave"] = misturar(cores["texto"], cores["fundo"], 0.68)
    return {**cores, "paleta": limpo["paleta"], "raio": limpo["raio"], "fonte_nome": limpo["fonte"],
            "whatsapp": limpo.get("whatsapp") or ""}

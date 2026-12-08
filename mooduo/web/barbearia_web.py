"""Barbearia: painel inicial do aplicativo (``/barbearia``). Só existe com o módulo ``mooduo_barbearia`` instalado.

Aqui também ficam os textos da tela que não estão numa visão (título, vazio, botões), por ramo (``records.RAMO_CFG``):
o Serviços liga os textos comuns de salão e barbearia (``servico_web._ligar_ramo_atendimento``) e esta função troca, só
na barbearia, o que é do salão ("da cliente", "escova, coloração", "cadeira ou sala"). As telas (campos, colunas,
impressão) vêm de ``mooduo_barbearia/views/barbearia_views.xml``. "Profissional" fica como está.
"""

from .painel_ramo import criar_router

router = criar_router("barbearia")

TEXTOS_BARBEARIA = {
    "svc.ordem": {
        "empty_text": "Abra o atendimento do cliente (ou gere pela agenda), lance os serviços e os produtos e receba pela fatura de cliente.",
    },
    "svc.tipo": {
        "empty_text": "Cada serviço (corte, barba, navalha…) define a duração na agenda, o fluxo e a comissão.",
    },
    "svc.recurso": {
        "title": "Cadeiras", "one": "cadeira", "plural": "cadeiras", "female": True,
        "new_label": "Cadastrar cadeira",
        "empty_text": "Cada cadeira vira uma coluna da agenda.",
    },
}


def _ligar_ramo() -> None:
    """Depois dos textos comuns de salão e barbearia: a importação do ``servico_web`` roda ``_ligar_ramo_atendimento``
    (que monta ``RAMO_CFG["barbearia"]`` do zero); só então os textos da barbearia entram por cima."""
    from . import servico_web  # noqa: F401  (garante a ordem: textos comuns primeiro)
    from .records import RAMO_CFG

    cfg = RAMO_CFG.setdefault("barbearia", {})
    for modelo, valores in TEXTOS_BARBEARIA.items():
        cfg.setdefault(modelo, {}).update(valores)


_ligar_ramo()

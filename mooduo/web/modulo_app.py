"""Liga a grade e as rotas de um módulo sob demanda sem editar ``app.py``.

``app.py`` é protegido (plano do site, seção 12.3). O módulo, ao ser importado, inclui o
próprio roteador e a entrada da grade. O processo só importa o ``models`` dos módulos
instalados; a guarda de "não instalado" e a de "desligado na empresa" continuam valendo.
"""

from __future__ import annotations

_ligados: set[str] = set()


def ligar(modulo: str, router, app_def: dict) -> None:
    if modulo in _ligados:
        return
    from fastapi import Depends

    from mooduo.web.app import APPS, ROTAS_SOB_DEMANDA, _exigir_modulo, app

    if not any(a.get("module") == modulo for a in APPS):
        idx = next((i for i, a in enumerate(APPS) if a.get("key") == "apps"), len(APPS))
        APPS.insert(idx, app_def)
    # Lista vazia: o ``carregar_rotas`` não tenta importar um ``*_web`` pelo nome.
    # A presença na chave faz o middleware responder 404 quando o módulo não está instalado.
    ROTAS_SOB_DEMANDA.setdefault(modulo, [])
    app.include_router(router, dependencies=[Depends(_exigir_modulo(modulo))])
    _ligados.add(modulo)

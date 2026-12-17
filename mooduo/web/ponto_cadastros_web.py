"""Cadastros do ponto (jornadas e vínculos) nas telas padrão de lista, kanban, painel e formulário.

Só existe com o módulo ``mooduo_ponto`` instalado e ligado para a empresa. As rotas são as genéricas de ``records``
(``/x/ponto.jornada`` e ``/x/ponto.vinculo``); aqui ficam só o título, o menu e a permissão. Quem cadastra e altera é
administrador (RH), como nos métodos de entrega.
"""

from __future__ import annotations

from fastapi import APIRouter

from .records import CONFIG as _RECORDS_CONFIG  # noqa: E402
from .records import _admin_cfg  # noqa: E402

# Sem rotas próprias: as telas são as genéricas de records. O router existe só para o carregamento das rotas do módulo.
router = APIRouter()

if "ponto.jornada" not in _RECORDS_CONFIG:
    _cfg_jornada = _admin_cfg(
        "/x/ponto.jornada", "Jornadas", "jornada", "jornadas", "Cadastrar jornada", female=True,
        empty_text="Cadastre a jornada de trabalho (carga diária e tolerâncias). Depois, vincule os funcionários.",
        archive_one="não pode mais ser usada em novos vínculos; os vínculos já existentes continuam iguais.",
        archive_many="As jornadas selecionadas não podem mais ser usadas em novos vínculos.")
    _cfg_jornada.update({"app": "ponto", "breadcrumb_root": ("Ponto", "/ponto")})
    _RECORDS_CONFIG["ponto.jornada"] = _cfg_jornada

if "ponto.vinculo" not in _RECORDS_CONFIG:
    _cfg_vinculo = _admin_cfg(
        "/x/ponto.vinculo", "Vínculos de ponto", "vínculo", "vínculos", "Cadastrar vínculo",
        empty_text="Vincule cada funcionário à jornada dele. Sem vínculo ativo, o funcionário não consegue bater o ponto.",
        archive_one="deixa de bater ponto nesta empresa a partir de agora; as marcações anteriores continuam guardadas.",
        archive_many="Os funcionários selecionados deixam de bater ponto nesta empresa; as marcações anteriores continuam guardadas.")
    _cfg_vinculo.update({"app": "ponto", "breadcrumb_root": ("Ponto", "/ponto")})
    _RECORDS_CONFIG["ponto.vinculo"] = _cfg_vinculo

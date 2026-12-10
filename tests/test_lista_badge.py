"""Listas: a coluna de situação sai como etiqueta colorida (widget badge), com tom para cada valor."""

from __future__ import annotations

from pathlib import Path

import mooduo
from mooduo.views import file_views, parse_arch
from mooduo.web.renderer import _BADGE_TONE

SITUACAO = ("estado", "situacao", "status", "situacao_id")
# widgets próprios que já pintam a situação
WIDGETS_OK = {"badge", "situacao", "manifestacao"}


def _listas():
    for v in file_views(Path(mooduo.__file__).parent / "addons"):
        if v.inherit:
            continue
        root = parse_arch(v.arch)
        if root.tag == "list":
            yield v, root


def test_coluna_de_situacao_e_etiqueta():
    sem = []
    for v, root in _listas():
        for f in root.iter("field"):
            if f.get("name") in SITUACAO and f.get("widget") not in WIDGETS_OK:
                sem.append(f"{v.xml_id}:{f.get('name')}")
    assert not sem, f"coluna de situação sem etiqueta: {sem}"


def test_valores_das_situacoes_tem_cor():
    from mooduo.orm.registry import registry
    import importlib

    for mod in ("mooduo_escrituracao", "mooduo_fatura", "mooduo_frete", "mooduo_pos_restaurant", "mooduo_service",
                "mooduo_email", "mooduo_locacao"):
        importlib.import_module(f"mooduo.addons.{mod}.models")
    for model, campo in (("escrituracao.geracao", "status"), ("fin.movimento", "estado"), ("frete.viagem", "estado"),
                         ("frete.conhecimento", "estado"), ("rest.comanda", "estado"), ("svc.agendamento", "estado"),
                         ("email.mensagem", "estado"), ("loc.bem", "situacao"), ("loc.contrato", "estado")):
        for valor, _rot in registry.get(model)._fields[campo].selection:
            assert valor in _BADGE_TONE, f"{model}.{campo}={valor} sem cor"

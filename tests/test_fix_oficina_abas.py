"""Salão e barbearia não mostram as abas Checklist e Recebimento da OS da oficina (sobra da separação do app Oficina)."""

from __future__ import annotations

import pytest

from mooduo.views import all_views, resolve


def _arch(conn, modelo, tipo, xml_id, ramo):
    inst = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    root, _p, _e = resolve(conn, modelo, tipo, views=all_views(conn, installed=inst), ramo=ramo, xml_id=xml_id)
    return root


def _paginas(conn, ramo):
    return {p.get("name") for p in _arch(conn, "svc.ordem", "form", "mooduo_service.ordem_form", ramo).iter("page")}


def _campos(root):
    return {f.get("name") for f in root.iter("field")}


@pytest.mark.parametrize("ramo", ["salao", "barbearia"])
def test_os_do_salao_e_da_barbearia_sem_checklist_nem_recebimento(conn, ramo):
    paginas = _paginas(conn, ramo)
    assert "checklist" not in paginas and "recebimento" not in paginas
    assert {"orcamento", "linha_tempo", "outros"} <= paginas                      # o resto da comanda segue igual
    campos = _campos(_arch(conn, "svc.ordem", "form", "mooduo_service.ordem_form", ramo))
    assert "check_ids" not in campos and "recado_caixa" not in campos and "valor_entrada" not in campos


@pytest.mark.parametrize("ramo", ["oficina", "petshop"])
def test_oficina_e_petshop_mantem_checklist_e_recebimento(conn, ramo):
    paginas = _paginas(conn, ramo)
    assert "checklist" in paginas and "recebimento" in paginas


@pytest.mark.parametrize("ramo", ["salao", "barbearia"])
def test_tipo_de_servico_do_salao_sem_checklist_obrigatorio(conn, ramo):
    form = _arch(conn, "svc.tipo", "form", "mooduo_service.tipo_form", ramo)
    lista = _arch(conn, "svc.tipo", "list", "mooduo_service.tipo_list", ramo)
    assert "exige_checklist" not in _campos(form) and "exige_checklist" not in _campos(lista)


def test_tipo_de_atendimento_da_oficina_ainda_tem_checklist_obrigatorio(conn):
    assert "exige_checklist" in _campos(_arch(conn, "svc.tipo", "form", "mooduo_service.tipo_form", "oficina"))

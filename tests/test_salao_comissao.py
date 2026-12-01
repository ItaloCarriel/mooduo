"""SM-43: comissão só do gerente e do administrador no salão; campos de oficina fora das escolhas da lista."""

from __future__ import annotations

import pytest

from mooduo import db
from mooduo.addons.mooduo_service.servico import OsErro
from mooduo.orm import Environment, Filter
from mooduo.views import resolve
from mooduo.web.renderer import podar_grupos


def _como(env, usuario):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=usuario.id, company_id=env.company_id, company_ids=list(env.company_ids),
                    node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


def _usuario(env, login, grupo_nome):
    u = env["core.user"].create({"login": login, "nome": login.title(), "company_ids": [env.company_id],
                                 "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
    env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (u.id,))
    gid = env.conn.execute("SELECT id FROM acesso_grupo WHERE categoria = 'salao' AND nome = %s", (grupo_nome,)).fetchone()[0]
    env.conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s, %s)", (gid, u.id))
    return u


@pytest.fixture
def salao(make_env):
    from mooduo.addons.mooduo_salao import acesso as AC
    from mooduo.addons.mooduo_salao import servicos as SA
    from mooduo.addons.mooduo_settings import acesso_padrao as AP
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": "salao"})
        AP.garantir(env.conn, [("servicos", "Serviços")])
        AC.garantir(env.conn)
        SA.garantir_servicos(env)
        yield env


def _func(env, **kw):
    return env["core.parceiro"].create({"nome": "Ana Cabeleireira", "tipo_pessoa": "fisica", "eh_funcionario": True, **kw})


def test_recepcao_e_profissional_nao_gravam_comissao_do_funcionario(salao):
    env = salao
    ana = _func(env, comissao_extra_servico=30)
    rec, prof, ger = (_usuario(env, "rec.cm", "Recepção"), _usuario(env, "pro.cm", "Profissional"),
                      _usuario(env, "ger.cm", "Gerente"))
    for quem in (rec, prof):
        e = _como(env, quem)
        with pytest.raises(OsErro, match="Só o gerente"):
            e["core.parceiro"].browse([ana.id]).write({"comissao_extra_servico": 50})
        with pytest.raises(OsErro, match="Só o gerente"):
            e["core.parceiro"].create({"nome": "Outra", "tipo_pessoa": "fisica", "comissao_extra_venda": 5})
        e["core.parceiro"].browse([ana.id]).write({"comissao_extra_servico": 30, "cargo": "Cabeleireira"})   # igual: passa
    _como(env, ger)["core.parceiro"].browse([ana.id]).write({"comissao_extra_servico": 40})
    assert env["core.parceiro"].browse([ana.id]).comissao_extra_servico == 40
    env["core.parceiro"].browse([ana.id]).write({"comissao_extra_venda": 8})                # administrador/sistema


def test_recepcao_nao_grava_comissao_da_linha_mas_a_regra_sim(salao):
    env = salao
    ana = _func(env, comissao_extra_servico=30)
    cli = env["core.parceiro"].create({"nome": "Maria", "tipo_pessoa": "fisica", "eh_cliente": True})
    tipo = env["svc.tipo"].search(Filter.eq("codigo", "salao_escova"), limit=1)
    produto = env["core.produto"].create({"sku": "SRV-CM", "nome": "Escova", "preco_base": 50, "mao_de_obra": True})
    rec, ger = _usuario(env, "rec2.cm", "Recepção"), _usuario(env, "ger2.cm", "Gerente")
    e = _como(env, rec)
    os_ = e["svc.ordem"].create({"parceiro_id": cli.id, "tipo_id": tipo.id, "funcionario_id": ana.id})
    base = {"ordem_id": os_.id, "tipo": "servico", "produto_id": produto.id, "quantidade": 1, "preco_unitario": 50}
    with pytest.raises(OsErro, match="Só o gerente"):
        e["svc.item"].create({**base, "comissao_percentual": 90})
    item = e["svc.item"].create(base)
    with pytest.raises(OsErro, match="Só o gerente"):
        item.write({"comissao_percentual": 15})
    item.write({"comissao_percentual": 0, "quantidade": 2})                                   # reenvio do mesmo valor passa
    from mooduo.addons.mooduo_service.servico import lancar_comissao

    lancar_comissao(e, os_)                                                                  # a regra copia do cadastro
    assert env["svc.item"].browse([item.id]).comissao_percentual == 30
    _como(env, ger)["svc.item"].browse([item.id]).write({"comissao_percentual": 12})
    assert env["svc.item"].browse([item.id]).comissao_percentual == 12


def test_outros_ramos_continuam_como_eram(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": "oficina"})
        u = env["core.user"].create({"login": "any.cm", "nome": "Any", "company_ids": [env.company_id],
                                     "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
        e = _como(env, u)
        func = e["core.parceiro"].create({"nome": "Mecânico", "tipo_pessoa": "fisica", "comissao_extra_servico": 7})
        assert func.comissao_extra_servico == 7


def _arch(env, modelo, tipo, quem):
    root, _p, _e = resolve(env.conn, modelo, tipo, ramo="salao", xml_id="mooduo_service.ordem_form" if modelo == "svc.ordem" else None)
    from mooduo.web.renderer import perfil_do_env

    return podar_grupos(root, perfil_do_env(_como(env, quem) if quem else env))


def _col(root, nome):
    return [f for f in root.iter("field") if f.get("name") == nome]


def test_formularios_mostram_comissao_so_para_leitura_a_quem_nao_grava(salao):
    env = salao
    rec, ger = _usuario(env, "rec3.cm", "Recepção"), _usuario(env, "ger3.cm", "Gerente")
    so_le = _col(_arch(env, "svc.ordem", "form", rec), "comissao_percentual")
    assert len(so_le) == 1 and so_le[0].get("readonly") == "1"
    edita = _col(_arch(env, "svc.ordem", "form", ger), "comissao_percentual")
    assert len(edita) == 1 and edita[0].get("readonly") is None
    func_rec = _arch(env, "core.parceiro", "form", rec)
    for campo in ("comissao_extra_servico", "comissao_extra_venda", "meta_comissao", "comissionado"):
        cols = _col(func_rec, campo)
        assert len(cols) == 1 and cols[0].get("readonly") == "1", campo
    func_ger = _arch(env, "core.parceiro", "form", ger)
    assert all(_col(func_ger, c)[0].get("readonly") is None for c in ("comissao_extra_servico", "comissao_extra_venda"))
    assert len(_col(_arch(env, "svc.ordem", "form", None), "comissao_percentual")) == 1       # sistema: edita


def test_grupos_com_sem_comissao_valem_para_quem_grava():
    from mooduo.web.renderer import tem_grupos

    assert tem_grupos("comissao", {"comissao": True}) and not tem_grupos("sem_comissao", {"comissao": True})
    assert tem_grupos("sem_comissao", {"comissao": False}) and not tem_grupos("comissao", {"comissao": False})
    assert tem_grupos("comissao", {})                                              # perfil antigo, sem a chave: como era


def test_lista_do_salao_sem_campos_de_oficina_nas_escolhas(salao):
    from mooduo.web import io_dados
    from mooduo.web.busca_avancada import campos_filtro, campos_fora_do_ramo, completar_campos, dados_filtro
    from mooduo.orm import registry
    from mooduo.web.renderer import SearchSpec

    env = salao
    fora = campos_fora_do_ramo("svc.ordem", "salao")
    assert {"placa", "numero_serie", "equipamento", "veiculo_id", "renavam", "selo"} <= fora
    assert campos_fora_do_ramo("svc.ordem", "oficina") == frozenset() == campos_fora_do_ramo("svc.ordem", "")
    assert campos_fora_do_ramo("svc.ordem", "barbearia") == fora
    cls = registry.get("svc.ordem")
    nomes = {c["n"] for c in campos_filtro(cls, fora)}
    assert not nomes & fora and {"nome", "estado", "data_entrada"} <= nomes
    assert "placa" in {c["n"] for c in campos_filtro(cls)}                         # na oficina continua
    assert "placa" not in dados_filtro(cls, fora)
    arv = {n["path"]: n for n in io_dados.arvore(cls, fora)}
    assert not set(arv) & fora and "nome" in arv
    assert "parceiro_id/placa" not in {c["path"] for c in arv["parceiro_id"]["children"]}
    root, _p, _e = resolve(env.conn, "svc.ordem", "search", ramo="salao")
    spec = SearchSpec(root, cls)
    completar_campos(env, spec, "svc.ordem")
    campos = {n for n, _l, _d in spec.campos}
    assert "placa" not in campos and "numero_serie" not in campos and "nome" in campos



"""RLS por empresa nas tabelas de Serviços, Restaurante e Pet shop (auditoria de 24/11/2026, achado A3).

O ORM já filtra por empresa (``_company_scoped``); o RLS do PostgreSQL é a segunda barreira (decisão D4 da
arquitetura): mesmo um SQL escrito à mão não enxerga dados de outra empresa.
"""

from __future__ import annotations

import pytest

# Tabelas com company_id que ficam sem RLS de propósito, cada uma com o motivo.
SEM_RLS_DE_PROPOSITO = {
    "core_user": "login e sessão leem o usuário antes de existir empresa na transação",
    "core_user_company": "lida no login para montar as empresas permitidas",
    "core_compartilhamento": "é consultada pelas próprias políticas de compartilhamento",
    "mooduo_log_erro": "o registro de erro grava de qualquer lugar, inclusive sem empresa (só administrador vê)",
    "sync_node_company": "define as empresas do nó antes de qualquer contexto",
    "studio_cron": "o agendador lê as ações de todas as empresas e abre um env por empresa",
    "site_endereco": "o site público acha a empresa pelo endereço antes de saber qual é",
    "petshop_link_curto": "o tutor abre /t/<código> sem login: a rota acha a empresa pelo código aleatório antes de saber qual é (como site_endereco)",
    "core_company_module": "a guarda das rotas lê os módulos da empresa ativa antes de abrir o contexto dela (como core_company)",
}

NOVAS = {
    "svc_situacao", "svc_transicao", "svc_equipamento", "svc_veiculo_fabricante", "svc_veiculo_marca",
    "svc_veiculo_modelo", "svc_veiculo", "svc_veiculo_km", "svc_ativo", "svc_tipo", "svc_aprovacao", "svc_evento",
    "svc_recurso", "svc_agendamento", "svc_ordem_tecnico", "svc_apontamento", "svc_anexo", "svc_papel",
    "svc_notificacao", "svc_checklist", "svc_ordem", "svc_item", "svc_ordem_check", "svc_ativo_tipo",
    "svc_ativo_atributo",
    "rest_area", "rest_categoria", "rest_grupo_mod", "rest_modificador", "rest_item", "rest_item_grupo",
    "rest_item_midia", "rest_mesa", "rest_comanda", "rest_comanda_item", "rest_pagamento", "rest_ifood_pedido",
    "rest_ifood_evento", "rest_terminal_op",
    "petshop_vacina", "petshop_pacote", "petshop_pacote_venda", "petshop_pacote_uso", "petshop_termo",
    "petshop_documento",
}


def _tabelas_com_empresa(conn) -> dict[str, tuple[bool, bool]]:
    rows = conn.execute(
        """SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
             FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname NOT LIKE 'x\\_%'
              AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                           AND a.attname = 'company_id' AND NOT a.attisdropped)""").fetchall()
    return {r[0]: (r[1], r[2]) for r in rows}


def test_toda_tabela_com_empresa_tem_rls_ou_motivo_registrado(conn):
    tabelas = _tabelas_com_empresa(conn)
    sem = sorted(t for t, (rls, _force) in tabelas.items() if not rls and t not in SEM_RLS_DE_PROPOSITO)
    assert sem == [], f"tabelas com company_id sem RLS (crie a política ou registre o motivo): {sem}"


def test_tabelas_de_servicos_restaurante_e_petshop_tem_rls_forcado(conn):
    tabelas = _tabelas_com_empresa(conn)
    faltando = sorted(t for t in NOVAS if t in tabelas and tabelas[t] != (True, True))
    assert faltando == []


def _contar(conn, tabela: str, empresas: list) -> int:
    conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                 ("{" + ",".join(str(c) for c in empresas) + "}",))
    return conn.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0]  # noqa: S608 — nome fixo do teste


@pytest.mark.parametrize("modelo,tabela,vals", [
    ("rest.area", "rest_area", {"nome": "Varanda do teste RLS"}),
    ("svc.recurso", "svc_recurso", {"codigo": "RLS1", "nome": "Box do teste RLS"}),
    ("petshop.pacote", "petshop_pacote", {"nome": "Pacote do teste RLS", "sessoes": 4}),
])
def test_outra_empresa_nao_enxerga_o_registro_nem_por_sql(make_env, companies, modelo, tabela, vals):
    with make_env("B") as env:
        rec = env[modelo].create(vals)
        a, b = companies["A"], companies["B"]
        sql_um = f"SELECT count(*) FROM {tabela} WHERE id = %s"  # noqa: S608 — nome fixo do teste
        _contar(env.conn, tabela, [b])
        assert env.conn.execute(sql_um, (rec.id,)).fetchone()[0] == 1
        _contar(env.conn, tabela, [a])
        assert env.conn.execute(sql_um, (rec.id,)).fetchone()[0] == 0
        _contar(env.conn, tabela, [])
        assert env.conn.execute(sql_um, (rec.id,)).fetchone()[0] == 0


def test_nao_grava_registro_em_empresa_fora_do_contexto(make_env, companies):
    import psycopg

    with make_env("A") as env:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with env.conn.transaction():
                env.conn.execute(
                    "INSERT INTO rest_area (id, company_id, nome, sequencia, ativo) VALUES (gen_random_uuid(), %s, 'x', 1, true)",
                    (companies["B"],))


def test_tipo_de_ativo_padrao_do_sistema_vale_para_todas(make_env, companies):
    with make_env("A") as env:
        padrao = _contar(env.conn, "svc_ativo_tipo WHERE company_id IS NULL", [companies["A"]])
        assert padrao == _contar(env.conn, "svc_ativo_tipo WHERE company_id IS NULL", [companies["B"]])


def test_papel_do_servico_e_lido_fora_de_um_env(conn, make_env, companies):
    """O menu e o app do técnico leem o papel numa conexão solta; com RLS, o papel continua aparecendo."""
    from mooduo.addons.mooduo_service.acesso import papel_do_usuario

    uid = conn.execute("SELECT id FROM core_user WHERE NOT is_admin AND company_id = %s LIMIT 1",
                       (companies["A"],)).fetchone()
    if not uid:
        pytest.skip("sem usuário comum na empresa A")
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM svc_papel WHERE user_id = %s", (uid[0],))
        env.conn.execute(
            "INSERT INTO svc_papel (id, company_id, user_id, papel, ativo) VALUES (gen_random_uuid(), %s, %s, 'gerente', true)",
            (companies["A"], uid[0]))
    try:
        assert papel_do_usuario(conn, uid[0], companies["A"]) == ("gerente", None)
        assert papel_do_usuario(conn, uid[0], companies["B"]) == ("atendente", None)
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM svc_papel WHERE user_id = %s", (uid[0],))

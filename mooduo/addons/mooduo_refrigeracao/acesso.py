"""Perfis de equipe da refrigeração: Balcão, Técnico e Gerente. Grupos de acesso comuns, o administrador cria outros.

Como na oficina, no salão e na barbearia: o perfil restringe quando a pessoa sai do grupo "Usuário" do Serviços (que dá
tudo a quem está nele). Não restringe o cadastro de parceiro, que é compartilhado com outros módulos.

O menu "Cadastros" do aplicativo Refrigeração (tipos de atendimento, situações, checklist, recursos da agenda,
equipamentos dos clientes e acessos) só aparece para o gerente e o administrador (``menus_do_papel``).
"""

from __future__ import annotations

LER, ALTERAR, CRIAR, TUDO = (1, 0, 0, 0), (1, 1, 0, 0), (1, 1, 1, 0), (1, 1, 1, 1)

MODELOS_SERVICOS = ["svc.agendamento", "svc.ordem", "svc.item", "svc.ordem_tecnico", "svc.recurso", "svc.tipo",
                    "svc.situacao"]
# Equipamentos (ativos), checklist e apontamentos ficam sem permissão cadastrada (abertos aos usuários internos), como já
# eram no Serviços: cadastrar permissão para eles aqui fecharia esses cadastros para todo usuário fora dos grupos.

PAPEIS = {
    "Balcão": (11, "Recebe o equipamento, abre a OS, monta o orçamento e agenda. Cadastra clientes e equipamentos.", {
        "svc.agendamento": TUDO, "svc.ordem": CRIAR, "svc.item": CRIAR, "svc.ordem_tecnico": CRIAR,
        "svc.recurso": LER, "svc.tipo": LER, "svc.situacao": LER}),
    "Técnico": (12, "Vê a agenda e as OS, lança peças, gás, serviços, horas e o checklist do equipamento.", {
        "svc.agendamento": LER, "svc.ordem": ALTERAR, "svc.item": CRIAR, "svc.ordem_tecnico": ALTERAR,
        "svc.recurso": LER, "svc.tipo": LER, "svc.situacao": LER}),
    "Gerente": (15, "Tudo da refrigeração: OS, agenda e os cadastros (tipos de atendimento, situações, checklist).", {
        m: TUDO for m in MODELOS_SERVICOS}),
}
CATEGORIA = "refrigeracao"

# menus do aplicativo que só o gerente e o administrador veem
MENUS_SO_GERENTE = {"Cadastros"}
# grupos que valem como gerente (além do administrador do sistema e do papel "gerente" em Acesso aos serviços)
GRUPOS_GERENTE = ((CATEGORIA, "Gerente"), (CATEGORIA, "Administrador"), ("servicos", "Administrador"))


def garantir(conn) -> dict:
    """Cria os perfis da refrigeração (uma vez). Idempotente: o que o administrador ajustou não é refeito."""
    from ..mooduo_settings.acesso_padrao import _dar_a_todos, _grupo, _permissoes

    feitos = {"perfis": []}
    usuario = conn.execute("SELECT id FROM acesso_grupo WHERE categoria = 'servicos' AND nome = 'Usuário'").fetchone()
    admin = conn.execute("SELECT id FROM acesso_grupo WHERE categoria = 'servicos' AND nome = 'Administrador'").fetchone()
    if not usuario:                                    # Serviços ainda sem grupos (antes da semente): nada a fazer
        return feitos
    pleno = {m: TUDO for m in MODELOS_SERVICOS}
    if not conn.execute("SELECT 1 FROM acesso_permissao WHERE grupo_id = %s LIMIT 1", (usuario[0],)).fetchone():
        _dar_a_todos(conn, usuario[0])                 # ninguém que já usa o Serviços perde acesso ao instalar
        _permissoes(conn, usuario[0], pleno)
        if admin:
            _permissoes(conn, admin[0], pleno)
    for nome, (nivel, descricao, tabela) in PAPEIS.items():
        gid, novo = _grupo(conn, CATEGORIA, nome, nivel, descricao)
        if novo:
            _permissoes(conn, gid, tabela)
            feitos["perfis"].append(nome)
            if nome == "Gerente":
                conn.execute("INSERT INTO acesso_grupo_implica (grupo_id, implica_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                             (gid, usuario[0]))
    return feitos


def e_gerente(conn, user_id, company_id, is_admin: bool = False) -> bool:
    """Gerente da refrigeração: o administrador, o papel "gerente" em Acesso aos serviços ou um dos ``GRUPOS_GERENTE``."""
    if is_admin:
        return True
    from ..mooduo_service.acesso import papel_do_usuario

    if papel_do_usuario(conn, user_id, company_id, False)[0] == "gerente":
        return True
    try:
        import types

        from mooduo.orm.acesso import Acesso

        ac = Acesso(types.SimpleNamespace(conn=conn, user_id=user_id))
        return any(ac.tem_grupo(cat, nome) for cat, nome in GRUPOS_GERENTE)
    except Exception:  # noqa: BLE001 — sem a conferência de acesso: não libera
        return False


def menus_do_papel(menus: list, gerente: bool) -> list:
    """Menu do aplicativo Refrigeração para quem não é gerente: sem os ``MENUS_SO_GERENTE`` (o "Cadastros")."""
    if gerente:
        return menus
    return [(label, href) for label, href in menus if label not in MENUS_SO_GERENTE]

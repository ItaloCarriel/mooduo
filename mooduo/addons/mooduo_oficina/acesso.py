"""Perfis de equipe da oficina: Recepção, Mecânico e Gerente. Grupos de acesso comuns, o administrador cria outros.

Como na barbearia e no salão: o perfil restringe quando a pessoa sai do grupo "Usuário" do Serviços (que dá tudo a quem
está nele). Não restringe o cadastro de parceiro, que é compartilhado com outros módulos.
"""

from __future__ import annotations

LER, ALTERAR, CRIAR, TUDO = (1, 0, 0, 0), (1, 1, 0, 0), (1, 1, 1, 0), (1, 1, 1, 1)

MODELOS_SERVICOS = ["svc.agendamento", "svc.ordem", "svc.item", "svc.ordem_tecnico", "svc.recurso", "svc.tipo",
                    "svc.situacao"]
# Veículos, checklist e apontamentos ficam sem permissão cadastrada (abertos aos usuários internos), como já eram no
# Serviços: cadastrar permissão para eles aqui fecharia esses cadastros para todo usuário fora dos grupos (o técnico do app).

PAPEIS = {
    "Recepção": (11, "Recebe o veículo, abre a OS, monta o orçamento e agenda. Cadastra clientes e veículos.", {
        "svc.agendamento": TUDO, "svc.ordem": CRIAR, "svc.item": CRIAR, "svc.ordem_tecnico": CRIAR,
        "svc.recurso": LER, "svc.tipo": LER, "svc.situacao": LER}),
    "Mecânico": (12, "Vê a agenda e as OS, lança peças, serviços, horas e o checklist do veículo.", {
        "svc.agendamento": LER, "svc.ordem": ALTERAR, "svc.item": CRIAR, "svc.ordem_tecnico": ALTERAR,
        "svc.recurso": LER, "svc.tipo": LER, "svc.situacao": LER}),
    "Gerente": (15, "Tudo da oficina: OS, agenda, tipos de atendimento e situações.", {
        m: TUDO for m in MODELOS_SERVICOS}),
}
CATEGORIA = "oficina"


def garantir(conn) -> dict:
    """Cria os perfis da oficina (uma vez). Idempotente: o que o administrador ajustou não é refeito."""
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

"""Dados de demonstração: 3 empresas, usuários, produtos e clientes.

Tudo que é cadastro passa pelo ORM (``create_batch``) ⇒ já nasce com eventos
na outbox, como aconteceria numa loja de verdade.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import secrets
import sys
from decimal import Decimal

import psycopg

from . import db
from .config import em_producao, settings
from .orm import Filter
from .security import hash_password, verify_password
from .uuid7 import uuid7

log = logging.getLogger("mooduo.seed")

# Senha pública que sempre esteve no repositório (README, tela de login). Só vale no desenvolvimento local; em produção
# ou demonstração publicada o seed nunca a usa (veja ``_senha_demo``). Aqui ela só serve para reconhecer bancos antigos.
SENHA_PUBLICA_ANTIGA = "mooduo"
ADMIN_LOGIN = "admin"
ADMIN_NOME = "Administrador"


def _senha_admin() -> tuple[str, bool]:
    """Senha inicial do Administrador: ``MOODUO_ADMIN_PASSWORD`` (do ``.env``) ou, sem ela, uma aleatória.

    Devolve ``(senha, gerada)``. A senha nunca vai para o log; a aleatória só aparece no terminal do seed.
    """
    senha = os.environ.get("MOODUO_ADMIN_PASSWORD", "").strip()
    if senha:
        return senha, False
    return secrets.token_urlsafe(12), True


ADMIN_PASSWORD, ADMIN_PASSWORD_GERADA = _senha_admin()


def _senha_demo() -> tuple[str, bool]:
    """Senha de ana, bruno e carla (usuários de demonstração).

    * ``MOODUO_DEMO_PASSWORD`` definida: é ela (o jeito de uma demo publicada deixar clientes entrarem).
    * Sem ela e fora de produção (desenvolvimento local): a senha pública de sempre, para o README continuar valendo.
    * Sem ela e com ``MOODUO_AMBIENTE=producao``: uma senha aleatória, que ninguém conhece e nunca é impressa; esses
      três usuários só entram depois que o Administrador definir a senha deles.

    Devolve ``(senha, aleatoria)``.
    """
    senha = os.environ.get("MOODUO_DEMO_PASSWORD", "").strip()
    if senha:
        return senha, False
    if em_producao():
        return secrets.token_urlsafe(18), True
    return SENHA_PUBLICA_ANTIGA, False


DEMO_PASSWORD, DEMO_PASSWORD_ALEATORIA = _senha_demo()
LOGINS_DEMO = ("ana", "bruno", "carla")


def dica_de_login() -> str:
    """O que a tela de login diz sobre os usuários de demonstração: ``publica`` (desenvolvimento, senha do README),
    ``variavel`` (demonstração com senha definida na instalação) ou vazio (nada a mostrar)."""
    if not settings.seed_demo:
        return ""
    if DEMO_PASSWORD_ALEATORIA:
        return ""
    return "publica" if DEMO_PASSWORD == SENHA_PUBLICA_ANTIGA else "variavel"


def avisar_senhas_publicas(conn: psycopg.Connection) -> None:
    """Produção com ana/bruno/carla ainda na senha pública do repositório: avisa no log (sem mexer: pode ser uso real)."""
    if not em_producao():
        return
    try:
        linhas = conn.execute("SELECT login, password_hash FROM core_user WHERE login = ANY(%s) AND ativo",
                              (list(LOGINS_DEMO),)).fetchall()
    except psycopg.Error:
        return
    abertos = [login for login, ph in linhas if ph and verify_password(SENHA_PUBLICA_ANTIGA, ph)]
    if abertos:
        log.warning("MOODUO_AMBIENTE=producao e os usuários %s ainda usam a senha pública de demonstração do "
                    "repositório. Troque a senha deles (ou desative-os) em Configurações › Usuários.", ", ".join(abertos))


def desativar_usuarios_demo_com_senha_publica(conn: psycopg.Connection) -> list[str]:
    """Produção: desativa (``ativo = false``, nunca apaga) ana, bruno e carla que ainda entram com a senha pública do
    repositório. Só esses três logins e só se a senha conferir com a pública: quem já trocou a senha não é mexido.
    Fica registrado em ``studio_audit`` (sem senha). Fora de produção não faz nada. Devolve os logins desativados."""
    if not em_producao():
        return []
    desativados: list[str] = []
    try:
        with conn.transaction():
            linhas = conn.execute("SELECT id, login, password_hash FROM core_user WHERE login = ANY(%s) AND ativo",
                                  (list(LOGINS_DEMO),)).fetchall()
            for uid, login, ph in linhas:
                if ph and verify_password(SENHA_PUBLICA_ANTIGA, ph):
                    conn.execute("UPDATE core_user SET ativo = false WHERE id = %s", (uid,))
                    desativados.append(login)
            if desativados:
                try:
                    with conn.transaction():
                        conn.execute(
                            """INSERT INTO studio_audit (user_name, action, target, detail)
                               VALUES (%s, %s, %s, %s::jsonb)""",
                            ("instalação", "desativar", "core.user",
                             json.dumps({"logins": desativados, "motivo": "senha pública de demonstração em produção"})))
                except psycopg.Error:
                    pass                          # banco sem o Studio: o log abaixo basta
    except psycopg.Error:
        log.warning("não consegui conferir os usuários de demonstração", exc_info=True)
        return []
    if desativados:
        log.warning("MOODUO_AMBIENTE=producao: desativei os usuários de demonstração %s, que ainda usavam a senha "
                    "pública do repositório (nada foi apagado; para reativar, defina antes uma senha nova em "
                    "Configurações › Usuários).", ", ".join(desativados))
    return desativados


def _avisar_senha_gerada() -> None:
    """Sem ``MOODUO_ADMIN_PASSWORD``: avisa no log (sem a senha) e mostra a senha só no stdout de um terminal."""
    log.warning("MOODUO_ADMIN_PASSWORD não definida: o Administrador foi criado com uma senha aleatória. "
                "Defina MOODUO_ADMIN_PASSWORD no .env e troque a senha do admin.")
    if sys.stdout.isatty():
        print(f"Senha inicial do usuário {ADMIN_LOGIN}: {ADMIN_PASSWORD}  (troque no primeiro acesso)")


def cnpj_com_dv(base12: str) -> str:
    def dv(nums: str, pesos: list[int]) -> str:
        s = sum(int(n) * p for n, p in zip(nums, pesos))
        r = s % 11
        return "0" if r < 2 else str(11 - r)

    d1 = dv(base12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = dv(base12 + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return base12 + d1 + d2


EMPRESAS = [
    # chave, base CNPJ (12), razão social, fantasia, segmento, crt
    ("A", "112223330001", "Empório Central Comércio Ltda", "Empresa A · Empório Central", "varejo", 1),
    ("B", "112223330002", "Cantina da Praça Alimentação Ltda", "Empresa B · Cantina da Praça", "restaurante", 1),
    ("C", "445556660001", "Oficina Técnica Norte Serviços Ltda", "Empresa C · Oficina Técnica Norte", "servicos", 3),
]

USUARIOS = [
    (ADMIN_LOGIN, ADMIN_NOME, ["A", "B", "C"], "A"),
    ("ana", "Ana (gerente do Empório)", ["A"], "A"),
    ("bruno", "Bruno (gerente da Cantina)", ["B"], "B"),
    ("carla", "Carla (coordenadora da Oficina)", ["C"], "C"),
]


def is_seeded(conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM core_company)").fetchone()[0]


def garantir_administrador(conn: psycopg.Connection) -> None:
    """O usuário padrão se chama Administrador e entra com a senha de ``MOODUO_ADMIN_PASSWORD``.

    Bancos de demonstração em que o admin ainda está na senha de demonstração (``mooduo``) ou no nome
    antigo são atualizados; a senha só muda se ``MOODUO_ADMIN_PASSWORD`` estiver definida. Uma senha
    que a pessoa já trocou não é mexida.
    """
    row = conn.execute(
        "SELECT id, nome, password_hash FROM core_user WHERE login=%s", (ADMIN_LOGIN,)).fetchone()
    if not row:
        return
    uid, nome, ph = row
    novo_nome = ADMIN_NOME if nome in ("admin", "Admin", "Administrador do Grupo") else None
    nova_senha = None
    if ph and verify_password(SENHA_PUBLICA_ANTIGA, ph):
        if ADMIN_PASSWORD_GERADA:
            log.warning("O admin ainda usa a senha de demonstração. Defina MOODUO_ADMIN_PASSWORD no .env "
                        "para trocá-la no próximo início.")
        else:
            nova_senha = hash_password(ADMIN_PASSWORD)
    if not novo_nome and not nova_senha:
        return
    with conn.transaction():
        if novo_nome and nova_senha:
            conn.execute("UPDATE core_user SET nome=%s, password_hash=%s WHERE id=%s", (novo_nome, nova_senha, uid))
        elif novo_nome:
            conn.execute("UPDATE core_user SET nome=%s WHERE id=%s", (novo_nome, uid))
        else:
            conn.execute("UPDATE core_user SET password_hash=%s WHERE id=%s", (nova_senha, uid))


def ensure_node(conn: psycopg.Connection) -> None:
    with conn.transaction():
        if not conn.execute("SELECT 1 FROM core_node").fetchone():
            nid = uuid7()
            conn.execute("INSERT INTO core_node (id, nome, tag, codigo_numeracao) VALUES (%s, %s, 'n1', %s)",
                         (nid, settings.node_name, db.codigo_do_id(nid)))


def seed(conn: psycopg.Connection) -> bool:
    ensure_node(conn)
    if is_seeded(conn):
        return False
    node_id, _ = db.node_identity(conn)
    ids = {k: uuid7() for k, *_ in EMPRESAS}
    group_id = uuid7()
    with conn.transaction():
        conn.execute("INSERT INTO core_company_group (id, nome) VALUES (%s, %s)",
                     (group_id, "Grupo Demonstração Mooduo"))
        for k, base, razao, fantasia, seg, crt in EMPRESAS:
            parent = ids["A"] if k == "B" else None  # Cantina é filial do Empório (mesma raiz de CNPJ)
            conn.execute(
                """INSERT INTO core_company (id, group_id, parent_id, cnpj, razao_social, nome_fantasia,
                       segmento, uf, municipio_ibge, municipio, regime_tributario)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'AM','1302603','Manaus',%s)""",
                (ids[k], group_id, parent, cnpj_com_dv(base), razao, fantasia, seg,
                 {1: "simples", 2: "simples_excesso", 4: "mei"}.get(crt, "normal")),
            )
            conn.execute("INSERT INTO sync_node_company (node_id, company_id) VALUES (%s,%s)", (node_id, ids[k]))
        for login, nome, emps, padrao in USUARIOS:
            uid = uuid7()
            desenvolvedor = login == ADMIN_LOGIN
            conn.execute(
                """INSERT INTO core_user (id, login, nome, password_hash, company_id, is_developer, developer_mode)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (uid, login, nome, hash_password(ADMIN_PASSWORD if desenvolvedor else DEMO_PASSWORD), ids[padrao],
                 desenvolvedor, desenvolvedor),
            )
            for e in emps:
                conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s,%s)", (uid, ids[e]))
        # Só o Administrador altera as Configurações. Ele já nasce desenvolvedor, com o modo ligado.
        conn.execute("UPDATE core_user SET is_admin = (login = %s)", (ADMIN_LOGIN,))
    if ADMIN_PASSWORD_GERADA:
        _avisar_senha_gerada()
    if DEMO_PASSWORD_ALEATORIA:
        log.warning("MOODUO_AMBIENTE=producao sem MOODUO_DEMO_PASSWORD: ana, bruno e carla foram criados com senha "
                    "aleatória (ninguém a conhece). Defina MOODUO_DEMO_PASSWORD para usá-los na demonstração.")

    def env_for(k):
        return db.env_transaction(conn, user_id=None, company_id=ids[k], company_ids=list(ids.values()))

    def ncm_lookup(env):
        def N(code):  # o produto só escolhe NCM já cadastrado (tabela de referência)
            r = env["fiscal.ncm"].search(Filter.eq("codigo", code), limit=1)
            return r.id if r else None
        return N

    with env_for("A") as env:
        aux = seed_catalogo(env)

    # Catálogo global (shared) — criado pela matriz
    with env_for("A") as env:
        N = ncm_lookup(env)
        P = env["core.produto"]
        P.create_batch([
            {"shared": True, "sku": "CAFE-250", "nome": "Café 250g", "ncm_id": N("09012100"), "preco_base": Decimal("29.90"), "gtin": "7890000000017"},
            {"shared": True, "sku": "AGUA-500", "nome": "Água mineral 500ml", "ncm_id": N("22011000"), "preco_base": Decimal("3.50"), "gtin": "7890000000024"},
            {"shared": True, "sku": "SUCO-INT", "nome": "Suco integral 300ml", "ncm_id": N("20098990"), "preco_base": Decimal("12.90")},
        ])
        a = P.create_batch([
            {"sku": "PAO-FERM", "nome": "Pão de fermentação natural", "ncm_id": N("19059090"), "preco_base": Decimal("18.00")},
            {"sku": "QJO-MINAS", "nome": "Queijo minas frescal", "ncm_id": N("04061010"), "preco_base": Decimal("42.00"), "uom": "kg"},
            {"sku": "AZEITE-500", "nome": "Azeite extravirgem 500ml", "ncm_id": N("15092000"), "preco_base": Decimal("38.90")},
            {"sku": "GRANOLA", "nome": "Granola artesanal", "ncm_id": N("19042000"), "preco_base": Decimal("24.50")},
            {"sku": "MEL-300", "nome": "Mel 300g", "ncm_id": N("04090000"), "preco_base": Decimal("27.00")},
        ])
        granola = [p for p in a if p.sku == "GRANOLA"][0]
        env.conn.execute(
            "INSERT INTO core_compartilhamento (model, record_id, company_id) VALUES ('core.produto', %s, %s)",
            (granola.id, ids["B"]),
        )
        env["core.parceiro"].create_batch([
            {"shared": True, "nome": "Consumidor final"},
            # CPF fictício: base 000000001 com os dígitos de controle calculados só para passar no validador (o antigo,
            # 529.982.247-25, é o exemplo de tutorial e é um número válido que pode ser de alguém).
            {"nome": "Maria Souza", "cpf_cnpj": "00000000191", "email": "maria@example.com", "telefone": "(92) 99111-2233"},
            {"nome": "José Lima", "cpf_cnpj": "11144477735", "telefone": "(92) 98444-5566"},
        ])
    with env_for("B") as env:
        N = ncm_lookup(env)
        env["core.produto"].create_batch([
            {"sku": "PF-FRANGO", "nome": "Prato feito de frango", "preco_base": Decimal("32.00"), "ncm_id": N("21069090")},
            {"sku": "TAMBAQUI", "nome": "Tambaqui assado (porção)", "preco_base": Decimal("89.00"), "ncm_id": N("03028990")},
            {"sku": "PIZZA-M", "nome": "Pizza média margherita", "preco_base": Decimal("54.00"), "ncm_id": N("19059090")},
            {"sku": "CHOPP-300", "nome": "Chopp 300ml", "preco_base": Decimal("12.00"), "ncm_id": N("22030000")},
        ])
        env["core.parceiro"].create_batch([
            {"nome": "Restaurante cliente fiel — Paula Reis", "cpf_cnpj": "39053344705", "telefone": "(92) 99222-1100"},
        ])
    with env_for("C") as env:
        N = ncm_lookup(env)
        env["core.produto"].create_batch([
            {"sku": "SRV-HORA", "nome": "Hora técnica", "preco_base": Decimal("150.00"), "uom": "h"},
            {"sku": "SRV-VISITA", "nome": "Visita técnica", "preco_base": Decimal("90.00"), "uom": "un"},
            {"sku": "PEC-FILTRO", "nome": "Filtro de ar (peça)", "preco_base": Decimal("65.00"), "ncm_id": N("84213100")},
        ])
        env["core.parceiro"].create_batch([
            {"nome": "Empresa D Indústria Ltda", "cpf_cnpj": cnpj_com_dv("778889990001"), "email": "compras@empresa-d.example"},
            {"nome": "Condomínio Rio Negro", "cpf_cnpj": cnpj_com_dv("998887770001")},
        ])
    with env_for("A") as env:
        enrich_produtos(env, aux, ids)
    log.info("dados de demonstração criados")
    return True


# ---------------------------------------------------------------------------
# Cadastro de Produto: tabelas de apoio e um produto bem preenchido
# ---------------------------------------------------------------------------
def seed_catalogo(env) -> dict:
    """Grupos de tributação, fabricantes, marcas, linhas e sublinhas (todas as empresas)."""
    G = env["fiscal.grupo_tributacao"]
    grupos = G.create_batch([
        {"shared": True, "nome": "Tributação integral (IBS/CBS)", "padrao": True, "ibs_cbs_cst": "000",
         "ibs_cbs_classe_tributaria": "000001", "cbs_percentual": Decimal("0.9"),
         "observacao": "Exemplo para o período de teste de 2026 (CBS 0,9%). Confirme os códigos com o contador."},
        {"shared": True, "nome": "Alimentos — redução de 60%", "ibs_cbs_cst": "200",
         "ibs_cbs_classe_tributaria": "200034", "cbs_percentual": Decimal("0.9"),
         "cbs_reducao_percentual": Decimal("60"), "ibs_uf_reducao_percentual": Decimal("60"),
         "ibs_municipio_reducao_percentual": Decimal("60"),
         "observacao": "Exemplo de alíquota reduzida. Confirme a classificação tributária com o contador."},
        {"shared": True, "nome": "Cesta básica — alíquota zero", "ibs_cbs_cst": "200",
         "ibs_cbs_classe_tributaria": "200003", "cbs_percentual": Decimal("0.9"),
         "cbs_reducao_percentual": Decimal("100"), "ibs_uf_reducao_percentual": Decimal("100"),
         "ibs_municipio_reducao_percentual": Decimal("100")},
    ])
    fab = env["catalogo.fabricante"].create_batch([
        {"shared": True, "nome": "Torrefação Amazônia Ltda", "cnpj": "11222333000181"},
        {"shared": True, "nome": "Laticínios Rio Negro"},
        {"shared": True, "nome": "Águas da Serra"},
    ])
    f = list(fab)
    marcas = env["catalogo.marca"].create_batch([
        {"shared": True, "nome": "Café Manaus", "fabricante_id": f[0].id},
        {"shared": True, "nome": "Rio Negro", "fabricante_id": f[1].id},
        {"shared": True, "nome": "Serra Pura", "fabricante_id": f[2].id},
    ])
    linhas = env["catalogo.linha"].create_batch([
        {"shared": True, "nome": "Mercearia"}, {"shared": True, "nome": "Bebidas"},
        {"shared": True, "nome": "Frios e laticínios"},
    ])
    L = {r.nome: r.id for r in linhas}
    subs = env["catalogo.sublinha"].create_batch([
        {"shared": True, "nome": "Cafés", "linha_id": L["Mercearia"]},
        {"shared": True, "nome": "Mel e doces", "linha_id": L["Mercearia"]},
        {"shared": True, "nome": "Águas", "linha_id": L["Bebidas"]},
        {"shared": True, "nome": "Sucos", "linha_id": L["Bebidas"]},
        {"shared": True, "nome": "Queijos", "linha_id": L["Frios e laticínios"]},
    ])
    return {"grupos": {g.nome: g.id for g in grupos}, "marcas": {m.nome: m.id for m in marcas},
            "fabricantes": {f.nome: f.id for f in fab}, "linhas": L, "sublinhas": {x.nome: x.id for x in subs}}


def enrich_produtos(env, aux: dict, ids: dict) -> None:
    """O Café 250g fica com todas as abas preenchidas (bom para ver a tela inteira)."""
    P = env["core.produto"]
    cafe = P.search(Filter.eq("sku", "CAFE-250"), limit=1)
    if cafe:
        forn = env["core.parceiro"].create({"shared": True, "nome": "Distribuidora Norte Café (fornecedor)",
                                            "cpf_cnpj": "11222333000181"})
        categoria_cafe = env["catalogo.categoria"].create({"nome": "Café", "sequencia": 10})
        cafe.write({
            "grupo_tributacao_id": aux["grupos"]["Alimentos — redução de 60%"],
            "fabricante_id": aux["fabricantes"]["Torrefação Amazônia Ltda"], "marca_id": aux["marcas"]["Café Manaus"],
            "linha_id": aux["linhas"]["Mercearia"], "sublinha_id": aux["sublinhas"]["Cafés"], "categoria_id": categoria_cafe.id,
            "embalagem": "FD", "quantidade_embalagem": Decimal("20"), "peso_liquido": Decimal("0.25"),
            "peso_bruto": Decimal("0.27"), "codigo_original": "TA-250", "localizacao": "Corredor 3, prateleira B",
            "valor_compra": Decimal("15.00"), "custo_medio_compra": Decimal("14.80"),
            "valor_compra_anterior": Decimal("14.50"), "frete_percentual": Decimal("3"),
            "custo_fixo_percentual": Decimal("8"), "comissao_varejo_percentual": Decimal("2"),
            "comissao_atacado_percentual": Decimal("1"), "icms_venda_percentual": Decimal("7"),
            "icms_compra_percentual": Decimal("7"),
            "preco_atacado": Decimal("26.90"), "quantidade_minima_atacado": Decimal("10"),
            "preco_prazo": Decimal("31.40"), "em_promocao": True, "preco_promocao": Decimal("27.90"),
            "promocao_inicio": dt.date(2026, 11, 1), "promocao_fim": dt.date(2026, 12, 31),
            "origem_mercadoria": "0", "icms_cst_csosn": "102", "icms_aliquota": "20",
            "icms_fecoep_percentual": Decimal("2"), "ibpt_aliquota_nacional": Decimal("12.5"),
            "pis_cst_saida": "01", "pis_percentual_saida": Decimal("1.65"), "cofins_cst_saida": "01",
            "cofins_percentual_saida": Decimal("7.6"), "cfop_saida": "5102",
            "pis_cst_entrada": "50", "cofins_cst_entrada": "50", "cfop_entrada": "1102",
            "estoque_minimo": Decimal("12"), "estoque_maximo": Decimal("120"), "dias_reposicao": 7,
            "controla_validade": True, "situacao_abc": "A",
            "reducoes_uf_ids": [{"uf": "PA", "reducao_icms_percentual": Decimal("41.67"), "aplica_consumidor": True}],
            "especies_pagamento_ids": [{"especie": "01"}, {"especie": "17"}, {"especie": "03"}],
            "semelhantes_ids": [{"codigo_barras": "17890000000014", "descricao": "Fardo com 20", "principal": False,
                                 "quantidade": Decimal("20"), "valor_unitario": Decimal("26.90")}],
            "precos_filial_ids": [{"filial_id": ids["B"], "varejo_valor": Decimal("31.90")}],
            "referencias_fornecedor_ids": [{"fornecedor_id": forn.id, "referencia": "NC-250-TRAD",
                                            "descricao": "Café trad. 250g", "unidade_compra": "FD",
                                            "fator_conversao": Decimal("20")}],
        })
    agua = P.search(Filter.eq("sku", "AGUA-500"), limit=1)
    if agua:
        agua.write({"grupo_tributacao_id": aux["grupos"]["Tributação integral (IBS/CBS)"],
                    "marca_id": aux["marcas"]["Serra Pura"], "linha_id": aux["linhas"]["Bebidas"],
                    "sublinha_id": aux["sublinhas"]["Águas"], "valor_compra": Decimal("1.20"),
                    "margem_varejo": Decimal("150"), "cfop_saida": "5405", "icms_cst_csosn": "500"})

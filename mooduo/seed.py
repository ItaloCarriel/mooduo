"""Dados de demonstração: 3 empresas, usuários, produtos e clientes.

Tudo que é cadastro passa pelo ORM (``create_batch``) ⇒ já nasce com eventos
na outbox, como aconteceria numa loja de verdade.
"""

from __future__ import annotations

import logging
from decimal import Decimal

import psycopg

from . import db
from .config import settings
from .security import hash_password
from .uuid7 import uuid7

log = logging.getLogger("mooduo.seed")

DEMO_PASSWORD = "mooduo"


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
    ("admin", "Administrador do Grupo", ["A", "B", "C"], "A"),
    ("ana", "Ana (gerente do Empório)", ["A"], "A"),
    ("bruno", "Bruno (gerente da Cantina)", ["B"], "B"),
    ("carla", "Carla (coordenadora da Oficina)", ["C"], "C"),
]


def is_seeded(conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM core_company)").fetchone()[0]


def ensure_node(conn: psycopg.Connection) -> None:
    with conn.transaction():
        if not conn.execute("SELECT 1 FROM core_node").fetchone():
            conn.execute("INSERT INTO core_node (id, nome, tag) VALUES (%s, %s, 'n1')",
                         (uuid7(), settings.node_name))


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
                       segmento, uf, municipio_ibge, crt) VALUES (%s,%s,%s,%s,%s,%s,%s,'AM','1302603',%s)""",
                (ids[k], group_id, parent, cnpj_com_dv(base), razao, fantasia, seg, crt),
            )
            conn.execute("INSERT INTO sync_node_company (node_id, company_id) VALUES (%s,%s)", (node_id, ids[k]))
        for login, nome, emps, padrao in USUARIOS:
            uid = uuid7()
            conn.execute(
                "INSERT INTO core_user (id, login, nome, password_hash, company_id) VALUES (%s,%s,%s,%s,%s)",
                (uid, login, nome, hash_password(DEMO_PASSWORD), ids[padrao]),
            )
            for e in emps:
                conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s,%s)", (uid, ids[e]))
        # Só o administrador do grupo altera as Configurações
        conn.execute("UPDATE core_user SET is_admin = (login = 'admin')")

    def env_for(k):
        return db.env_transaction(conn, user_id=None, company_id=ids[k], company_ids=list(ids.values()))

    # Catálogo global (shared) — criado pela matriz
    with env_for("A") as env:
        P = env["core.produto"]
        P.create_batch([
            {"shared": True, "sku": "CAFE-250", "nome": "Café 250g", "ncm": "09012100", "preco_base": Decimal("29.90"), "gtin": "7890000000017"},
            {"shared": True, "sku": "AGUA-500", "nome": "Água mineral 500ml", "ncm": "22011000", "preco_base": Decimal("3.50"), "gtin": "7890000000024"},
            {"shared": True, "sku": "SUCO-INT", "nome": "Suco integral 300ml", "ncm": "20098990", "preco_base": Decimal("12.90")},
        ])
        a = P.create_batch([
            {"sku": "PAO-FERM", "nome": "Pão de fermentação natural", "ncm": "19059090", "preco_base": Decimal("18.00")},
            {"sku": "QJO-MINAS", "nome": "Queijo minas frescal", "ncm": "04061010", "preco_base": Decimal("42.00"), "uom": "kg"},
            {"sku": "AZEITE-500", "nome": "Azeite extravirgem 500ml", "ncm": "15091000", "preco_base": Decimal("38.90")},
            {"sku": "GRANOLA", "nome": "Granola artesanal", "ncm": "19042000", "preco_base": Decimal("24.50")},
            {"sku": "MEL-300", "nome": "Mel 300g", "ncm": "04090000", "preco_base": Decimal("27.00")},
        ])
        granola = [p for p in a if p.sku == "GRANOLA"][0]
        env.conn.execute(
            "INSERT INTO core_compartilhamento (model, record_id, company_id) VALUES ('core.produto', %s, %s)",
            (granola.id, ids["B"]),
        )
        env["core.parceiro"].create_batch([
            {"shared": True, "nome": "Consumidor final"},
            {"nome": "Maria Souza", "cpf_cnpj": "52998224725", "email": "maria@example.com", "telefone": "(92) 99111-2233"},
            {"nome": "José Lima", "cpf_cnpj": "11144477735", "telefone": "(92) 98444-5566"},
        ])
    with env_for("B") as env:
        env["core.produto"].create_batch([
            {"sku": "PF-FRANGO", "nome": "Prato feito de frango", "preco_base": Decimal("32.00"), "ncm": "21069090"},
            {"sku": "TAMBAQUI", "nome": "Tambaqui assado (porção)", "preco_base": Decimal("89.00"), "ncm": "03028990"},
            {"sku": "PIZZA-M", "nome": "Pizza média margherita", "preco_base": Decimal("54.00"), "ncm": "19059090"},
            {"sku": "CHOPP-300", "nome": "Chopp 300ml", "preco_base": Decimal("12.00"), "ncm": "22030000"},
        ])
        env["core.parceiro"].create_batch([
            {"nome": "Restaurante cliente fiel — Paula Reis", "cpf_cnpj": "39053344705", "telefone": "(92) 99222-1100"},
        ])
    with env_for("C") as env:
        env["core.produto"].create_batch([
            {"sku": "SRV-HORA", "nome": "Hora técnica", "preco_base": Decimal("150.00"), "uom": "h"},
            {"sku": "SRV-VISITA", "nome": "Visita técnica", "preco_base": Decimal("90.00"), "uom": "un"},
            {"sku": "PEC-FILTRO", "nome": "Filtro de ar (peça)", "preco_base": Decimal("65.00"), "ncm": "84213990"},
        ])
        env["core.parceiro"].create_batch([
            {"nome": "Empresa D Indústria Ltda", "cpf_cnpj": cnpj_com_dv("778889990001"), "email": "compras@empresa-d.example"},
            {"nome": "Condomínio Rio Negro", "cpf_cnpj": cnpj_com_dv("998887770001")},
        ])
    log.info("dados de demonstração criados")
    return True

"""Conta pública da loja não libera o ERP nem outras empresas."""
import uuid

import pytest

from mooduo.addons.mooduo_ecommerce import conta as A
from mooduo.addons.mooduo_website.servico import criar_site, remover_site, site_da_empresa


def test_conta_sessao_valida_revogacao_e_escopo(make_env):
    email = f"cliente-{uuid.uuid4().hex}@example.invalid"
    senha = "senha-sintetica-123"
    with make_env("A", allowed="AB") as env:
        site = site_da_empresa(env) or criar_site(env)
        com_sessao = A.cadastrar(env, site, nome="Comprador teste", email=email, senha=senha, ip="192.0.2.9")
        conta = A.cliente_atual(env, site, com_sessao)
        assert conta["email"] == email
        assert A.cliente_atual(env, site, "0"*64) is None
        hash_ = env.conn.execute("SELECT senha_hash FROM ecommerce_cliente WHERE id=%s", (conta["id"],)).fetchone()[0]
        assert senha not in hash_ and hash_.startswith("pbkdf2_sha256")
        with pytest.raises(A.ContaErro, match="incorretos"):
            A.entrar(env, site, email=email, senha="incorreta", ip="192.0.2.9")
        with pytest.raises(A.ContaErro):
            A.cadastrar(env, site, nome="Nome diferente", email=email.upper(), senha=senha, ip="192.0.2.9")
        A.sair(env, site, com_sessao)
        assert A.cliente_atual(env, site, com_sessao) is None
        nova = A.entrar(env, site, email=email.upper(), senha=senha, ip="192.0.2.9")
        assert nova != com_sessao and A.cliente_atual(env, site, nova)["id"] == conta["id"]
        env.conn.execute("UPDATE ecommerce_cliente_sessao SET expira_em=now() WHERE cliente_id=%s", (conta["id"],))
        assert A.cliente_atual(env, site, nova) is None


def test_sessao_do_cliente_de_uma_loja_nao_entra_em_outra(make_env):
    email = f"cliente-{uuid.uuid4().hex}@example.invalid"
    senha = "senha-sintetica-123"
    with make_env("A", rollback=False) as env:
        site = site_da_empresa(env)
        criado = not site
        if criado:
            site = criar_site(env)
        token = A.cadastrar(env, site, nome="Teste de isolamento", email=email, senha=senha, ip="192.0.2.10")
    try:
        with make_env("B", allowed="AB") as env:
            outro = site_da_empresa(env) or criar_site(env)
            assert A.cliente_atual(env, outro, token) is None
            with pytest.raises(A.ContaErro, match="incorretos"):
                A.entrar(env, outro, email=email, senha=senha, ip="192.0.2.10")
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM ecommerce_cliente WHERE company_id=%s AND email=%s", (env.company_id,email))
            if criado:
                remover_site(env)

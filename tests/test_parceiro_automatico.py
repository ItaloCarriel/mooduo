"""Empresa e usuário também são parceiros: o cadastro nasce sozinho, acompanha o que muda e nunca trava o cadastro."""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_clientes import cadastro_automatico as CA
from mooduo.orm import Filter
from mooduo.seed import cnpj_com_dv


def _empresa(**kw):
    base = {"razao_social": "Padaria Auto Parceiro Ltda", "nome_fantasia": "Padaria Auto", "cnpj": cnpj_com_dv("445566770001"),
            "uf": "AM", "municipio_ibge": "1302603", "segmento": "restaurante", "regime_tributario": "simples",
            "inscricao_estadual": "041234567", "cep": "69005-010", "logradouro": "Rua das Padarias", "numero": "12",
            "bairro": "Centro", "municipio": "Manaus", "telefone": "(92) 3000-1000", "email": "contato@padaria.com.br"}
    return {**base, **kw}


def _usuario(companies, **kw):
    base = {"nome": "Maria Garçom", "login": f"maria.{uuid.uuid4().hex[:6]}", "nova_senha": "segredo1",
            "company_ids": [companies["A"]], "company_id": companies["A"]}
    return {**base, **kw}


def _parceiro(env, pid):
    return env["core.parceiro"].browse([pid])


def test_empresa_nova_ganha_parceiro_juridico_ligado(make_env, companies):
    with make_env("A", allowed="AB") as env:
        c = env["core.company"].create(_empresa())
        c = env["core.company"].browse([c.id])
        assert c.parceiro_id
        with CA._env_da_empresa(env, c.id) as e:
            p = _parceiro(e, c.parceiro_id)
            assert p.tipo_pessoa == "juridica" and p.razao_social == "Padaria Auto Parceiro Ltda" and p.nome == p.razao_social
            assert p.nome_fantasia == "Padaria Auto" and p.cnpj == cnpj_com_dv("445566770001") and p.cpf_cnpj == p.cnpj
            assert p.inscricao_estadual == "041234567" and p.cep == "69005010" and p.logradouro == "Rua das Padarias"
            assert p.cidade == "Manaus" and p.estado == "AM" and p.telefone == "(92) 3000-1000" and p.email == "contato@padaria.com.br"
            assert p.eh_cliente and p.eh_fornecedor and not p.eh_funcionario and p.ativo
            assert p.company_id == c.id                                     # o parceiro é da própria empresa
            assert "automaticamente" in p.observacao


def test_alteracao_e_arquivamento_da_empresa_acompanham_o_parceiro(make_env, companies):
    with make_env("A", allowed="AB") as env:
        c = env["core.company"].create(_empresa(cnpj=cnpj_com_dv("445566770002")))
        c.write({"razao_social": "Padaria Nova Razao Ltda", "telefone": "(92) 3111-2222", "numero": "99", "email": ""})
        c = env["core.company"].browse([c.id])
        with CA._env_da_empresa(env, c.id) as e:
            p = _parceiro(e, c.parceiro_id)
            assert p.razao_social == "Padaria Nova Razao Ltda" and p.nome == "Padaria Nova Razao Ltda"
            assert p.telefone == "(92) 3111-2222" and p.numero == "99" and not p.email           # e-mail apagado também limpa
        c.write({"ativo": False})
        with CA._env_da_empresa(env, c.id) as e:
            assert _parceiro(e, c.parceiro_id).ativo is False
        env["core.company"].browse([c.id]).write({"ativo": True})
        with CA._env_da_empresa(env, c.id) as e:
            assert _parceiro(e, c.parceiro_id).ativo is True


def test_empresa_com_parceiro_de_mesmo_cnpj_liga_em_vez_de_duplicar(make_env, companies):
    cnpj = cnpj_com_dv("445566770003")
    with make_env("A", allowed="AB") as env:
        antigo = env["core.parceiro"].create({"nome": "Cadastrada na mão", "tipo_pessoa": "juridica", "razao_social": "Cadastrada na mão",
                                              "cnpj": cnpj, "eh_cliente": True, "company_id": companies["A"]})
        c = env["core.company"].create(_empresa(cnpj=cnpj, parent_id=companies["A"]))
        assert env["core.company"].browse([c.id]).parceiro_id == antigo.id
        assert env["core.parceiro"].search_count(Filter.eq("cnpj", cnpj)) == 1


def test_usuario_novo_ganha_parceiro_funcionario_na_empresa_padrao(make_env, companies):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create(_usuario(companies, company_ids=[companies["A"], companies["B"]], company_id=companies["B"]))
        u = env["core.user"].browse([u.id])
        assert u.parceiro_id
        with CA._env_da_empresa(env, companies["B"]) as e:
            p = _parceiro(e, u.parceiro_id)
            assert p.tipo_pessoa == "fisica" and p.nome == "Maria Garçom" and p.eh_funcionario and p.eh_cliente
            assert p.trabalha_para_empresa and p.codigo_funcionario == u.login and p.ativo
            assert p.company_id == companies["B"]                          # a empresa padrão do usuário, não a de quem cadastrou
            assert p.email is None                                         # login sem @ não vira e-mail
        u2 = env["core.user"].create(_usuario(companies, login=f"ana{uuid.uuid4().hex[:5]}@loja.com.br", nome="Ana Caixa"))
        with CA._env_da_empresa(env, companies["A"]) as e:
            assert _parceiro(e, env["core.user"].browse([u2.id]).parceiro_id).email == u2.login


def test_alterar_nome_e_arquivar_usuario_acompanha_o_parceiro(make_env, companies):
    admin_extra = None
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create(_usuario(companies))
        u.write({"nome": "Maria Souza Garçom"})
        pid = env["core.user"].browse([u.id]).parceiro_id
        with CA._env_da_empresa(env, companies["A"]) as e:
            assert _parceiro(e, pid).nome == "Maria Souza Garçom"
        u = env["core.user"].browse([u.id])
        u.write({"ativo": False})
        with CA._env_da_empresa(env, companies["A"]) as e:
            assert _parceiro(e, pid).ativo is False
        env["core.user"].browse([u.id]).write({"ativo": True})
        with CA._env_da_empresa(env, companies["A"]) as e:
            assert _parceiro(e, pid).ativo is True
        assert admin_extra is None


def test_usuario_liga_ao_funcionario_de_mesmo_email_sem_duplicar(make_env, companies):
    email = f"carla{uuid.uuid4().hex[:5]}@loja.com.br"
    with make_env("A", allowed="AB") as env:
        antigo = env["core.parceiro"].create({"nome": "Carla Atendente", "tipo_pessoa": "fisica", "email": email,
                                              "eh_funcionario": True, "eh_cliente": False, "company_id": companies["A"]})
        u = env["core.user"].create(_usuario(companies, login=email, nome="Carla Atendente"))
        assert env["core.user"].browse([u.id]).parceiro_id == antigo.id
        assert _parceiro(env, antigo.id).eh_cliente                    # ligado ao usuário, também vira cliente
        # um segundo usuário com o mesmo e-mail não rouba o parceiro que já está ligado: ganha o dele
        outro = env["core.user"].create(_usuario(companies, login="outro." + email, nome="Outra Carla", company_ids=[companies["A"]]))
        assert env["core.user"].browse([outro.id]).parceiro_id != antigo.id


def test_exigir_documento_ligado_nao_trava_usuario_nem_empresa(make_env, companies):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A", allowed="AB") as env:
        set_values(env, {"contatos.exigir_documento": True})
        with pytest.raises(ValueError, match="Preencha o CPF ou CNPJ"):                 # a regra continua valendo para o cadastro manual
            env["core.parceiro"].create({"nome": "Sem documento", "tipo_pessoa": "fisica"})
        u = env["core.user"].create(_usuario(companies))
        assert env["core.user"].browse([u.id]).parceiro_id                              # mas o automático não pede CPF do usuário
        c = env["core.company"].create(_empresa(cnpj=cnpj_com_dv("445566770004")))
        assert env["core.company"].browse([c.id]).parceiro_id


def test_falha_no_parceiro_nao_impede_o_cadastro_e_a_subida_completa(make_env, companies, conn, monkeypatch):
    def quebra(*a, **k):
        raise RuntimeError("falha de teste")

    with make_env("A", allowed="AB") as env:
        monkeypatch.setattr(CA, "_criar", quebra)
        u = env["core.user"].create(_usuario(companies))
        c = env["core.company"].create(_empresa(cnpj=cnpj_com_dv("445566770005")))
        assert env["core.user"].browse([u.id]).id == u.id and env["core.company"].browse([c.id]).id == c.id   # cadastros ficaram
        assert not env["core.user"].browse([u.id]).parceiro_id and not env["core.company"].browse([c.id]).parceiro_id
        monkeypatch.undo()
        feitos = CA.garantir(conn)                                                     # a subida do sistema tenta de novo
        assert feitos["falhas"] == 0 and feitos["usuarios"] >= 1 and feitos["empresas"] >= 1
        assert env["core.user"].browse([u.id]).parceiro_id and env["core.company"].browse([c.id]).parceiro_id
        assert CA.garantir(conn) == {"empresas": 0, "usuarios": 0, "falhas": 0}         # e repetir não duplica
        n = conn.execute("SELECT count(*) FROM core_user WHERE parceiro_id IS NULL").fetchone()[0]
        assert n == 0


def test_cadastros_antigos_sem_parceiro_ganham_na_subida(make_env, companies, conn, monkeypatch):
    with make_env("A", allowed="AB") as env:
        monkeypatch.setattr(CA, "_depois_de_gravar", lambda *a, **k: None)
        from mooduo.orm.registry import post_write_hooks

        hooks = list(post_write_hooks)
        post_write_hooks[:] = [h for h in post_write_hooks if h.__name__ != "_depois_de_gravar"]
        try:
            u = env["core.user"].create(_usuario(companies, nome="Legado Antigo"))
        finally:
            post_write_hooks[:] = hooks
        assert not env["core.user"].browse([u.id]).parceiro_id
        CA.garantir(conn)
        pid = env["core.user"].browse([u.id]).parceiro_id
        assert pid
        with CA._env_da_empresa(env, companies["A"]) as e:
            assert _parceiro(e, pid).nome == "Legado Antigo" and _parceiro(e, pid).eh_funcionario
        # o administrador e as empresas da demonstração também têm cadastro
        assert conn.execute("SELECT count(*) FROM core_company WHERE parceiro_id IS NULL").fetchone()[0] == 0
        assert conn.execute("SELECT parceiro_id IS NOT NULL FROM core_user WHERE login = 'admin'").fetchone()[0]


def test_parceiro_antigo_ligado_a_usuario_vira_cliente_na_subida(make_env, companies, conn):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create(_usuario(companies, nome="Funcionário Antigo"))
        pid = env["core.user"].browse([u.id]).parceiro_id
        _parceiro(env, pid).write({"eh_cliente": False})              # como nascia antes: só funcionário
        solto = env["core.parceiro"].create({"nome": "Funcionário Sem Usuário", "tipo_pessoa": "fisica",
                                             "eh_funcionario": True, "eh_cliente": False, "company_id": companies["A"]})
        CA.garantir(conn)                                             # a subida do sistema acerta quem já existia
        p = _parceiro(env, pid)
        assert p.eh_funcionario and p.eh_cliente
        assert _parceiro(env, solto.id).eh_cliente is False           # parceiro sem usuário ligado fica intocado
        assert CA.garantir(conn) == {"empresas": 0, "usuarios": 0, "falhas": 0}   # e repetir não faz nada


def test_parceiro_nao_serve_a_dois_e_apagar_o_parceiro_nao_apaga_o_usuario(make_env, companies, conn):
    with make_env("A", allowed="AB") as env:
        u1 = env["core.user"].create(_usuario(companies))
        u2 = env["core.user"].create(_usuario(companies, nome="Segundo Usuário"))
        p1 = env["core.user"].browse([u1.id]).parceiro_id
        with pytest.raises(Exception):
            with conn.transaction():                                                            # ponto de retorno: o erro não derruba o teste
                conn.execute("UPDATE core_user SET parceiro_id = %s WHERE id = %s", (p1, u2.id))     # índice único
        env["core.parceiro"].browse([p1]).archive()
        assert env["core.user"].browse([u1.id]).ativo is True


def test_criar_usuario_pela_tela_sem_parceiro_previo(make_env, companies, conn):
    """O caminho do Italo: cadastrar a Viviane direto, sem criar parceiro antes — ele nasce sozinho."""
    import re

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    login = f"viviane.{uuid.uuid4().hex[:6]}@loja.com.br"
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        novo = c.get("/configuracoes/usuarios/novo")
        assert novo.status_code == 200
        r = c.post("/configuracoes/usuarios", data={"nome": "Viviane", "login": login, "nova_senha": "segredo1",
                                                     "company_ids": [str(companies["A"])],
                                                     "company_id": str(companies["A"]), "ativo": "1"})
        assert "salv" in r.text, r.text[-2000:]
        uid = re.search(r"/configuracoes/usuarios/([0-9a-f-]{36})", str(r.url)).group(1)
    conn.rollback()   # encerra a leitura antiga: enxerga o que a tela gravou e confirmou
    pid = conn.execute("SELECT parceiro_id FROM core_user WHERE id = %s", (uid,)).fetchone()[0]
    assert pid
    with make_env("A", allowed="AB") as env:
        p = _parceiro(env, pid)
        assert p.eh_cliente and p.eh_funcionario


def test_login_do_usuario_precisa_ser_email_menos_o_admin(companies, conn):
    import re

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    base = {"nova_senha": "segredo1", "company_ids": [str(companies["A"])],
            "company_id": str(companies["A"]), "ativo": "1"}
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.post("/configuracoes/usuarios", data={**base, "nome": "Sem Email", "login": "sem.email"})
        assert "Não foi salvo" in r.text and "e-mail" in r.text
        conn.rollback()
        assert conn.execute("SELECT count(*) FROM core_user WHERE login = 'sem.email'").fetchone()[0] == 0
        login = f"com.email.{uuid.uuid4().hex[:6]}@loja.com.br"
        r = c.post("/configuracoes/usuarios", data={**base, "nome": "Com Email", "login": login})
        assert "salv" in r.text
        uid = re.search(r"/configuracoes/usuarios/([0-9a-f-]{36})", str(r.url)).group(1)
        # editar trocando o login para algo que não é e-mail também é recusado
        r = c.post(f"/configuracoes/usuarios/{uid}", data={**base, "nome": "Com Email", "login": "sem.email",
                                                           "nova_senha": ""})
        assert "e-mail" in r.text
        conn.rollback()
        assert conn.execute("SELECT login FROM core_user WHERE id = %s", (uid,)).fetchone()[0] == login
        # o admin continua como está: editar mantendo o login "admin" funciona
        conn.rollback()
        admin_id, eh_dev, tema = conn.execute(
            "SELECT id, is_developer, tema FROM core_user WHERE login = 'admin'").fetchone()
        dados = {"nome": "Administrador", "login": "admin", "is_admin": "1", "ativo": "1", "tema": tema or "system",
                 "company_ids": [str(v) for v in companies.values()], "company_id": str(companies["A"])}
        if eh_dev:
            dados["is_developer"] = "1"
        r = c.post(f"/configuracoes/usuarios/{admin_id}", data=dados)
        assert "use um e-mail válido" not in r.text


def test_formularios_de_empresa_e_usuario_mostram_o_cadastro_em_parceiros():
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        with db.init_pool().connection() as conn:
            cid, uid, pc, pu = conn.execute(
                "SELECT c.id, u.id, c.parceiro_id, u.parceiro_id FROM core_user u JOIN core_company c ON c.id = u.company_id "
                "WHERE u.login = 'admin'").fetchone()
        assert pc and pu                                                               # a subida do sistema preencheu os do administrador
        assert "Cadastro em Parceiros" in c.get(f"/configuracoes/empresas/{cid}").text
        assert "Cadastro em Parceiros" in c.get(f"/configuracoes/usuarios/{uid}").text
        r = c.get(f"/clientes/{pu}")
        assert r.status_code == 200 and "Administrador" in r.text                       # o parceiro do administrador abre na lista de clientes

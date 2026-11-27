"""QA — núcleo: formatadores e validação de documento, árvore de empresas, regras de empresa e de usuário, permissões.

Os casos estão em docs/qa/core.md. Tudo roda na transação desfeita do ``make_env``.
"""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_core import models as K
from mooduo.orm import AccessError, Environment, Filter
from mooduo.seed import cnpj_com_dv


def _env_de(env, user_id, company_id, allowed=None):
    """Outro ambiente na mesma conexão (mesma transação), para testar quem não é o usuário de sistema."""
    e2 = Environment(env.conn, user_id=user_id, company_id=company_id, company_ids=allowed or [company_id],
                     node_id=env.node_id, node_tag=env.node_tag)
    e2.apply_db_context()
    return e2


def _usuario(env, login, **kw):
    cids = kw.pop("company_ids", [env.company_id])
    return env["core.user"].create({"login": login, "nome": kw.pop("nome", f"Usuário {login}"), "nova_senha": "segredo1",
                                    "company_ids": cids, "company_id": kw.pop("company_id", cids[0]), **kw})


def _empresa(env, base, **kw):
    vals = {"razao_social": "QA Core Ltda", "cnpj": cnpj_com_dv(base), "uf": "AM", "municipio_ibge": "1302603",
            "segmento": "varejo", "regime_tributario": "simples"}
    vals.update(kw)
    return env["core.company"].create(vals)


def _id_usuario(conn, login):
    return conn.execute("SELECT id FROM core_user WHERE login = %s", (login,)).fetchone()[0]


# ------------------------------------------------------------------ formatadores
@pytest.mark.parametrize("entrada, esperado", [
    ("11222333000181", "11.222.333/0001-81"), (" 11222333000181 ", "11.222.333/0001-81"),
    ("123", "123"), ("", ""), (None, ""), ("112223330001811", "112223330001811"),
])
def test_deve_formatar_cnpj_somente_quando_tem_14_digitos(entrada, esperado):
    assert K.format_cnpj(entrada) == esperado


@pytest.mark.parametrize("entrada, esperado", [
    ("12345678909", "123.456.789-09"), ("11222333000181", "11.222.333/0001-81"), ("123", "123"), (None, ""), ("", ""),
])
def test_deve_formatar_documento_como_cpf_ou_cnpj_pelo_tamanho(entrada, esperado):
    assert K.format_doc(entrada) == esperado


@pytest.mark.parametrize("entrada, esperado", [
    ("11.222.333/0001-81", "11222333000181"), (None, ""), ("", ""), ("abc", ""), (123, "123"), ("a1 b2-c3", "123"),
])
def test_deve_extrair_so_digitos(entrada, esperado):
    assert K.only_digits(entrada) == esperado


@pytest.mark.parametrize("cnpj, valido", [
    ("11222333000181", True), ("11.222.333/0001-81", True), (cnpj_com_dv("123456780001"), True),
    ("11222333000180", False),            # dígito verificador errado
    ("11222333000191", False),
    ("00000000000000", False), ("11111111111111", False),       # repetidos
    ("1122233300018", False), ("112223330001811", False),       # tamanho
    ("", False), (None, False), ("abcdefghijklmn", False),
])
def test_deve_validar_cnpj_pelos_digitos_verificadores(cnpj, valido):
    assert K.cnpj_valido(cnpj) is valido


# ------------------------------------------------------------------ permissões
def test_deve_tratar_usuario_de_sistema_como_administrador_e_desenvolvedor(make_env):
    with make_env("A") as env:
        assert K.is_admin(env) is True and K.is_developer(env) is True


def test_deve_ler_admin_e_desenvolvedor_do_cadastro_do_usuario(make_env, conn):
    with make_env("A") as env:
        admin, ana = _id_usuario(conn, "admin"), _id_usuario(conn, "ana")
        assert K.is_admin(_env_de(env, admin, env.company_id)) is True
        assert K.is_admin(_env_de(env, ana, env.company_id)) is False
        assert K.is_developer(_env_de(env, ana, env.company_id)) is False
        conn.execute("UPDATE core_user SET is_developer = true WHERE id = %s", (ana,))
        assert K.is_developer(_env_de(env, ana, env.company_id)) is True


def test_deve_negar_admin_a_usuario_inativo_ou_inexistente(make_env, conn):
    with make_env("A") as env:
        admin = _id_usuario(conn, "admin")
        conn.execute("UPDATE core_user SET ativo = false WHERE id = %s", (admin,))
        assert K.is_admin(_env_de(env, admin, env.company_id)) is False
        assert K.is_admin(_env_de(env, uuid.uuid4(), env.company_id)) is False
        assert K.is_developer(_env_de(env, uuid.uuid4(), env.company_id)) is False


def test_deve_bloquear_criar_empresa_e_usuario_para_quem_nao_e_administrador(make_env, conn):
    with make_env("A") as env:
        ana = _env_de(env, _id_usuario(conn, "ana"), env.company_id)
        with pytest.raises(AccessError, match="Só administradores podem alterar as empresas"):
            _empresa(ana, "665544330001")
        with pytest.raises(AccessError, match="Só administradores podem alterar os usuários"):
            _usuario(ana, "novo.usuario")


def test_deve_bloquear_alteracao_de_empresa_por_quem_nao_e_administrador(make_env, conn):
    with make_env("A") as env:
        ana = _env_de(env, _id_usuario(conn, "ana"), env.company_id)
        with pytest.raises(AccessError, match="Só administradores"):
            ana["core.company"].browse([env.company_id]).write({"telefone": "123"})


# ------------------------------------------------------------------ árvore de empresas
def test_deve_listar_empresas_em_arvore_com_filial_abaixo_da_matriz(make_env, conn, companies):
    with make_env("A", allowed="AB") as env:
        arvore = K.company_tree(conn)
        pos = {cid: (i, nivel, pai) for i, (cid, _n, nivel, pai) in enumerate(arvore)}
        assert pos[companies["B"]][2] == companies["A"] and pos[companies["B"]][1] == 1
        assert pos[companies["A"]][0] < pos[companies["B"]][0] and pos[companies["A"]][1] == 0


def test_deve_subir_o_nivel_da_filial_quando_a_matriz_nao_esta_na_lista(make_env, conn, companies):
    with make_env("A") as env:
        so_filial = K.company_tree(conn, ids=[companies["B"]])
        assert [(c, n) for c, _nome, n, _p in so_filial] == [(companies["B"], 0)]
        assert K.company_tree(conn, ids=[]) == []


def test_deve_ocultar_empresa_arquivada_quando_so_ativas(make_env, conn, companies):
    with make_env("A", allowed="AB") as env:
        c = _empresa(env, "665544330019")
        c.write({"ativo": False})
        com = {i for i, *_ in K.company_tree(conn, only_active=False)}
        so_ativas = {i for i, *_ in K.company_tree(conn, only_active=True)}
        assert c.id in com and c.id not in so_ativas and companies["A"] in so_ativas


def test_deve_listar_descendentes_e_ancestrais(make_env, conn, companies):
    with make_env("A", allowed="AB") as env:
        assert companies["B"] in K.descendants(conn, companies["A"])         # outras filiais de testes anteriores não importam
        assert K.descendants(conn, companies["B"]) == []
        assert [i for i, _n in K.ancestors(conn, companies["B"])] == [companies["A"]]
        assert K.ancestors(conn, companies["A"]) == []
        assert K.ancestors(conn, uuid.uuid4()) == []


def test_deve_listar_ancestrais_em_ordem_da_mais_proxima_em_hierarquia_de_tres_niveis(make_env, conn, companies):
    with make_env("A", allowed="AB") as env:
        neta = _empresa(env, "665544330002", parent_id=companies["B"])
        assert [i for i, _n in K.ancestors(conn, neta.id)] == [companies["B"], companies["A"]]
        assert {companies["B"], neta.id} <= set(K.descendants(conn, companies["A"]))


# ------------------------------------------------------------------ empresa: validações
def test_deve_exigir_razao_social_da_empresa(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="razão social"):
            _empresa(env, "665544330003", razao_social="   ")


def test_deve_limpar_espacos_e_guardar_vazio_como_none_nos_textos_da_empresa(make_env):
    with make_env("A") as env:
        c = _empresa(env, "665544330004", nome_fantasia="  Loja QA  ", telefone="   ", bairro=" Centro ")
        assert c.nome_fantasia == "Loja QA" and c.telefone is None and c.bairro == "Centro"
        assert c.display_name.startswith("Loja QA (")


@pytest.mark.parametrize("ie, esperado", [("isento", "ISENTO"), ("Isenta", "ISENTO"), ("12.345.678-9", "123456789"),
                                          ("", None), ("  ", None)])
def test_deve_normalizar_inscricao_estadual_da_empresa(make_env, ie, esperado):
    with make_env("A") as env:
        assert _empresa(env, "665544330005", inscricao_estadual=ie).inscricao_estadual == esperado


@pytest.mark.parametrize("ie", ["1", "123456789012345"])
def test_deve_recusar_inscricao_estadual_fora_de_2_a_14_digitos(make_env, ie):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Inscrição estadual"):
            _empresa(env, "665544330006", inscricao_estadual=ie)


def test_deve_gravar_inscricao_municipal_em_maiusculas_sem_espacos(make_env):
    with make_env("A") as env:
        assert _empresa(env, "665544330007", inscricao_municipal=" ab 12 ").inscricao_municipal == "AB12"


@pytest.mark.parametrize("cep, esperado", [("69005-010", "69005010"), ("69005010", "69005010"), ("", None)])
def test_deve_normalizar_cep_da_empresa(make_env, cep, esperado):
    with make_env("A") as env:
        assert _empresa(env, "665544330008", cep=cep).cep == esperado


@pytest.mark.parametrize("cep", ["6900501", "690050101"])
def test_deve_recusar_cep_que_nao_tem_8_numeros(make_env, cep):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="CEP"):
            _empresa(env, "665544330009", cep=cep)


@pytest.mark.xfail(strict=True, reason="BUG-CORE-01 (docs/qa/BUGS_catalogo_clientes.md)")
@pytest.mark.parametrize("campo, valor", [("cep", "abc"), ("inscricao_estadual", "abc")])
def test_deve_recusar_cep_e_ie_digitados_so_com_letras_em_vez_de_apagar_o_valor(make_env, campo, valor):
    with make_env("A") as env:
        with pytest.raises(ValueError):
            _empresa(env, "665544330020", **{campo: valor})


@pytest.mark.parametrize("ibge", ["", "123456", "12345678", "abcdefg"])
def test_deve_recusar_codigo_ibge_do_municipio_com_tamanho_errado(make_env, ibge):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="IBGE"):
            _empresa(env, "665544330010", municipio_ibge=ibge)


@pytest.mark.parametrize("uf", ["XX", "", "a", "AMM"])
def test_deve_recusar_uf_fora_da_lista(make_env, uf):
    with make_env("A") as env:
        with pytest.raises(ValueError):
            _empresa(env, "665544330011", uf=uf)


def test_deve_aceitar_uf_em_minusculas_e_guardar_em_maiusculas(make_env):
    with make_env("A") as env:
        assert _empresa(env, "665544330012", uf=" ro ").uf == "RO"


def test_deve_recusar_segmento_ou_regime_vazio_e_usar_padrao_quando_omitidos(make_env):
    with make_env("A") as env:
        c = env["core.company"].create({"razao_social": "Padrões QA", "cnpj": cnpj_com_dv("665544330013"), "uf": "AM",
                                        "municipio_ibge": "1302603"})
        assert c.segmento == "varejo" and c.regime_tributario == "simples"
        with pytest.raises(ValueError, match="Segmento"):
            c.write({"segmento": ""})
        with pytest.raises(ValueError, match="Regime tributário"):
            c.write({"regime_tributario": ""})


def test_deve_recusar_cnpj_repetido_entre_empresas(make_env):
    import psycopg

    with make_env("A") as env:
        _empresa(env, "665544330014")
        with pytest.raises(psycopg.errors.UniqueViolation):
            _empresa(env, "665544330014", razao_social="Outra")


def test_deve_herdar_o_grupo_da_matriz_ao_criar_filial_e_calcular_crt(make_env, companies):
    with make_env("A", allowed="AB") as env:
        a = env["core.company"].browse([companies["A"]])
        f = _empresa(env, "665544330015", parent_id=companies["A"], regime_tributario="normal")
        assert f.group_id == a.group_id and f.crt == 3 and f.cnpj_raiz == f.cnpj[:8]


def test_deve_recusar_empresa_mae_que_e_a_propria_empresa_ou_uma_filial_dela(make_env, companies):
    with make_env("A", allowed="AB") as env:
        a = env["core.company"].browse([companies["A"]])
        with pytest.raises(ValueError, match="matriz dela mesma"):
            a.write({"parent_id": a.id})
        with pytest.raises(ValueError, match="é filial desta empresa"):
            a.write({"parent_id": companies["B"]})


def test_deve_recusar_arquivar_a_empresa_ativa_e_a_empresa_padrao_de_usuarios(make_env, companies):
    with make_env("A", allowed="ABC") as env:
        with pytest.raises(ValueError, match="Você está nesta empresa agora"):
            env["core.company"].browse([companies["A"]]).write({"ativo": False})
        with pytest.raises(ValueError, match="empresa padrão de"):
            env["core.company"].browse([companies["B"]]).write({"ativo": False})     # é a padrão do usuário 'bruno'


def test_deve_arquivar_empresa_sem_usuarios_padrao_e_reativar(make_env):
    with make_env("A") as env:
        c = _empresa(env, "665544330016")
        c.write({"ativo": False})
        assert env["core.company"].browse([c.id]).ativo is False
        c.write({"ativo": True})
        assert env["core.company"].browse([c.id]).ativo is True


def test_deve_gravar_fuso_e_moeda_da_empresa_como_configuracao_e_nao_como_coluna(make_env):
    from mooduo.addons.mooduo_settings.models import company_form_values

    with make_env("A") as env:
        c = _empresa(env, "665544330017")
        c.write({"fuso": "America/Manaus"})
        vals = company_form_values(env, c.id)
        assert vals["fuso"] == "America/Manaus"
        assert "fuso" not in {r[0] for r in env.conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name='core_company'").fetchall()}


def test_deve_registrar_a_empresa_nova_no_no_local_e_dar_acesso_ao_criador(make_env, conn, companies):
    with make_env("A") as env:
        admin = _id_usuario(conn, "admin")
        e2 = _env_de(env, admin, companies["A"])
        c = _empresa(e2, "665544330018")
        assert conn.execute("SELECT count(*) FROM sync_node_company WHERE company_id=%s", (c.id,)).fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM core_user_company WHERE user_id=%s AND company_id=%s",
                            (admin, c.id)).fetchone()[0] == 1


# ------------------------------------------------------------------ usuário
def test_deve_criar_usuario_com_login_em_minusculas_senha_com_hash_e_empresa_padrao(make_env):
    from mooduo.security import verify_password

    with make_env("A") as env:
        u = _usuario(env, "  Maria.Souza ")
        assert u.login == "maria.souza" and u.company_id == env.company_id
        assert u.display_name == "Usuário  Maria.Souza  (maria.souza)" or "maria.souza" in u.display_name
        hash_ = env.conn.execute("SELECT password_hash FROM core_user WHERE id=%s", (u.id,)).fetchone()[0]
        assert hash_ != "segredo1" and verify_password("segredo1", hash_)


@pytest.mark.parametrize("login", ["", "ab", "com espaco", "  "])
def test_deve_recusar_login_curto_vazio_ou_com_espaco(make_env, login):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Login"):
            _usuario(env, login)


def test_deve_recusar_login_repetido(make_env):
    import psycopg

    with make_env("A") as env:
        _usuario(env, "repetido.qa")
        with pytest.raises(psycopg.errors.UniqueViolation):
            _usuario(env, "repetido.qa", nome="Outro")


def test_deve_exigir_nome_do_usuario(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="nome do usuário"):
            _usuario(env, "sem.nome", nome="   ")


def test_deve_exigir_senha_inicial_de_pelo_menos_6_caracteres(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Defina uma senha inicial"):
            env["core.user"].create({"login": "sem.senha", "nome": "x", "company_ids": [env.company_id],
                                     "company_id": env.company_id})
        with pytest.raises(ValueError, match="pelo menos 6 caracteres"):
            env["core.user"].create({"login": "senha.curta", "nome": "x", "nova_senha": "12345",
                                     "company_ids": [env.company_id], "company_id": env.company_id})


def test_deve_trocar_a_senha_so_quando_nova_senha_e_informada(make_env):
    from mooduo.security import verify_password

    with make_env("A") as env:
        u = _usuario(env, "troca.senha")
        antes = env.conn.execute("SELECT password_hash FROM core_user WHERE id=%s", (u.id,)).fetchone()[0]
        u.write({"nome": "Novo nome"})
        assert env.conn.execute("SELECT password_hash FROM core_user WHERE id=%s", (u.id,)).fetchone()[0] == antes
        u.write({"nova_senha": "outra-senha"})
        depois = env.conn.execute("SELECT password_hash FROM core_user WHERE id=%s", (u.id,)).fetchone()[0]
        assert depois != antes and verify_password("outra-senha", depois)
        with pytest.raises(ValueError, match="pelo menos 6"):
            u.write({"nova_senha": "abc"})


def test_deve_exigir_ao_menos_uma_empresa_permitida(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Empresas permitidas"):
            env["core.user"].create({"login": "sem.empresa", "nome": "x", "nova_senha": "segredo1", "company_ids": []})


def test_deve_escolher_a_primeira_empresa_permitida_como_padrao_quando_nao_informada(make_env, companies):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"login": "padrao.auto", "nome": "x", "nova_senha": "segredo1",
                                     "company_ids": [companies["B"], companies["A"]]})
        assert u.company_id == companies["B"]


def test_deve_recusar_empresa_padrao_fora_das_permitidas(make_env, companies):
    with make_env("A", allowed="AB") as env:
        with pytest.raises(ValueError, match="Empresa padrão: precisa ser uma das empresas permitidas"):
            _usuario(env, "padrao.fora", company_ids=[companies["A"]], company_id=companies["B"])


def test_deve_zerar_modo_desenvolvedor_quando_o_acesso_de_desenvolvedor_e_retirado(make_env):
    with make_env("A") as env:
        u = _usuario(env, "dev.qa", is_developer=True)
        env.conn.execute("UPDATE core_user SET developer_mode = true WHERE id=%s", (u.id,))
        u.write({"is_developer": False})
        assert env.conn.execute("SELECT developer_mode FROM core_user WHERE id=%s", (u.id,)).fetchone()[0] is False


def test_deve_recusar_que_o_administrador_tire_o_proprio_acesso_ou_se_arquive(make_env, conn, companies):
    with make_env("A") as env:
        admin_id = _id_usuario(conn, "admin")
        eu = _env_de(env, admin_id, companies["A"])
        outro = _usuario(env, "outro.admin", is_admin=True)           # há mais de um admin: a regra do "último" não dispara
        with pytest.raises(ValueError, match="seu próprio acesso de administrador"):
            eu["core.user"].browse([admin_id]).write({"is_admin": False})
        with pytest.raises(ValueError, match="seu próprio usuário"):
            eu["core.user"].browse([admin_id]).write({"ativo": False})
        assert outro.is_admin is True


def test_deve_recusar_tirar_o_ultimo_administrador_ativo(make_env, conn):
    with make_env("A") as env:
        admin = env["core.user"].browse([_id_usuario(conn, "admin")])
        with pytest.raises(ValueError, match="único administrador ativo"):
            admin.write({"is_admin": False})
        with pytest.raises(ValueError, match="único administrador ativo"):
            admin.write({"ativo": False})


def test_deve_permitir_tirar_administrador_quando_existe_outro(make_env, conn):
    with make_env("A") as env:
        _usuario(env, "segundo.admin", is_admin=True)
        env["core.user"].browse([_id_usuario(conn, "admin")]).write({"is_admin": False})
        assert env["core.user"].browse([_id_usuario(conn, "admin")]).is_admin is False


def test_deve_usar_tema_automatico_e_nao_ser_admin_nem_dev_por_padrao(make_env):
    with make_env("A") as env:
        u = _usuario(env, "padroes.qa")
        assert u.tema == "system" and u.is_admin is False and u.is_developer is False and u.ativo is True


# ------------------------------------------------------------------ cadastros base
def test_deve_montar_nome_de_exibicao_do_produto_e_do_parceiro(make_env):
    with make_env("A") as env:
        p = env["core.produto"].create({"sku": "QA-CORE-1", "nome": "Café"})
        assert p.display_name == "[QA-CORE-1] Café"
        pf = env["core.parceiro"].create({"nome": "João", "tipo_pessoa": "fisica", "cpf": "12345678909"})
        sem = env["core.parceiro"].create({"nome": "Sem doc", "tipo_pessoa": "fisica"})
        pj = env["core.parceiro"].create({"razao_social": "Razão Ltda", "nome_fantasia": "Fantasia",
                                          "tipo_pessoa": "juridica", "cnpj": "11222333000181"})
        assert pf.display_name == "João — 123.456.789-09" and sem.display_name == "Sem doc"
        assert pj.display_name == "Razão Ltda — 11.222.333/0001-81"


def test_deve_listar_unidades_e_segmentos_validos_na_empresa(make_env):
    assert ("un", "Unidade (un)") in K.UNIDADES and len({u for u, _ in K.UNIDADES}) == len(K.UNIDADES)
    assert dict(K.SEGMENTOS).keys() == {"varejo", "restaurante", "servicos"}
    assert dict(K.REGIMES).keys() == {"simples", "simples_excesso", "normal", "presumido", "real", "mei"}
    assert len(K.UFS) == 27

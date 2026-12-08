"""Base com o perfil ``mooduo_interno`` (Etapas 1 e 1c do plano da base central), num banco de teste só dela.

Não roda sozinho nem na sessão normal do pytest: ``tests/test_perfil_mooduo_interno.py`` sobe um pytest filho com
``--confcutdir`` (sem o ``tests/conftest.py``, que instala tudo e popula a demonstração) e com o banco
``<banco de teste>_perfil``. Processo separado de propósito: o registro de modelos é global e o perfil vale por banco.

Cobre: ``criar-empresa`` (1 empresa, só o admin, nenhuma senha ``mooduo``, reexecução sem duplicar), módulos
instalados = fecho do perfil, tabelas de varejo ausentes, rotas de varejo 404, ``migrate`` de novo sem instalar nada,
``MOODUO_INSTALL_ALL=1`` e Instalar Estoque recusados, produto de serviço sem Estoque, NFS-e sim e NF-e/NFC-e não,
ciclo O.S. → fatura → NFS-e → recebimento → estorno sem varejo, e a regressão de um banco sem perfil.
"""

from __future__ import annotations

import os

import pytest

if os.environ.get("MOODUO_PERFIL_SUITE") != "1":          # só pelo teste-pai (banco e variáveis preparados por ele)
    pytest.skip("rodado por tests/test_perfil_mooduo_interno.py", allow_module_level=True)

import datetime as dt  # noqa: E402
import re  # noqa: E402
from decimal import Decimal as D  # noqa: E402

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402

from tests._banco_teste import e_banco_de_teste  # noqa: E402

BANCO = os.environ["MOODUO_DB_NAME"]
ADMIN_URL = os.environ["MOODUO_ADMIN_DATABASE_URL"]
CNPJ = "11222333000181"
PERFIL = "mooduo_interno"
TABELAS_VAREJO = (
    "estoque_movimento", "estoque_ponto", "entrada_nota", "entrada_item", "entrada_parcela", "entrada_cfop",
    "entrada_cfop_regra", "entrada_conferencia", "entrada_conferencia_item",
    "pos_venda", "pos_venda_item", "pos_pagamento", "pos_terminal", "pos_log", "pos_regra_grupo",
    "pos_caixa_impressora", "fin_caixa", "fin_sessao_caixa", "fin_movimento_caixa", "fin_sessao_forma",
    "escrituracao_geracao", "escrituracao_registro", "escrituracao_contabilista",
)
ROTAS_OCULTAS = ("/estoque", "/entrada", "/pdv", "/vendas", "/compras", "/dfe", "/fiscal/sped")


def _drop(nome: str) -> None:
    if not e_banco_de_teste(nome):
        raise RuntimeError(f"DROP DATABASE recusado em {nome!r}: não é um banco de teste.")
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nome)))


@pytest.fixture(scope="session", autouse=True)
def base():
    _drop(BANCO)
    _drop(os.environ["MOODUO_CLOUD_DB_NAME"])
    from mooduo import db
    from mooduo.cli import criar_empresa

    r = criar_empresa(PERFIL, CNPJ, "Mooduo Tecnologia Ltda", "Mooduo")
    yield r
    db.close_pool()


@pytest.fixture()
def conn(base):
    from mooduo import db
    from mooduo.config import settings

    c = db.connect(settings)
    yield c
    c.close()


@pytest.fixture()
def manifests():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    return load_manifests(settings.addons_path)


def _instalados(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}


def _do_disco(conn, manifests) -> set[str]:
    """Instalados que têm pasta em ``mooduo/addons`` (fora os módulos de dados que o Studio grava no banco)."""
    return {n for n in _instalados(conn) if n in manifests}


@pytest.fixture()
def env(conn, base):
    import uuid

    from mooduo import db
    from mooduo.orm import Environment

    cid = uuid.UUID(base["empresa_id"])
    node_id, tag = db.node_identity(conn)
    with conn.transaction(force_rollback=True):
        e = Environment(conn, user_id=None, company_id=cid, company_ids=[cid], node_id=node_id, node_tag=tag)
        e.apply_db_context()
        yield e


# --------------------------------------------------------------------------- instalação
def test_cria_uma_empresa_e_so_o_administrador_sem_senha_publica(conn, base):
    from mooduo.security import verify_password
    from mooduo.seed import SENHA_PUBLICA_ANTIGA

    assert base["criada"] is True and base["admin"] == "admin"
    assert conn.execute("SELECT count(*) FROM core_company").fetchone()[0] == 1
    cnpj, atividade, uf, ibge, regime = conn.execute(
        "SELECT cnpj, atividade, uf, municipio_ibge, regime_tributario FROM core_company").fetchone()
    assert (cnpj, atividade, uf, ibge, regime) == (CNPJ, "servicos", "RO", "1100205", "simples")
    usuarios = conn.execute("SELECT login, is_admin, password_hash FROM core_user").fetchall()
    assert [(u[0], u[1]) for u in usuarios] == [("admin", True)]
    assert not any(verify_password(SENHA_PUBLICA_ANTIGA, u[2]) for u in usuarios)
    assert verify_password(os.environ["MOODUO_ADMIN_PASSWORD"], usuarios[0][2])
    assert conn.execute("SELECT count(*) FROM sync_node_company").fetchone()[0] == 1
    assert conn.execute("SELECT nome FROM mooduo_install_profile").fetchone()[0] == PERFIL


def test_instalados_sao_exatamente_o_fecho_do_perfil(conn, manifests):
    from mooduo.addons.mooduo_core.segmentos import PERFIS, fecho_do_perfil

    fecho = set(fecho_do_perfil(PERFIL, manifests))
    assert _do_disco(conn, manifests) == fecho
    assert not (_instalados(conn) & set(PERFIS[PERFIL]["proibidos"]))
    assert {"mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_studio", "mooduo_clientes", "mooduo_catalogo",
            "mooduo_financeiro", "mooduo_fatura", "mooduo_service", "mooduo_dfe", "mooduo_fiscal_br",
            "mooduo_email"} <= fecho


def test_ramo_servicos_liga_so_o_app_servicos(conn):
    ligados = {m for m, a in conn.execute("SELECT module, ativo FROM core_company_module").fetchall() if a}
    assert ligados == {"mooduo_service"}


def test_so_a_nfse_habilitada(conn):
    row = conn.execute("SELECT fiscal_emite_nfe, fiscal_emite_nfce, fiscal_emite_cte, fiscal_emite_mdfe, "
                       "fiscal_emite_nfse FROM core_company").fetchone()
    assert row == (False, False, False, False, True)


def test_tabelas_de_varejo_nao_existem(conn):
    existentes = [t for t in TABELAS_VAREJO if conn.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0]]
    assert existentes == []


def test_reexecutar_criar_empresa_e_migrate_nao_duplica_nem_instala_fora_do_fecho(conn, manifests):
    from mooduo.cli import criar_empresa, migrate

    antes = _instalados(conn)
    r = criar_empresa(PERFIL, CNPJ, "Mooduo Tecnologia Ltda", "Mooduo")
    assert r["criada"] is False
    migrate()
    migrate()
    assert _instalados(conn) == antes
    assert conn.execute("SELECT count(*) FROM core_company").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM core_user").fetchone()[0] == 1


def test_criar_empresa_recusa_outro_cnpj_e_outro_perfil_e_sem_senha(monkeypatch):
    from mooduo.cli import criar_empresa
    from mooduo.modules.installer import PerfilError, gravar_perfil

    with pytest.raises(PerfilError, match="outra empresa"):
        criar_empresa(PERFIL, "11444777000161", "Outra Ltda")
    with pytest.raises(PerfilError, match="CNPJ inválido"):
        criar_empresa(PERFIL, "11222333000100", "Mooduo")
    with pytest.raises(PerfilError, match="desconhecido"):
        criar_empresa("varejo_qualquer", CNPJ, "Mooduo")
    monkeypatch.setenv("MOODUO_ADMIN_PASSWORD", "")
    with pytest.raises(PerfilError, match="MOODUO_ADMIN_PASSWORD"):
        criar_empresa(PERFIL, CNPJ, "Mooduo")
    from mooduo import db
    from mooduo.addons.mooduo_core import segmentos
    from mooduo.config import settings

    monkeypatch.setitem(segmentos.PERFIS, "outro", dict(segmentos.PERFIS[PERFIL]))
    with db.connect(settings) as c, pytest.raises(PerfilError, match="já tem o perfil"):
        gravar_perfil(c, "outro")


def test_criar_empresa_recusa_seed_demo_e_install_all(monkeypatch):
    from mooduo.cli import criar_empresa
    from mooduo.config import settings
    from mooduo.modules.installer import PerfilError

    monkeypatch.setattr(settings, "seed_demo", True)
    with pytest.raises(PerfilError, match="MOODUO_SEED_DEMO"):
        criar_empresa(PERFIL, CNPJ, "Mooduo")
    monkeypatch.setattr(settings, "seed_demo", False)
    monkeypatch.setenv("MOODUO_INSTALL_ALL", "1")
    with pytest.raises(PerfilError, match="MOODUO_INSTALL_ALL"):
        criar_empresa(PERFIL, CNPJ, "Mooduo")


def test_install_all_com_install_all_1_aborta(conn, monkeypatch):
    from mooduo.config import settings
    from mooduo.modules.installer import PerfilError, install_all

    antes = _instalados(conn)
    monkeypatch.setenv("MOODUO_INSTALL_ALL", "1")
    with pytest.raises(PerfilError, match="MOODUO_INSTALL_ALL=1"):
        install_all(conn, settings.addons_path)
    assert _instalados(conn) == antes


@pytest.mark.parametrize("modulo", ["mooduo_estoque", "mooduo_entrada", "mooduo_pos_retail", "mooduo_frete",
                                    "mooduo_website"])
def test_instalar_modulo_proibido_e_recusado(conn, modulo):
    from mooduo.config import settings
    from mooduo.modules.installer import a_instalar, instalar_modulo

    with pytest.raises(ValueError, match="fora do perfil da instalação"):
        a_instalar(conn, settings.addons_path, modulo)
    with pytest.raises(ValueError, match="fora do perfil da instalação"):
        instalar_modulo(conn, settings.addons_path, modulo)
    assert modulo not in _instalados(conn)


def test_modelos_de_varejo_nao_existem_para_o_env(env):
    import mooduo.web.app  # noqa: F401 — as rotas fixas importam o código da Entrada e do PDV (registram os modelos)
    from mooduo.orm.registry import registry

    assert "estoque.movimento" in registry and "entrada.cfop_regra" in registry   # registrados, mas fora do banco
    for modelo in ("estoque.movimento", "estoque.ponto", "entrada.nota", "entrada.cfop_regra", "pos.venda", "fin.caixa"):
        assert modelo not in env, modelo
    for modelo in ("core.produto", "core.parceiro", "svc.ordem", "fin.movimento", "venda.pedido", "fiscal.emitido"):
        assert modelo in env, modelo


# --------------------------------------------------------------------------- web
def _csrf_como_o_navegador() -> None:
    """Como em tests/conftest.py (que este pytest filho não carrega): todo POST leva o X-CSRF-Token do cookie."""
    from starlette.testclient import TestClient

    if getattr(TestClient, "_mooduo_csrf", False):
        return
    original = TestClient.request

    def request(self, method, url, *args, **kwargs):
        if method.upper() not in ("GET", "HEAD", "OPTIONS"):
            token = self.cookies.get("mooduo_csrf")
            if token:
                kwargs["headers"] = {**dict(kwargs.get("headers") or {}), "X-CSRF-Token": token}
        return original(self, method, url, *args, **kwargs)

    TestClient.request = request
    TestClient._mooduo_csrf = True


@pytest.fixture()
def web(base):
    _csrf_como_o_navegador()
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        r = c.post("/login", data={"login": "admin", "senha": os.environ["MOODUO_ADMIN_PASSWORD"]},
                   follow_redirects=False)
        assert r.status_code in (302, 303), r.text[:300]
        yield c


def test_health_e_telas_que_ficam(web):
    assert web.get("/health").status_code == 200
    for caminho in ("/", "/servicos", "/clientes", "/produtos", "/financeiro/movimentos", "/financeiro/contas", "/fiscal",
                    "/conta/menus", "/servicos/agenda"):
        r = web.get(caminho, follow_redirects=True)
        assert r.status_code == 200, (caminho, r.status_code, r.text[:300])


@pytest.mark.parametrize("caminho", [*ROTAS_OCULTAS, "/estoque/movimentos", "/vendas/novo", "/compras/novo",
                                     "/pdv/caixas", "/fiscal/sped/geracoes", "/devolucao-venda/nova",
                                     "/devolucao-compra", "/entrada/conferencias", "/dfe/buscar"])
def test_rotas_de_varejo_404_para_o_admin(web, caminho):
    r = web.get(caminho, follow_redirects=False)
    assert r.status_code == 404, (caminho, r.status_code)


def test_produto_de_servico_abre_e_salva_sem_estoque(web, env):
    r = web.post("/produtos", data={"nome": "Implantação Mooduo", "sku": "SRV-IMPL", "preco_base": "500,00",
                                    "mao_de_obra": "1"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:500]
    destino = r.headers["location"]
    m = re.search(r"/produtos/([0-9a-f-]{36})", destino)
    assert m, destino
    pid = m.group(1)
    assert web.get(f"/produtos/{pid}").status_code == 200
    r = web.post(f"/produtos/{pid}", data={"nome": "Implantação Mooduo (plano)", "sku": "SRV-IMPL",
                                           "preco_base": "550,00", "mao_de_obra": "1"}, follow_redirects=False)
    assert r.status_code in (200, 302, 303), r.text[:500]
    assert web.get(f"/produtos/{pid}").status_code == 200


def test_mensagens_instalado_e_telas_abrem(web, conn, base):
    """Mensagens e atividades vem por padrao (plano de Mensagens rev 1.6): instalado e com as telas no ar."""
    import uuid

    from mooduo import db
    from mooduo.orm import Environment

    assert "mooduo_mensagens" in _instalados(conn)
    cid = uuid.UUID(base["empresa_id"])
    node_id, tag = db.node_identity(conn)
    with conn.transaction():                                   # gravada de verdade: a tela lê por outra conexão
        e = Environment(conn, user_id=None, company_id=cid, company_ids=[cid], node_id=node_id, node_tag=tag)
        e.apply_db_context()
        cli = e["core.parceiro"].create({"nome": "Cliente da conversa", "eh_cliente": True})
        ordem = e["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Conversa", "atende": "equipamento"})
    for caminho in (f"/servicos/{ordem.id}/conversa", "/servicos/atividades", "/servicos/atividades/tipos",
                    "/servicos/atividades/planos"):
        r = web.get(caminho, follow_redirects=True)
        assert r.status_code == 200, (caminho, r.status_code, r.text[:300])
    r = web.post(f"/servicos/{ordem.id}/conversa/nota", data={"corpo": "Nota interna da implantação"},
                 follow_redirects=False)
    assert r.status_code in (200, 302, 303), (r.status_code, r.text[:300])
    with conn.transaction():
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(cid) + "}",))
        n = conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo LIKE %s",
                         ("%Nota interna da implantação%",)).fetchone()[0]
    assert n == 1


def test_estoque_atual_do_produto_e_zero_sem_o_livro_de_estoque(env):
    from mooduo.addons.mooduo_catalogo.models import _disponivel_do_produto

    p = env["core.produto"].create({"sku": "SRV-HORA", "nome": "Hora de suporte", "preco_base": D("120")})
    assert _disponivel_do_produto(env["core.produto"].browse([p.id])) == D("0")   # antes: UndefinedTable


# --------------------------------------------------------------------------- fiscal e ciclo da O.S. (1c)
@pytest.fixture()
def nfse_simulada(monkeypatch):
    """ADN simulado (como em tests/test_fiscal_faturamento.py): nada sai para a rede."""
    import httpx

    from mooduo.addons.mooduo_fiscal_br import faturamento as FT
    from mooduo.addons.mooduo_fiscal_br import servico as FS
    from tests.test_fiscal_nfse import ADN_ASSINADOR, sucesso

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura

    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"MOODUO TESTE:{CNPJ}")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=30)).sign(chave, hashes.SHA256()))
    assinador = assinatura.AssinadorA1(chave, cert)
    ADN_ASSINADOR[:] = [assinador]
    chamadas = []
    sessao = httpx.Client(transport=httpx.MockTransport(
        lambda req: (chamadas.append((req.method, req.url.path)), sucesso(req))[1]))
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: {
        "fiscal.nfse_serie": 1, "fiscal.nfse_ctribnac": "010501", "fiscal.nfse_aliquota_iss": None})
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    return chamadas


def _dados_da_empresa(env):
    env.conn.execute("UPDATE core_company SET logradouro='RUA TESTE', numero='100', bairro='CENTRO', cep='76800000', "
                     "inscricao_municipal='12345' WHERE id=%s", (env.company_id,))


def _cliente(env):
    return env["core.parceiro"].create({
        "nome": "Cliente da Mooduo Ltda", "cpf_cnpj": "98765432000198", "tipo_pessoa": "juridica", "eh_cliente": True,
        "estado": "RO", "municipio_ibge": "1100205", "logradouro": "RUA B", "numero": "5", "bairro": "CENTRO",
        "cidade": "Porto Velho", "cep": "76800000"})


def _ordem_com_peca_e_servico(env, cli):
    from mooduo.orm import Filter

    tipo = env["catalogo.tipo_produto"].search(Filter.eq("codigo", "09"), limit=1)
    serv = env["core.produto"].create({"sku": "SRV-SUP", "nome": "Suporte tecnico", "uom": "un", "mao_de_obra": True,
                                       **({"tipo_produto": tipo.id} if tipo else {}), "preco_base": D("200")})
    peca = env["core.produto"].create({"sku": "PEC-CABO", "nome": "Cabo de rede", "preco_base": D("15")})
    return env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Implantação", "atende": "equipamento",
                                    "item_ids": [
                                        ("create", {"produto_id": peca.id, "tipo": "peca", "quantidade": D("2"),
                                                    "preco_unitario": D("15")}),
                                        ("create", {"produto_id": serv.id, "tipo": "servico", "quantidade": D("1"),
                                                    "preco_unitario": D("200")})]})


def test_ciclo_os_fatura_nfse_recebimento_e_estorno_sem_varejo(env, nfse_simulada):
    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.addons.mooduo_fiscal_br import faturamento as FT
    from mooduo.addons.mooduo_fiscal_br import servico as FS
    from mooduo.addons.mooduo_service import servico as S
    from mooduo.orm import Filter

    _dados_da_empresa(env)
    ordem = _ordem_com_peca_e_servico(env, _cliente(env))
    fat = S.receber(env, ordem, emitir_nfse=False)
    assert fat.estado == "lancado" and fat.valor_total == D("230.00")
    assert env["svc.ordem"].browse([ordem.id]).estado == "fechada"
    r = FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=dt.datetime(2026, 12, 7, 10, tzinfo=dt.timezone.utc))
    assert r.situacao == "autorizada" and ("POST", "/API/SefinNacional/nfse") in nfse_simulada
    for doc in ("nfe", "nfce"):
        with pytest.raises(FS.EmissaoNaoHabilitada) as e:
            FT.emitir_fatura(env, fat.id, documento=doc)
        assert e.value.codigo == "nao_habilitada"
    contra = next(ln for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", fat.id))
                  if ln.tipo_linha == "contrapartida")
    dia = F.diarios_de_pagamento(env)[0]
    pag = F.pagar_ou_receber(env, contra.id, dia.id)
    assert pag is not None
    [parcela] = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))
    assert parcela.situacao != "aberta"
    F.estornar_movimento(env, env["fin.movimento"].browse([pag.id]))
    [parcela] = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))
    assert parcela.situacao == "aberta"
    # a fatura com NFS-e autorizada só estorna depois de cancelar a nota (regra do fiscal): o estorno da O.S. vai na
    # outra ordem, sem nota


def test_os_recebida_e_estornada_sem_varejo(env):
    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.addons.mooduo_service import servico as S
    from mooduo.orm import Filter

    ordem = _ordem_com_peca_e_servico(env, _cliente(env))
    fat = S.receber(env, ordem, emitir_nfse=False)
    contra = next(ln for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", fat.id))
                  if ln.tipo_linha == "contrapartida")
    pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id)
    F.estornar_movimento(env, env["fin.movimento"].browse([pag.id]))
    S.estornar(env, ordem)
    ordem = env["svc.ordem"].browse([ordem.id])
    assert ordem.estado == "aberta" and not ordem.movimento_id
    assert env["fin.movimento"].browse([fat.id]).estornado
    de_novo = S.receber(env, ordem, emitir_nfse=False)
    assert de_novo.id != fat.id and de_novo.estado == "lancado"


def test_os_recebida_sem_estoque_nao_baixa_nem_quebra(env):
    from mooduo.addons.mooduo_service import balcao as B
    from mooduo.addons.mooduo_service import servico as S

    ordem = _ordem_com_peca_e_servico(env, _cliente(env))
    assert S._garantir_estoque(env) is None and S._ponto_existente(env) is None
    st = B.situacao(env, env["svc.ordem"].browse([ordem.id]))
    assert st["sessao"] is None and st["total"] == D("230.00")
    with pytest.raises(S.OsErro, match="Caixa não está instalado"):
        B.abrir_caixa(env, None)
    fat = S.receber(env, ordem, emitir_nfse=False)
    assert fat.estado == "lancado"


# --------------------------------------------------------------------------- regressão: banco sem perfil
def test_sem_perfil_install_all_instala_o_mesmo_conjunto_de_hoje(manifests, monkeypatch):
    """Banco novo sem perfil e sem MOODUO_INSTALL_ALL: o alvo é todo módulo instalável não sob demanda (com os
    ``auto_install``), como antes do perfil existir."""
    from psycopg.conninfo import make_conninfo

    from mooduo.config import settings
    from mooduo.modules.installer import install_all, perfil_gravado
    from mooduo.modules.manifest import auto_install_candidates, resolve_order

    monkeypatch.delenv("MOODUO_INSTALL_ALL", raising=False)
    nome = BANCO + "_semperfil"
    _drop(nome)
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
            sql.Identifier(nome), sql.Identifier(settings.db_user)))
    try:
        with psycopg.connect(make_conninfo(settings.app_dsn, dbname=nome), autocommit=True) as c:
            ordem = install_all(c, settings.addons_path)
            assert perfil_gravado(c) is None
            inst = {r[0] for r in c.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")
                    if r[0] in manifests}                  # fora os módulos de dados que as migrações gravam
        alvo = [n for n, m in manifests.items() if m.installable and not m.auto_install and not m.on_demand]
        esperado = resolve_order(manifests, alvo)
        for extra in auto_install_candidates(manifests, set(esperado)):
            esperado = resolve_order(manifests, esperado + [extra])
        assert ordem == esperado and inst == set(esperado)
        assert {"mooduo_estoque", "mooduo_entrada", "mooduo_pos_base", "mooduo_pos_retail",
                "mooduo_escrituracao"} <= inst                       # clientes continuam recebendo o varejo
    finally:
        _drop(nome)

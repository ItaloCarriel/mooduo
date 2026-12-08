"""Console da equipe Mooduo (mooduo_console): JWT do Access, equipe e papéis, blocos (dado, vazio e erro) e isolamento do ERP."""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

import mooduo_console
from mooduo_console.access import ChavesEstaticas, ConfigAccess
from mooduo_console.app import criar_app
from mooduo_console.dados import FonteVazia
from mooduo_console.equipe import EquipeEnv
from mooduo_console.exemplo import FonteExemplo
from mooduo_console.fonte_mooduo import FonteMooduo
from mooduo_console.identidade import Identidade
from tests.qa_helpers import empresa_isolada  # noqa: F401  (fixture)
from tests.qa_helpers import env_commit

CFG = ConfigAccess("mooduo.cloudflareaccess.com", "aud-do-console")
_CHAVE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OUTRA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EQUIPE = "marina@mooduo.test|Marina Souza|vendedor;carla@mooduo.test|Carla Mendes|suporte;ana@mooduo.test|Ana Admin|admin;sem@mooduo.test|Sem Papel|"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt(email="marina@mooduo.test", chave=_CHAVE, kid="k1", alg="RS256", **claims) -> str:
    c = {"email": email, "aud": [CFG.aud], "iss": CFG.iss, "exp": int(time.time()) + 600, **claims}
    h = _b64(json.dumps({"alg": alg, "kid": kid}).encode()) + "." + _b64(json.dumps(c).encode())
    sig = chave.sign(h.encode(), padding.PKCS1v15(), hashes.SHA256()) if alg == "RS256" else b""
    return h + "." + _b64(sig)


def cliente(fonte=None, **kw) -> TestClient:
    ident = Identidade(ChavesEstaticas({"k1": _CHAVE.public_key()}), CFG, EquipeEnv(EQUIPE))
    return TestClient(criar_app(fonte or FonteVazia(), ident, **kw))


def get(c, caminho="/", token=None):
    return c.get(caminho, headers={"Cf-Access-Jwt-Assertion": token} if token else {})


@pytest.fixture(autouse=True)
def _sem_dev(monkeypatch):
    monkeypatch.delenv("MOODUO_CONSOLE_IDENTIDADE", raising=False)
    monkeypatch.delenv("MOODUO_CONSOLE_DADOS", raising=False)


# ---------------------------------------------------------------- JWT (401) e equipe (403)
def test_sem_jwt_401():
    c = cliente()
    assert get(c).status_code == 401
    assert get(c, "/parte/agenda").status_code == 401


def test_jwt_valido_200():
    assert get(cliente(), "/", jwt()).status_code == 200


@pytest.mark.parametrize(
    "token",
    [
        jwt(exp=int(time.time()) - 5),
        jwt(aud=["outro-app"]),
        jwt(aud="outro-app"),
        jwt(iss="https://outro.cloudflareaccess.com"),
        jwt(chave=_OUTRA),
        jwt(kid="desconhecido"),
        jwt(alg="none"),
        jwt(nbf=int(time.time()) + 3600),
        "lixo",
        "a.b.c",
    ],
)
def test_jwt_invalido_401(token):
    assert get(cliente(), "/", token).status_code == 401


def test_cabecalho_de_email_sozinho_nao_vale():
    r = cliente().get("/", headers={"Cf-Access-Authenticated-User-Email": "ana@mooduo.test"})
    assert r.status_code == 401


def test_acesso_sem_configuracao_falha_fechado():
    c = TestClient(criar_app(FonteVazia(), Identidade(None, None, EquipeEnv(EQUIPE))))
    assert get(c, "/", jwt()).status_code == 401


def test_email_valido_fora_da_equipe_403():
    assert get(cliente(), "/", jwt("estranho@exemplo.com")).status_code == 403
    assert get(cliente(), "/", jwt("sem@mooduo.test")).status_code == 403  # na lista, mas sem papel


def test_health_sem_login():
    assert cliente().get("/health").json()["ok"] is True


def test_dev_recusado_em_producao(monkeypatch):
    monkeypatch.setenv("MOODUO_CONSOLE_IDENTIDADE", "dev")
    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    assert get(cliente()).status_code == 401
    monkeypatch.setenv("MOODUO_AMBIENTE", "desenvolvimento")
    assert get(cliente()).status_code == 200


# ---------------------------------------------------------------- papéis
def test_vendedor_so_ve_o_painel_dele():
    c = cliente()
    t = jwt("marina@mooduo.test")
    r = get(c, "/", t)
    assert 'data-bloco="funil"' in r.text and 'data-bloco="fila"' not in r.text
    assert "Visão" not in r.text and "Todos" not in r.text  # um papel só: sem seletor
    assert get(c, "/?visao=suporte", t).status_code == 403
    assert get(c, "/parte/fila", t).status_code == 404


def test_suporte_so_ve_o_painel_dele():
    r = get(cliente(), "/", jwt("carla@mooduo.test"))
    assert 'data-bloco="fila"' in r.text and 'data-bloco="funil"' not in r.text
    assert 'class="cd-seg cd-meus"' not in r.text


def test_admin_ve_todas_as_visoes_e_todos():
    c, t = cliente(), jwt("ana@mooduo.test")
    r = get(c, "/?visao=tecnico&escopo=todos", t)
    assert r.status_code == 200 and "Visão" in r.text and 'aria-current="true">Todos' in r.text
    assert 'data-bloco="funil"' in get(c, "/?visao=vendedor", t).text


def test_escopo_todos_so_para_admin():
    r = get(cliente(), "/?escopo=todos", jwt("marina@mooduo.test"))
    assert r.status_code == 200 and "Todos" not in r.text


# ---------------------------------------------------------------- blocos: dado, vazio e erro
def test_estado_vazio_nao_inventa_numero():
    r = get(cliente(), "/", jwt("carla@mooduo.test"))
    assert r.text.count("cd-vazio") >= 5 and "Sem dados ainda" in r.text and "cd-erro" not in r.text
    assert "Marina" not in r.text and "Mercadinho" not in r.text  # nada de exemplo na fonte vazia


def test_fonte_exemplo_mostra_dados_ficticios():
    r = get(cliente(FonteExemplo()), "/", jwt("carla@mooduo.test"))
    assert "Barbearia Navalha Fina" in r.text and "cd-erro" not in r.text and "<svg" in r.text


class _Quebrada(FonteExemplo):
    def bloco(self, nome, ctx):
        if nome == "saude":
            raise RuntimeError("banco caiu com senha=segredo")
        return super().bloco(nome, ctx)


def test_erro_so_no_bloco_e_sem_vazar_detalhe():
    c = cliente(_Quebrada())
    r = get(c, "/", jwt("carla@mooduo.test"))
    assert r.status_code == 200 and r.text.count("cd-erro") == 1 and "Tentar de novo" in r.text
    assert "segredo" not in r.text and "Barbearia Navalha Fina" in r.text  # os outros blocos seguem
    p = get(c, "/parte/saude", jwt("carla@mooduo.test"))
    assert p.status_code == 200 and "cd-erro" in p.text and "segredo" not in p.text


def test_dado_da_fonte_e_escapado():
    class F(FonteExemplo):
        def bloco(self, nome, ctx):
            if nome == "fila":
                d = super().bloco(nome, ctx)
                d["itens"][0]["cliente"] = "<script>alert(1)</script>"
                return d
            return super().bloco(nome, ctx)

    r = get(cliente(F()), "/", jwt("carla@mooduo.test"))
    assert "<script>alert(1)" not in r.text and "&lt;script&gt;" in r.text


def test_parcial_devolve_so_o_main():
    r = get(cliente(FonteExemplo()), "/?visao=suporte&parcial=1", jwt("ana@mooduo.test"))
    assert r.text.startswith('<main class="cd-conteudo"') and "<html" not in r.text


def test_nenhum_botao_abre_base_fora_do_login():
    class F(FonteExemplo):
        def bloco(self, nome, ctx):
            if nome == "acesso":
                return [dict(nome="Cliente X", descricao="x", tom="ok", situacao="No ar", login="https://x.mooduo.com.br/login")]
            return super().bloco(nome, ctx)

    t = get(cliente(F()), "/", jwt("marina@mooduo.test")).text
    assert 'href="https://x.mooduo.com.br/login"' in t and "Abrir base" not in t and "Abrir demo" not in t


# ---------------------------------------------------------------- isolamento do ERP
def test_console_nao_depende_do_erp():
    raiz = Path(mooduo_console.__file__).parent
    for arq in raiz.rglob("*"):
        if arq.suffix in {".html", ".css", ".js", ".py"}:
            t = arq.read_text(encoding="utf-8")
            assert 'extends "base.html"' not in t and "@import" not in t and "mooduo.web" not in t, arq.name
    base = (raiz / "templates" / "console_base.html").read_text(encoding="utf-8")
    assert base.count("<link") == 1 and "/static/console.css" in base


def test_paginas_nao_tem_navbar_do_erp():
    t = get(cliente(), "/", jwt()).text
    assert "cd-lat" in t and "o-navbar" not in t and "mooduo.css" not in t and "apple.css" not in t


# ---------------------------------------------------------------- fonte Mooduo
def test_fonte_mooduo_sem_banco_e_vazia():
    f = FonteMooduo(url="", empresa_id="")
    assert not f.ligada and f.bloco("fila", None) is None and f.kpis(None) == {} and f.contadores(None) == {}


def test_fonte_mooduo_recusa_empresa_invalida():
    with pytest.raises(RuntimeError):
        FonteMooduo(url="postgresql://x", empresa_id="1; DROP TABLE x")


def _url_teste() -> str:
    e = os.environ
    return f"postgresql://{e['MOODUO_DB_USER']}:{e['MOODUO_DB_PASSWORD']}@{e['MOODUO_DB_HOST']}:{e['MOODUO_DB_PORT']}/{e['MOODUO_DB_NAME']}"


def test_fonte_mooduo_le_os_do_erp_e_e_somente_leitura(empresa_isolada):
    # A FonteMooduo lê por outra conexão, então a OS precisa estar confirmada. Fica numa empresa só do teste
    # (apagada no fim) para não sobrar uma OS aberta na Empresa A, que o painel do ramo e o relatório do salão contam.
    cid = empresa_isolada.id
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Console Teste", "tipo_pessoa": "fisica", "eh_cliente": True})
        env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "equipamento"})
    f = FonteMooduo(_url_teste(), str(cid))
    fila = f.bloco("fila", None)
    assert fila and any(i["cliente"] == "Cliente Console Teste" for i in fila["itens"])
    assert f.bloco("situacao", None)["fatias"] and f.bloco("agenda", None) == []
    assert f.contadores(None).get("suporte")
    assert f.bloco("saude", None) is None and f.bloco("funil", None) is None  # sem fonte ainda (C3/C4)
    import psycopg

    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        f._consultar("DELETE FROM svc_ordem WHERE company_id = %s")


# ---------------------------------------------------------------- revisão C1 (Design)
def test_grade_marca_a_visao():
    t = get(cliente(), "/?visao=tecnico", jwt("ana@mooduo.test")).text
    assert 'class="cd-grade v-tecnico"' in t


def test_vazios_com_acao_icone_e_botoes_da_faixa():
    v = get(cliente(), "/", jwt("marina@mooduo.test")).text
    assert "Nenhum lead neste mês" in v and 'class="cd-bt pri" href="#">Novo lead' in v and 'class="cd-bt sec" href="#">Novo lead' in v
    assert 'href="#">Agendar demo' in v and '<div class="cd-vazio"><svg class="ic"' in v
    s = get(cliente(), "/", jwt("carla@mooduo.test")).text
    assert 'class="cd-bt sec" href="#">Novo chamado' in s and "Pegar o próximo da fila" in s


def test_tecnico_so_ve_chamados_de_campo_e_sem_demos():
    t = get(cliente(FonteExemplo()), "/?visao=tecnico", jwt("ana@mooduo.test")).text
    assert "Chamados de campo · 4" in t and "Não consigo imprimir a OS" in t and "Dúvida sobre a tributação" not in t
    assert t.count('cd-tag urgente') == 1 and "Ver visitas de hoje" in t
    assert "Demo · " not in t
    # fonte sem o campo "campo" (hoje, a fonte Mooduo): fila do técnico vazia
    class SemCampo(FonteExemplo):
        def bloco(self, nome, ctx):
            d = super().bloco(nome, ctx)
            if nome == "fila":
                d = dict(d, itens=[{k: v for k, v in i.items() if k != "campo"} for i in d["itens"]])
            return d

    v = get(cliente(SemCampo()), "/?visao=tecnico", jwt("ana@mooduo.test")).text
    assert "Nenhum chamado de campo por enquanto" in v and "<h4>Chamados de campo</h4><p>Nenhum chamado de campo</p>" in v
    assert 'href="#">Abrir Suporte</a></div>' in v and "Novo chamado" not in v.split('id="b-fila"')[1].split("</section>")[0]
    vz = get(cliente(), "/?visao=implantador", jwt("ana@mooduo.test")).text
    assert "Abrir implantações" in vz and "Agendar treinamento" in vz


def test_saude_no_celular_so_mostra_rejeitadas_maior_que_zero():
    t = get(cliente(FonteExemplo()), "/", jwt("carla@mooduo.test")).text
    assert "9 NF-e rejeitadas (7 d)" in t and "0 NF-e rejeitadas" not in t and "— NF-e rejeitadas" not in t


# ---------------------------------------------------------------- telas da lateral (montagem do Design, D1 a D9)
EQUIPE_TELAS = (
    "marina@mooduo.test|Marina Souza|vendedor;rafael@mooduo.test|Rafael Lima|implantador;paulo@mooduo.test|Paulo Reis|tecnico;"
    "carla@mooduo.test|Carla Mendes|suporte;ana@mooduo.test|Ana Admin|admin"
)
# O pytest importa todos os módulos de teste na coleta, no início da sessão. Um JWT gerado aqui com a validade
# padrão (10 min) já chega vencido quando estes testes rodam depois de outros arquivos na suíte inteira (401).
# Por isso estes tokens valem 1 dia; o teste de token expirado passa um ``exp`` no passado.
_UM_DIA = 24 * 3600
MARINA, RAFAEL, PAULO, CARLA, ANA = (jwt(e, exp=int(time.time()) + _UM_DIA)
                                    for e in ("marina@mooduo.test", "rafael@mooduo.test", "paulo@mooduo.test",
                                              "carla@mooduo.test", "ana@mooduo.test"))


def cliente_telas(fonte=None) -> TestClient:
    ident = Identidade(ChavesEstaticas({"k1": _CHAVE.public_key()}), CFG, EquipeEnv(EQUIPE_TELAS))
    return TestClient(criar_app(fonte or FonteExemplo(), ident))


def post(c, caminho, token=None, **kw):
    return c.post(caminho, headers={"Cf-Access-Jwt-Assertion": token} if token else {}, follow_redirects=False, **kw)


TELAS = ["/clientes", "/vendas", "/implantacao", "/suporte", "/agenda", "/demos", "/configuracoes"]


@pytest.mark.parametrize("rota", TELAS)
def test_telas_exigem_jwt(rota):
    assert get(cliente_telas(), rota).status_code == 401


@pytest.mark.parametrize(
    "token,permitidas",
    [
        (MARINA, {"/clientes", "/vendas", "/implantacao", "/agenda", "/demos"}),
        (RAFAEL, {"/clientes", "/implantacao", "/suporte", "/agenda", "/demos"}),
        (PAULO, {"/clientes", "/implantacao", "/suporte", "/agenda", "/demos"}),
        (CARLA, {"/clientes", "/implantacao", "/suporte", "/agenda", "/demos"}),
        (ANA, set(TELAS)),
    ],
)
def test_papel_por_tela(token, permitidas):
    c = cliente_telas()
    for rota in TELAS:
        r = get(c, rota, token)
        assert r.status_code == (200 if rota in permitidas else 403), (rota, r.status_code)


def test_d8_configuracoes_so_gerente_e_link_escondido_na_lateral():
    c = cliente_telas()
    for t in (MARINA, RAFAEL, PAULO, CARLA):
        assert get(c, "/configuracoes", t).status_code == 403
        assert 'href="/configuracoes"' not in get(c, "/clientes", t).text
        assert "Configurações" not in get(c, "/clientes", t).text  # o item some da lateral, não só o link
        assert "Configurações" not in get(c, "/", t).text
    r = get(c, "/configuracoes", ANA)
    assert r.status_code == 200 and 'href="/configuracoes"' in r.text
    # D9: planos, SLA e metas no estado vazio, sem valores inventados
    assert "Nenhum SLA definido" in r.text and "Nenhuma meta definida" in r.text


def test_d7_tecnico_e_suporte_nao_veem_mensalidade():
    c = cliente_telas()
    for t in (MARINA, RAFAEL, ANA):
        h = get(c, "/clientes", t).text
        assert "Mensalidade" in h and "R$ 149,00" in h
    for t in (PAULO, CARLA):
        h = get(c, "/clientes", t).text
        assert "Mensalidade" not in h and "R$ 149,00" not in h
        assert ">Plano<" not in h


def test_d1_vistas_padrao():
    c = cliente_telas()
    assert 'aria-label="Vista kanban" aria-current="true"' in get(c, "/vendas", MARINA).text
    assert 'aria-label="Vista lista" aria-current="true"' in get(c, "/suporte", CARLA).text
    assert 'aria-label="Vista lista" aria-current="true"' in get(c, "/implantacao", RAFAEL).text
    assert 'aria-label="Vista kanban" aria-current="true"' in get(c, "/suporte?vista=kanban", CARLA).text
    assert "cd-demos" in get(c, "/demos", MARINA).text


def test_d4_so_demos_compartilhadas():
    h = get(cliente_telas(), "/demos", MARINA).text
    assert "Demo Varejo" in h and "Demo Restaurante" in h and "Demo Serviços" in h
    assert "Tempero Caboclo" not in h and "Reservada" not in h


def test_d6_cinco_etapas_da_implantacao():
    h = get(cliente_telas(), "/configuracoes", ANA).text
    for e in ("Certificado A1", "Importação", "Homologação", "Treinamento", "Produção"):
        assert e in h
    assert "Contrato" not in h.split("Etapas da implantação")[1].split("</section>")[0]


def test_parcial_devolve_so_a_area():
    r = get(cliente_telas(), "/clientes?parcial=1", ANA)
    assert r.status_code == 200 and 'id="cd-area"' in r.text and "cd-lat" not in r.text and "<html" not in r.text


def test_vazios_e_fonte_nao_ligada():
    c = cliente_telas(FonteVazia())
    assert "Nenhum cliente ainda" in get(c, "/clientes", ANA).text
    assert "Fila zerada" in get(c, "/suporte", ANA).text
    assert "Semana livre" in get(c, "/agenda", ANA).text
    for rota in ("/vendas", "/implantacao", "/demos"):
        h = get(c, rota, ANA).text
        assert "Ainda sem dados" in h and "quando a fonte for ligada" in h, rota


def test_fonte_mooduo_sem_conexao_da_fonte_nao_ligada():
    f = FonteMooduo(url="", empresa_id="")
    assert f.clientes(None) is None and f.chamados(None) is None and f.funil(None) is None


def test_tecnico_ve_so_chamados_de_campo_na_fila():
    c = cliente_telas()
    tec, sup = get(c, "/suporte", PAULO).text, get(c, "/suporte", CARLA).text
    assert "#1042" in tec and "#1036" not in tec  # 1036 não é de campo
    assert "#1036" in sup


def test_acesso_303_para_o_login_e_registra_quem_e_quando(caplog):
    c = cliente_telas()
    with caplog.at_level("INFO", logger="mooduo.console.acesso"):
        r = post(c, "/acesso/1", ANA)
    assert r.status_code == 303 and r.headers["location"] == "https://navalhafina.mooduo.com.br/login"
    linhas = [x for x in caplog.records if x.name == "mooduo.console.acesso"]
    assert len(linhas) == 1
    reg = json.loads(linhas[0].getMessage().split(" ", 1)[1])
    assert reg["quem_email"] == "ana@mooduo.test" and reg["alvo"] == "1" and reg["tipo"] == "cliente" and reg["quando"]


def test_acesso_vendedor_nao_abre_base_de_cliente_mas_abre_demo(caplog):
    c = cliente_telas()
    with caplog.at_level("INFO", logger="mooduo.console.acesso"):
        assert post(c, "/acesso/1", MARINA).status_code == 403
        r = post(c, "/acesso/demo-varejo", MARINA)
    assert r.status_code == 303 and r.headers["location"] == "https://demo-varejo.mooduo.com.br/login"
    assert len([x for x in caplog.records if x.name == "mooduo.console.acesso"]) == 1  # só a demo foi registrada
    assert post(c, "/acesso/1").status_code == 401
    assert post(c, "/acesso/nao-existe", ANA).status_code == 404


def test_d2_d3_caixa_de_acesso_na_ficha():
    c = cliente_telas()
    liberado = get(c, "/clientes/1", ANA).text
    assert "Acesso de suporte liberado até 17:41" in liberado and 'action="/acesso/1"' in liberado
    sem = get(c, "/clientes/2", ANA).text  # D2: sem fonte, sem "liberado até"
    assert "liberado até" not in sem
    assert 'action="/acesso/2"' in sem and "cd-acesso aviso" in sem  # D3: botão clicável, aviso âmbar
    vend = get(c, "/clientes/1", MARINA).text  # vendedor: sem botão em base de cliente
    assert 'action="/acesso/1"' not in vend and "Seu papel abre só as demos" in vend


def test_d5_conversa_do_chamado_so_registro():
    h = get(cliente_telas(), "/suporte/1042", CARLA).text
    assert "só registro" in h and "Nota interna" in h
    assert "Responder ao cliente" not in h and ">Enviar<" not in h


def test_acabamento_revisao_pr196():
    c = cliente_telas()
    # A3: Clientes sem alternador de vista (só lista)
    assert 'aria-label="Vista kanban"' not in get(c, "/clientes", ANA).text
    # A1 mantido: implantador vê plano e mensalidade
    h = get(c, "/clientes", RAFAEL).text
    assert "Mensalidade" in h and "R$ 149,00" in h
    # A6: estados vazios das fichas com ícone
    for caminho, tok in (("/clientes/1", ANA), ("/suporte/1042", CARLA), ("/demos/demo-varejo", MARINA)):
        h = get(c, caminho, tok).text
        assert 'class="cd-vz neutro mini"><span class="ico">' in h, caminho
    # A7: ficha da implantação sem "Plano —"
    assert ">Plano<" not in get(c, "/implantacao/i3", RAFAEL).text
    # A8: Reiniciar desligado
    for caminho in ("/demos", "/demos/demo-varejo"):
        h = get(c, caminho, MARINA).text
        assert 'aria-disabled="true" title="Ainda não ligado"' in h
    # S2: sem alças de arrastar nas etapas
    assert "⋮⋮" not in get(c, "/configuracoes", ANA).text
    # A5: painel sem mensalidade no contrato e plano coerente com a ficha
    p = get(c, "/", ANA).text
    assert "R$ 790,00" not in p and "plano Varejo" not in p

def test_etapas_de_configuracoes_sem_coluna_da_alca():
    css = (Path(mooduo_console.__file__).parent / "static" / "console.css").read_text(encoding="utf-8")
    assert ".cd-ord li{display:grid;grid-template-columns:28px minmax(0,1fr) auto;" in css
    assert ".cd-ord li{grid-template-columns:24px minmax(0,1fr) auto}" in css
    assert "16px 24px minmax(0,1fr)" not in css and "28px minmax(0,1fr) auto auto" not in css

"""Locação: modelos de contrato prontos (mooduo_locacao.modelos_prontos), a garantia que os cria por empresa, o contrato
assinado com um deles e a tela de duas colunas (lista à esquerda, modelo escolhido à direita) com o acesso.

Os testes de serviço rodam no make_env (transação desfeita no fim). Os de tela usam a empresa isolada (web_qa), que o
teardown apaga inteira, e um grupo de acesso criado e removido por eles."""

from __future__ import annotations

import contextlib
import datetime as dt
import html
import re
import uuid
from decimal import Decimal as D

import pytest

from mooduo import db
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_estoque import servico as E
from mooduo.addons.mooduo_locacao import modelos_prontos as MP
from mooduo.addons.mooduo_locacao import servico as LS
from mooduo.orm import AccessError, Environment, Filter
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401 — fixtures
from tests.qa_helpers import web_qa as _web_qa  # noqa: F401 — fixture

MODULO = "mooduo_locacao"
INI, FIM = dt.date(2027, 1, 10), dt.date(2027, 1, 20)
CODIGOS_MODELOS = {"locacao_impressora", "locacao_veiculo", "locacao_equipamento"}
ORDEM_SECOES = ["Objeto", "Preço e pagamento", "Prazo", "Entrega e retirada", "Uso e conservação",
                "Avarias e responsabilidade", "Devolução", "Atraso e multa", "Disposições gerais", "Foro"]


# --------------------------------------------------------------------------- fábricas e leitura
def _cliente(env, nome):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica"})


def _produto(env, sku):
    return env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", "preco_base": D("100")})


def _modelo_pronto(env, codigo):
    return list(env["loc.modelo"].search(Filter.eq("codigo", codigo), limit=1))[0]


def _contagem(env, tabela):
    return env.conn.execute(f"SELECT count(*) FROM {tabela} WHERE company_id = %s", (env.company_id,)).fetchone()[0]


def _secoes_em_ordem(env, modelo):
    out = []
    for ms in env["loc.modelo_secao"].search(Filter.eq("modelo_id", modelo.id), order="ordem, id"):
        out.append(env["loc.secao"].browse([ms.secao_id]))
    return out


def _como(env, usuario):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=usuario.id, company_id=env.company_id, company_ids=list(env.company_ids),
                    node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


def _usuario(env, login):
    return env["core.user"].create({"login": login, "nome": login.title(), "company_ids": [env.company_id],
                                    "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})


# --------------------------------------------------------------------------- garantia
def test_tres_modelos_prontos_em_empresa_nova(make_env):
    with make_env("A") as env:
        feitos = MP.garantir_modelos(env)
        assert feitos == {"modelos": 3, "secoes": 16, "clausulas": 20}

        # outros testes de Locação deixam modelos próprios (sem código) na empresa de teste: só os prontos contam
        modelos = [m for m in env["loc.modelo"].search(Filter.TRUE, limit=50) if m.codigo]
        assert {m.codigo for m in modelos} == CODIGOS_MODELOS
        for m in modelos:
            assert "MODELO DE PARTIDA" in m.observacao and "contador ou advogado" in m.observacao
            assert len(_secoes_em_ordem(env, m)) == 10
        for codigo in CODIGOS_MODELOS:
            assert [s.nome for s in _secoes_em_ordem(env, _modelo_pronto(env, codigo))] == ORDEM_SECOES, codigo


def test_modelo_pronto_tem_secoes_e_clausulas_com_variaveis(make_env):
    with make_env("A") as env:
        MP.garantir_modelos(env)
        for codigo in CODIGOS_MODELOS:
            linhas = LS.clausulas_do_modelo(env, _modelo_pronto(env, codigo).id)
            assert linhas, codigo
            for _secao, titulo, texto in linhas:
                assert titulo and texto
            assert any("{cliente}" in t and "{bem}" in t for _s, _t, t in linhas)   # objeto usa cliente e bem
            assert any("{inicio}" in t and "{fim}" in t for _s, _t, t in linhas)    # prazo usa o período
        # cláusula reutilizada: a mesma linha serve aos três modelos
        assert env["loc.clausula"].search_count(Filter.eq("codigo", "cl_foro")) == 1
        assert env["loc.secao"].search_count(Filter.eq("codigo", "sec_foro")) == 1


def test_garantia_duas_vezes_nao_duplica(make_env):
    with make_env("A") as env:
        MP.garantir_modelos(env)
        antes = {t: _contagem(env, t) for t in ("loc_modelo", "loc_secao", "loc_clausula", "loc_modelo_secao",
                                                  "loc_secao_clausula")}
        assert MP.garantir_modelos(env) == {"modelos": 0, "secoes": 0, "clausulas": 0}
        depois = {t: _contagem(env, t) for t in antes}
        assert antes == depois
        prontos = env.conn.execute("SELECT count(*) FROM loc_modelo WHERE company_id = %s AND codigo IS NOT NULL",
                                   (env.company_id,)).fetchone()[0]
        clausulas = env.conn.execute("SELECT count(*) FROM loc_clausula WHERE company_id = %s AND codigo IS NOT NULL",
                                     (env.company_id,)).fetchone()[0]
        assert prontos == 3 and clausulas == 20


def test_edicao_da_empresa_nao_e_sobrescrita(make_env):
    with make_env("A") as env:
        MP.garantir_modelos(env)
        imp = _modelo_pronto(env, "locacao_impressora")
        veic = _modelo_pronto(env, "locacao_veiculo")
        cl_foro = list(env["loc.clausula"].search(Filter.eq("codigo", "cl_foro"), limit=1))[0]
        cl_franq = list(env["loc.clausula"].search(Filter.eq("codigo", "cl_imp_franquia"), limit=1))[0]
        sec_objeto = list(env["loc.secao"].search(Filter.eq("codigo", "sec_objeto"), limit=1))[0]

        env["loc.modelo"].browse([imp.id]).write({"nome": "Impressora da casa", "ativo": False})
        env["loc.clausula"].browse([cl_franq.id]).write({"texto": "Franquia combinada à parte."})
        env["loc.clausula"].browse([cl_foro.id]).write({"texto": "Foro de Porto Velho."})
        env.conn.execute("DELETE FROM loc_modelo_secao WHERE modelo_id = %s AND secao_id = %s", (veic.id, sec_objeto.id))

        feitos = MP.garantir_modelos(env)
        assert feitos == {"modelos": 0, "secoes": 0, "clausulas": 0}   # nada foi recriado nem reposto
        imp = env["loc.modelo"].browse([imp.id])
        assert imp.nome == "Impressora da casa" and imp.ativo is False
        assert env["loc.clausula"].browse([cl_franq.id]).texto == "Franquia combinada à parte."
        assert env["loc.clausula"].browse([cl_foro.id]).texto == "Foro de Porto Velho."
        assert "sec_objeto" not in {s.codigo for s in _secoes_em_ordem(env, veic)}    # a seção tirada não volta
        assert env["loc.modelo"].search_count(Filter.eq("codigo", "locacao_impressora")) == 1


def test_clausula_editada_muda_em_todos_os_modelos_que_a_usam(make_env):
    """Cláusula reutilizada é uma linha só: editar uma vez muda o texto nos modelos que a usam (não há cópia)."""
    with make_env("A") as env:
        MP.garantir_modelos(env)
        cl = list(env["loc.clausula"].search(Filter.eq("codigo", "cl_foro"), limit=1))[0]
        env["loc.clausula"].browse([cl.id]).write({"texto": "Foro da sede."})
        for codigo in CODIGOS_MODELOS:
            textos = [t for _s, titulo, t in LS.clausulas_do_modelo(env, _modelo_pronto(env, codigo).id) if titulo == "Foro"]
            assert textos == ["Foro da sede."], codigo


def test_garantia_e_tudo_ou_nada_sem_permissao_de_criar_secao(make_env):
    """Sem permissão para criar seções, a garantia desfaz o modelo que já tinha criado: nada fica pela metade."""
    with make_env("A") as env:
        u = _usuario(env, "loc.sem.secao")
        g = env["acesso.grupo"].create({"nome": "Locação sem seções", "categoria": "locacao_teste"})
        for modelo, leitura, escrita in (("loc.modelo", True, True), ("loc.secao", True, False),
                                         ("loc.clausula", True, False)):
            env["acesso.permissao"].create({"grupo_id": g.id, "model": modelo, "perm_read": leitura, "perm_write": escrita,
                                            "perm_create": escrita, "perm_unlink": False})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (u.id,))
        g.write({"usuario_ids": [u.id]})
        e_u = _como(env, u)
        with pytest.raises(AccessError):
            MP.garantir_modelos(e_u)
        assert env.conn.execute("SELECT count(*) FROM loc_modelo WHERE company_id = %s AND codigo IS NOT NULL",
                                (env.company_id,)).fetchone()[0] == 0


# --------------------------------------------------------------------------- o modelo pronto vira contrato
def test_contrato_com_modelo_pronto_assina_e_copia_as_clausulas(make_env):
    with make_env("A") as env:
        MP.garantir_modelos(env)
        modelo = _modelo_pronto(env, "locacao_impressora")
        p = _produto(env, "LOC-PRON-1")
        E.lancar(env, produto_id=p.id, tipo="entrada", quantidade_=D("1"), motivo="compra")
        bem = env["loc.bem"].create({"produto_id": p.id, "tipo": "impressora", "identificacao": "PRON-SN-1"})
        cli = _cliente(env, "Ana Modelo Pronto")
        c = env["loc.contrato"].create({"cliente_id": cli.id, "modelo_id": modelo.id, "inicio": INI, "fim": FIM})
        env["loc.contrato_item"].create({"contrato_id": c.id, "bem_id": bem.id, "inicio": INI, "fim": FIM})
        LS.assinar(env, env["loc.contrato"].browse([c.id]))
        textos = [r[0] for r in env.conn.execute(
            "SELECT texto FROM loc_contrato_clausula WHERE contrato_id = %s ORDER BY ordem", (c.id,)).fetchall()]
        assert len(textos) == 13                       # impressora: 13 cláusulas nas 10 seções
        assert any("Ana Modelo Pronto" in t for t in textos)
        assert all("{" not in t for t in textos)


# --------------------------------------------------------------------------- tela de duas colunas
@contextlib.contextmanager
def _locacao_ligada(ligado: bool):
    with db.init_pool().connection() as conn:
        with conn.transaction():
            for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
                conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,'manual')
                                ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo""", (cid, MODULO, ligado))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM core_company_module WHERE module = %s", (MODULO,))
        SEG.limpar_cache()


@contextlib.contextmanager
def _leitor_de_modelos(cid, uid):
    """Grupo de acesso com leitura, escrita e criação nos modelos e nas seções/cláusulas, ligado ao usuário. Removido no fim."""
    with env_commit(cid) as env:
        g = env["acesso.grupo"].create({"nome": f"Locação teste {uuid.uuid4().hex[:8]}", "categoria": "locacao_teste"})
        grupo_id = g.id
        for modelo in ("loc.modelo", "loc.secao", "loc.clausula", "loc.modelo_secao", "loc.secao_clausula"):
            env["acesso.permissao"].create({"grupo_id": g.id, "model": modelo, "perm_read": True, "perm_write": True,
                                            "perm_create": True, "perm_unlink": False})
        g.write({"usuario_ids": [uid]})
    try:
        yield
    finally:
        adm = _admin()
        try:
            adm.execute("DELETE FROM acesso_permissao WHERE grupo_id = %s", (grupo_id,))
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE grupo_id = %s", (grupo_id,))
            adm.execute("DELETE FROM acesso_grupo WHERE id = %s", (grupo_id,))
        finally:
            adm.close()


def _id_do_modelo(html_txt: str, nome: str) -> str:
    m = re.search(r'href="/locacao/modelos/([0-9a-f-]{36})"[^>]*>\s*<span class="lm-nome">' + re.escape(html.escape(nome)),
                  html_txt)
    assert m, f"modelo {nome} não aparece na lista"
    return m.group(1)


@contextlib.contextmanager
def _modelos_so_para_outro_grupo(cid):
    """Modelo sem permissão cadastrada fica aberto; por isso, uma permissão para um grupo que o usuário não tem."""
    with env_commit(cid) as env:
        g = env["acesso.grupo"].create({"nome": f"Locação de outro setor {uuid.uuid4().hex[:8]}", "categoria": "locacao_teste"})
        for modelo in ("loc.modelo", "loc.secao"):
            env["acesso.permissao"].create({"grupo_id": g.id, "model": modelo, "perm_read": True, "perm_write": False,
                                            "perm_create": False, "perm_unlink": False})
        grupo_id = g.id
    try:
        yield
    finally:
        adm = _admin()
        try:
            adm.execute("DELETE FROM acesso_permissao WHERE grupo_id = %s", (grupo_id,))
            adm.execute("DELETE FROM acesso_grupo WHERE id = %s", (grupo_id,))
        finally:
            adm.close()


def test_usuario_sem_acesso_aos_modelos_nao_ve_a_tela(_web_qa):
    with _locacao_ligada(True), _modelos_so_para_outro_grupo(_web_qa.empresa.id):
        r = _web_qa.get("/locacao/modelos")
        assert r.status_code == 403
        assert "Locação de impressora" not in r.text


def test_tela_mostra_lista_a_esquerda_e_o_modelo_escolhido_a_direita(_web_qa):
    cid, uid = _web_qa.empresa.id, _web_qa.empresa.user_id
    with _locacao_ligada(True), _leitor_de_modelos(cid, uid):
        r = _web_qa.get("/locacao/modelos")
        assert r.status_code == 200
        assert "Locação de impressora" in r.text and "Locação de veículo" in r.text and "Locação de equipamento" in r.text
        assert r.text.index('class="lm-lista"') < r.text.index('class="o-form-renderer lm-detalhe"')
        assert 'class="lm-item lm-ativo"' in r.text          # um modelo já vem escolhido

        veiculo = _id_do_modelo(r.text, "Locação de veículo")
        r = _web_qa.get(f"/locacao/modelos/{veiculo}")
        assert r.status_code == 200
        lado_direito = r.text[r.text.index('class="o-form-renderer lm-detalhe"'):]
        assert "Locação de veículo" in lado_direito
        bloco_secoes = lado_direito[lado_direito.index('class="lm-secoes"'):lado_direito.index("Valores do texto")]
        assert re.findall(r"<h3>(.*?)</h3>", bloco_secoes) == ORDEM_SECOES     # na ordem do modelo
        for titulo in ("Diária, semana e mês", "Caução (opcional)", "Uso do veículo", "Devolução fora do prazo"):
            assert f"<li>{html.escape(titulo)}</li>" in lado_direito, titulo
        assert "Nome do cliente" in lado_direito                  # a prévia já com dados de exemplo
        assert re.search(r'lm-item lm-ativo[^>]*>\s*<span class="lm-nome">Locação de veículo', r.text)


def test_busca_da_lista_filtra_os_modelos(_web_qa):
    cid, uid = _web_qa.empresa.id, _web_qa.empresa.user_id
    with _locacao_ligada(True), _leitor_de_modelos(cid, uid):
        r = _web_qa.get("/locacao/modelos", params={"q": "veículo"})
        assert r.status_code == 200
        assert "Locação de veículo" in r.text
        assert "Locação de impressora" not in r.text

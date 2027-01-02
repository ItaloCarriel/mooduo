"""Rotas de relatório e fatura; sem faturamento ou pagamentos reais."""
from uuid import uuid4

import pytest

from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import custo_financeiro_lab as C
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_relatorios_e_acoes_financeiras_recusados_antes_dos_servicos(web_qa, monkeypatch):
    from mooduo.web import fatura_web as F, financeiro_web as W
    from mooduo.addons.mooduo_fatura import servico as S

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    assert web_qa.get("/financeiro/painel", follow_redirects=False).status_code == 200
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)

    def nunca(*args, **kwargs):
        pytest.fail("Rota em revisão não pode executar consulta ou operação financeira.")

    # Testemunhas contra cálculo, pagamento, geração de fatura e impressão.
    for nome in ("_acao", "_pagamento_ctx", "_boleto_ctx", "_abrir_faturas", "_abrir_carrinho"):
        monkeypatch.setattr(F, nome, nunca)
    for nome in ("pagar_ou_receber", "salvar_boleto", "gerar_fatura_comissao", "contas_em_aberto"):
        monkeypatch.setattr(S, nome, nunca)
    monkeypatch.setattr(W, "_doc", nunca)
    rid = str(uuid4())
    urls = {(m, r.path.format(rid=rid, pid=rid)) for r in F.router.routes for m in r.methods
            if r.path.startswith("/financeiro/") or r.path in {
                "/compras/{rid}/confirmar", "/compras/{rid}/faturas", "/compras/{rid}/carrinho",
            }}
    assert ("POST", f"/financeiro/movimentos/{rid}/emitir-nfce") in urls
    assert ("POST", f"/financeiro/movimentos/{rid}/lancar") in urls
    assert ("POST", f"/financeiro/lancamentos/{rid}/pagamento") in urls
    assert ("GET", f"/financeiro/parcelas/{rid}/boleto") in urls
    assert ("POST", f"/compras/{rid}/confirmar") in urls
    assert len(urls) >= 12
    relatorios = {(m, r.path.format(chave="dre")) for r in W.router.routes for m in r.methods}
    assert len(relatorios) == 6
    relatorios.update(("GET", f"/financeiro/relatorios/{nome}.pdf")
                      for nome in ("balanco", "caixa", "balancete", "razao"))
    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for metodo, url in sorted(urls | relatorios):
                resp = web_qa.request(metodo, url, follow_redirects=False)
                assert resp.status_code == 403, resp.text[:500]
                assert resp.headers["Cache-Control"] == "private, no-store"
                assert C.MENSAGEM in resp.text
            for url in (f"/financeiro/lancamentos/{rid}/pagamento?modal=1",
                        "/financeiro/relatorios/dre?detalhe=1&av=1&comparar=1"):
                resp = web_qa.get(url, follow_redirects=False)
                assert resp.status_code == 403 and C.MENSAGEM in resp.text
                assert resp.headers["Cache-Control"] == "private, no-store"
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


def test_painel_saldos_direito_exclusivo_sem_liberar_detalhes(web_qa, monkeypatch):
    from decimal import Decimal
    from mooduo.addons.mooduo_fatura import servico
    from mooduo.web.app import brl
    from tests.test_saldos_painel_lab import _criar_titulo

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as e:
        _criar_titulo(e, "venda", Decimal("123.45"))
        _criar_titulo(e, "compra", Decimal("67.89"))
        dados = servico.contas_em_aberto(e)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gid = O.grupos_saldos_parcial_do_lab(e.conn)["financeiro.ver_saldos"]
    with _admin() as adm:
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='financeiro' AND nome='Usuário'").fetchone()[0]
        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s)", (uid, base))
    try:
        assert web_qa.get("/financeiro/painel", follow_redirects=False).status_code == 403
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s)", (uid, gid))
        def nunca(*args, **kwargs):
            pytest.fail("O painel autorizado não deve usar a consulta legada.")

        monkeypatch.setattr(servico, "contas_em_aberto", nunca)
        resp = web_qa.get("/financeiro/painel", follow_redirects=False)
        assert resp.status_code == 200, resp.text[:500]
        assert resp.headers["Cache-Control"] == "private, no-store"
        assert "Contas a pagar" in resp.text and "Contas a receber" in resp.text
        assert brl(dados["pagar"]["total"]) in resp.text
        assert brl(dados["receber"]["total"]) in resp.text
        # A permissão não muda o restante da fronteira.
        urls = ["/financeiro/lancamentos?f=contas_pagar", "/financeiro/movimentos",
                "/financeiro/relatorios/dre", f"/financeiro/lancamentos/{uuid4()}/pagamento"]
        for url in urls:
            assert web_qa.get(url, follow_redirects=False).status_code == 403
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid,gid,base))


def test_contas_rotas_proprias_nao_contornam_revisao_financeira(web_qa, monkeypatch):
    from decimal import Decimal

    from mooduo.addons.mooduo_fatura import relatorios_contas as R, servico as S
    from mooduo.web import contas_relatorios as CR, contas_relatorios_selecao as SE
    from mooduo.web.app import brl
    from tests.test_saldos_painel_lab import _criar_titulo

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as e:
        _, parcela = _criar_titulo(e, "venda", Decimal("876.54"))
        gid = None
    with _admin() as adm:
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='financeiro' AND nome='Usuário'").fetchone()[0]
        adicionou_base = adm.execute(
            "INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING 1",
            (uid, base)).fetchone()
    url_kanban = "/contas/receber?pd=1&view=kanban"
    try:
        # A visão nativa sem o modo de revisão continua funcionando.
        resp = web_qa.get(url_kanban, follow_redirects=False)
        assert resp.status_code == 200 and brl(Decimal("876.54")) in resp.text
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        resp = web_qa.get(url_kanban, follow_redirects=False)
        assert resp.status_code == 403, (resp.status_code, brl(Decimal("876.54")) in resp.text)
        assert resp.headers["Cache-Control"] == "private, no-store"
        assert brl(Decimal("876.54")) not in resp.text

        with env_commit(cid) as e:
            gid = O.grupos_saldos_parcial_do_lab(e.conn)["financeiro.ver_saldos"]
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s)", (uid, gid))

        def nunca(*args, **kwargs):
            pytest.fail("Visão ou relatório de contas em revisão alcançou a operação legada.")

        for nome in ("titulos_contas", "painel_contas", "baixas_painel_contas", "linhas_em_aberto"):
            monkeypatch.setattr(S, nome, nunca)
        monkeypatch.setattr(R, "carregar", nunca)
        monkeypatch.setattr(SE, "_parcelas", nunca)
        urls = [("GET", "/contas/relatorios")]
        urls.extend(("GET", f"/contas/relatorios/{modo}") for modo in CR.MODOS)
        for papel in ("pagar", "receber"):
            urls.append(("GET", f"/contas/{papel}"))
            urls.append(("GET", f"/contas/{papel}/painel/detalhe?recorte=aberto"))
            urls.extend(("GET", f"/contas/{papel}?pd=1&view={visao}") for visao in ("list", "kanban", "painel"))
            urls.append(("GET", f"/contas/{papel}?pd=1&view=list&recorte=baixado_mes"))
            urls.extend(("POST", f"/contas/{papel}/imprimir/{modo}/pdf") for modo in SE.OPCOES[papel])
        for metodo, url in urls:
            resp = web_qa.request(metodo, url, data={"ids": str(parcela)} if metodo == "POST" else None,
                                  follow_redirects=False)
            assert resp.status_code == 403, (metodo, url, resp.status_code)
            assert C.MENSAGEM in resp.text
            assert resp.headers["Cache-Control"] == "private, no-store"
    finally:
        with _admin() as adm:
            if adicionou_base:
                adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, base))
            if gid:
                adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gid))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


def test_relatorios_lista_financeira_respeitam_revisao(web_qa, monkeypatch):
    from decimal import Decimal

    from mooduo.web.app import brl
    from tests.test_saldos_painel_lab import _criar_titulo

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as e:
        mov, _ = _criar_titulo(e, "venda", Decimal("432.19"))
        e.conn.execute("UPDATE fin_movimento SET valor_total=%s,nome=%s WHERE id=%s",
                       (Decimal("432.19"), "QA-FATURA-RESTRITA", mov))
    with _admin() as adm:
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='financeiro' AND nome='Usuário'").fetchone()[0]
        adicionou_base = adm.execute(
            "INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING 1",
            (uid, base)).fetchone()
    gid = None
    try:
        url = "/relatorios/lista/fin.movimento/por_parceiro"
        resp = web_qa.post(url, data={"ids": str(mov)}, follow_redirects=False)
        assert resp.status_code == 200 and brl(Decimal("432.19")) in resp.text
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        resp = web_qa.post(url, data={"ids": str(mov)}, follow_redirects=False)
        assert resp.status_code == 403, (resp.status_code, brl(Decimal("432.19")) in resp.text)
        assert resp.headers["Cache-Control"] == "private, no-store"
        assert brl(Decimal("432.19")) not in resp.text

        from mooduo.web import relatorios_listas as R

        with env_commit(cid) as e:
            gid = O.grupos_saldos_parcial_do_lab(e.conn)["financeiro.ver_saldos"]
            assert R.opcoes_lista("fin.movimento", env=e) == []
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s)", (uid, gid))

        def nunca(*args, **kwargs):
            pytest.fail("Relatório restrito alcançou seleção, cálculo ou PDF.")

        for nome in ("_selecao", "_registros", "montar_corpo", "_pdf"):
            monkeypatch.setattr(R, nome, nunca)
        for chave in ("faturas", "por_parceiro"):
            for suf in ("", ".pdf"):
                url = f"/relatorios/lista/fin.movimento/{chave}{suf}"
                for metodo in ("GET", "POST"):
                    resp = web_qa.request(metodo, url, data={"ids": str(mov)} if metodo == "POST" else None,
                                          follow_redirects=False)
                    assert resp.status_code == 403, (metodo, url, resp.status_code)
                    assert resp.headers["Cache-Control"] == "private, no-store"
                    assert brl(Decimal("432.19")) not in resp.text
                    assert "QA-FATURA-RESTRITA" not in resp.text
    finally:
        with _admin() as adm:
            if adicionou_base:
                adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, base))
            if gid:
                adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gid))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)

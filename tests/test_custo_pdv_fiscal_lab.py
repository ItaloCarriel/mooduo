"""PDV e cupom fiscal: negar antes de transmitir, exibir XML ou acionar a fila."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import custo_fiscal_emitidos_lab as C
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_pdv_cupom_e_emissao_nao_entram_em_servicos(web_qa, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.web import pdv_nfce_web as N, pdv_terminal as T

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        # Sem registro de venda: a recusa deve anteceder até seu primeiro atributo.
        with pytest.raises(AccessError, match=C.MENSAGEM):
            N.dados_fiscais(env, None)

    def nunca(*args, **kwargs):
        pytest.fail("Cupom em revisão não pode ler XML nem iniciar emissão ou transmissão.")

    # Simular um terminal que já está autorizado, sem retirar a dependência
    # do roteador: o bloqueio fiscal precisa ocorrer ainda assim.
    monkeypatch.setattr(T.T, "verificar_acesso", lambda *a, **kw: None)
    monkeypatch.setattr(fiscal, "autorizar_contingencias", nunca)
    monkeypatch.setattr(N, "emitir_da_venda", nunca)
    monkeypatch.setattr(N, "dados_fiscais", nunca)
    rid = str(uuid4())
    base = f"/pdv/venda/{rid}"
    urls = [
        ("GET", base + "/cupom"),
        ("GET", base + "/cupom?emitir=1&imprimir=1"),
        ("POST", base + "/emitir-nfce"),
        ("POST", base + "/emitir-nfce-contingencia"),
    ]
    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for metodo, url in urls:
                r = web_qa.request(metodo, url, follow_redirects=False)
                assert r.status_code == 403, (url, r.text[:500])
                assert C.MENSAGEM in r.text
                assert r.headers["Cache-Control"] == "private, no-store"
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)

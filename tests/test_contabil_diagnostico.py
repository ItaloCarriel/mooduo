"""Etapa 1 do plano contábil: diagnóstico só leitura. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import diagnostico as G
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from tests.contabil_asserts import assert_partidas_fecham

OUTROS = "1.1.02.005.002"          # OUTROS CRÉDITOS A RECEBER (contrapartida de EXEMPLO)
TABELAS = ("fin_conta", "fin_grupo_conta", "fin_movimento", "fin_movimento_linha", "fin_regra_contabil")


def _conta(env, codigo):
    c = R.conta_por_codigo(env, codigo)
    assert c is not None, codigo
    return c


def _lancar(env, data, *partidas, ref="EXEMPLO"):
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": ref, "data": data, "linha_ids": [
        ("create", {"conta_id": _conta(env, cod).id, "nome": ref, "debito": D(d), "credito": D(c)})
        for cod, d, c in partidas]})
    return F.lancar(env, mov)


def _trocar_conta(env, mov, de, para):
    env.conn.execute("UPDATE fin_movimento_linha SET conta_id = %s WHERE movimento_id = %s AND conta_id = %s",
                     (_conta(env, para).id, mov.id, _conta(env, de).id))


def _contagem(conn):
    return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABELAS}


def _codigos(secao):
    return {i.get("codigo") for i in secao["itens"]}


def test_diagnostico_lista_cada_caso_e_nao_grava(make_env):
    with make_env("C", allowed="BC") as env:
        plano_padrao.aplicar(env)
        R.semear_empresa(env)
        cid = env.company_id
        # 1: tipo diferente do padrão (cópia da empresa) e 8: disponibilidade sem tipo caixa
        env["fin.conta"].create({"codigo": "1.1.02.005.001", "nome": "TÍTULOS (EXEMPLO)", "tipo": "asset_cash"})
        env["fin.conta"].create({"codigo": "1.1.01.004.001", "nome": "APLICAÇÃO (EXEMPLO)", "tipo": "asset_current"})
        # 2 e 3: compensação misturada com caixa; adiantamento de cliente com saldo devedor
        misto = _lancar(env, dt.date(2026, 3, 10), ("1.1.02.005.001", "100", "0"), (OUTROS, "0", "100"))
        _trocar_conta(env, misto, "1.1.02.005.001", "1.5.01.001.001")   # histórico misto (a confirmação recusa)
        adiantamento = _lancar(env, dt.date(2026, 3, 11), ("2.1.01.002.001", "50", "0"), (OUTROS, "0", "50"))
        # 4: linha com data diferente do cabeçalho, no mesmo mês e cruzando o mês
        mesmo = _lancar(env, dt.date(2026, 4, 20), (OUTROS, "10", "0"), ("3.1.01.001.001", "0", "10"))
        cruza = _lancar(env, dt.date(2026, 5, 2), (OUTROS, "20", "0"), ("3.1.01.001.001", "0", "20"))
        env.conn.execute("UPDATE fin_movimento_linha SET data = %s WHERE movimento_id = %s AND debito > 0",
                         (dt.date(2026, 4, 5), mesmo.id))
        env.conn.execute("UPDATE fin_movimento_linha SET data = %s WHERE movimento_id = %s AND debito > 0",
                         (dt.date(2026, 4, 30), cruza.id))
        # 6: fixe também a criação dos três controles negativos no exercício,
        # para o teste não mudar de resultado com a virada do ano no servidor.
        env.conn.execute("UPDATE fin_movimento SET local_created_at = '2026-12-31T12:00:00Z' WHERE id = ANY(%s)",
                         ([misto.id, adiantamento.id, cruza.id],))
        # Só este lançamento é criado depois do fim do exercício.
        env.conn.execute("UPDATE fin_movimento SET local_created_at = '2027-02-01T10:00:00Z' WHERE id = %s",
                         (mesmo.id,))
        antes = _contagem(env.conn)
        doc = G.diagnosticar(env, cid, hoje=dt.date(2026, 12, 7))
        assert _contagem(env.conn) == antes

        c1 = doc["1_contas"]
        assert "1.1.02.005.001" in _codigos(c1["tipo_diferente_do_padrao"])
        alvo = _codigos(c1["tipo_a_corrigir_nas_etapas_2_a_4"])
        esperado = {c for c, (t, _e) in G.TIPO_ALVO.items()
                    if R.conta_por_codigo(env, c) is not None and R.conta_por_codigo(env, c).tipo != t}
        assert alvo == esperado
        assert "1.2.1.004.003" in _codigos(c1["fora_da_mascara_atual"])
        assert c1["fora_da_mascara_c31_aviso"]["total"] > 0
        mistos = doc["2_lancamentos_mistos_compensacao"]["itens"]
        assert [m["movimento_id"] for m in mistos] == [str(misto.id)]
        s3 = doc["3_saldos"]
        assert "1.5.01.001.001" in _codigos(s3["compensacao_pl_estoque_provisorio"])
        assert s3["adiantamento_de_clientes"]["alerta"] is True
        assert OUTROS in _codigos(s3["contrario_a_natureza"])   # crédito em conta de ativo
        d4 = doc["4_data_linha_diferente_do_cabecalho"]
        assert [m["movimento_id"] for m in d4["mesmo_mes"]["itens"]] == [str(mesmo.id)]
        assert [m["movimento_id"] for m in d4["cruza_o_mes"]["itens"]] == [str(cruza.id)]
        assert [m["movimento_id"] for m in doc["6_candidatos_extemporaneo"]["itens"]] == [str(mesmo.id)]
        assert doc["7_regras_e_papeis"]["regras_na_conta_padrao"]["total"] > 0
        assert "1.1.01.004.001" in _codigos(doc["8_disponibilidades_sem_tipo_caixa"])
        assert "2026-03" in doc["10_balancete_antes"]["por_mes"]
        assert doc["10_balancete_antes"]["totais_por_mes"]["2026-03"] == {"debito": "150.00", "credito": "150.00"}
        assert_partidas_fecham(env)
        json.dumps(doc, default=str)                    # o documento vira JSON


def test_diagnostico_nao_mostra_outra_empresa(make_env):
    with make_env("B", allowed="BC") as env:
        plano_padrao.aplicar(env)
        mov = _lancar(env, dt.date(2026, 3, 10), ("1.1.02.005.001", "70", "0"), (OUTROS, "0", "70"))
        _trocar_conta(env, mov, "1.1.02.005.001", "1.5.01.001.001")
        outra = [cid for cid in env.company_ids if cid != env.company_id][0]
        doc = G.diagnosticar(env, outra, hoje=dt.date(2026, 12, 7))
        assert doc["2_lancamentos_mistos_compensacao"]["total"] == 0


def test_impostos_automaticos_fora_da_data_da_nota(make_env):
    from tests.test_contabilidade_lacunas import _emitido, _regime

    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        em = _emitido(env, "35261100000000000100550010000000771000000771", st="50.00", ipi="0.00")
        env.conn.execute("UPDATE fiscal_emitido SET data_documento = %s WHERE id = %s", (dt.date(2020, 1, 2), em.id))
        doc = G.diagnosticar(env, env.company_id)
        refs = [i["ref"] for i in doc["5_impostos_automaticos_fora_da_data_da_nota"]["itens"]]
        assert any(r.endswith(em.chave) for r in refs)


def test_comando_grava_json_e_nao_escreve_no_banco(conn, companies, tmp_path):
    from mooduo.cli import main

    antes = _contagem(conn)
    assert main(["contabil", "diagnostico", "--empresa", str(companies["A"]), "--saida", str(tmp_path)]) == 0
    arquivos = list(tmp_path.glob("diagnostico-*.json"))
    assert len(arquivos) == 1
    doc = json.loads(arquivos[0].read_text(encoding="utf-8"))
    assert doc["empresa_id"] == str(companies["A"])
    assert _contagem(conn) == antes
    assert main(["contabil", "diagnostico", "--empresa", str(companies["A"]), "--aplicar", "--por", "x",
                 "--saida", str(tmp_path)]) == 2


def test_mascara_c31():
    assert G.casa_mascara_c31("1.01.01.01.01.001")
    assert G.casa_mascara_c31("9.01.01.01.001")
    assert not G.casa_mascara_c31("1.1.01.001.001")

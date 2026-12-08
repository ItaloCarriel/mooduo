"""QA — linha de comando (mooduo/cli.py): subcomandos, argumentos inválidos, orquestração do migrate e o comando logs.

Nada de rede e nada de processo real: ``uvicorn.run``, o relay para a nuvem, a busca de DF-e e o agendador são trocados
por dublês (monkeypatch). O ``migrate`` real não é rodado de novo (o conftest já o roda e ele popula a demonstração): a
orquestração é conferida com dublês que registram a ordem das chamadas. Casos listados em docs/qa/cli.md.
"""

from __future__ import annotations

import json

import psycopg
import pytest

from mooduo import applog, cli
from mooduo.config import settings


@pytest.fixture(autouse=True)
def _sem_setup_de_log(monkeypatch):
    """``main`` instala handlers de arquivo/console; nos testes isso só polui os outros: vira no-op e é registrado."""
    chamadas = []
    monkeypatch.setattr(applog, "setup_logging", lambda servico="app", directory=None: chamadas.append(servico))
    return chamadas


# --------------------------------------------------------------------------- argumentos
def test_sem_subcomando_deve_encerrar_com_uso_e_codigo_2(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main([])
    assert e.value.code == 2 and "usage" in capsys.readouterr().err.lower()


def test_subcomando_desconhecido_deve_encerrar_com_codigo_2(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["voar"])
    assert e.value.code == 2 and "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["logs", "--nivel", "debug"], ["logs", "--origem", "marte"], ["logs", "--nivel-arquivo", "TRACE"],
                                  ["serve", "--port", "abc"], ["logs", "--limite", "muitos"]])
def test_argumento_invalido_deve_encerrar_com_codigo_2(args, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(args)
    assert e.value.code == 2


def test_ajuda_lista_todos_os_subcomandos(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    saida = capsys.readouterr().out
    assert e.value.code == 0 and all(c in saida for c in ("serve", "migrate", "relay", "cron", "dfe", "logs"))


# --------------------------------------------------------------------------- subcomandos (sem efeitos externos)
def test_migrate_imprime_a_ordem_de_instalacao(monkeypatch, capsys, _sem_setup_de_log):
    monkeypatch.setattr(cli, "migrate", lambda: ["mooduo_core", "mooduo_sync", "mooduo_fiscal_br"])
    assert cli.main(["migrate"]) == 0
    assert "ordem de instalação: mooduo_core → mooduo_sync → mooduo_fiscal_br" in capsys.readouterr().out
    assert _sem_setup_de_log == ["app"]


def test_serve_migra_antes_de_subir_o_servidor_com_proxy_headers(monkeypatch):
    import uvicorn

    ordem = []
    monkeypatch.setattr(cli, "migrate", lambda: ordem.append("migrate") or [])
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: ordem.append(("run", a, kw)))
    assert cli.main(["serve", "--host", "127.0.0.1", "--port", "9123"]) == 0
    assert ordem[0] == "migrate"
    assert ordem[1] == ("run", ("mooduo.web.app:app",), {"host": "127.0.0.1", "port": 9123, "proxy_headers": True})


def test_serve_usa_host_e_porta_padrao(monkeypatch):
    import uvicorn

    visto = {}
    monkeypatch.setattr(cli, "migrate", lambda: [])
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: visto.update(kw))
    cli.main(["serve"])
    assert visto["host"] == "0.0.0.0" and visto["port"] == 8080


def test_serve_nao_sobe_o_servidor_se_a_migracao_falhar(monkeypatch):
    import uvicorn

    chamado = []

    def quebra():
        raise RuntimeError("migração falhou")

    monkeypatch.setattr(cli, "migrate", quebra)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: chamado.append(1))
    with pytest.raises(RuntimeError, match="migração falhou"):
        cli.main(["serve"])
    assert chamado == []


def test_relay_envia_um_lote_com_a_configuracao_da_empresa(monkeypatch, capsys, _sem_setup_de_log):
    from mooduo.addons.mooduo_settings import models as SM
    from mooduo.addons.mooduo_sync import models as SY

    visto = {}
    monkeypatch.setattr(SM, "sync_config", lambda conn: {"cloud_url": "http://nuvem.test", "lote": 7, "intervalo": 3})

    def falso(conn, url, batch_size):
        visto.update(url=url, lote=batch_size)
        return {"enviados": 3, "acked": 3}

    monkeypatch.setattr(SY, "relay_once", falso)
    assert cli.main(["relay"]) == 0
    assert visto == {"url": "http://nuvem.test", "lote": 7} and "'enviados': 3" in capsys.readouterr().out
    assert _sem_setup_de_log == ["relay"]                       # o relay grava no próprio arquivo de log


def test_cron_roda_o_agendador_uma_vez_e_imprime_o_resultado(monkeypatch, capsys):
    from mooduo.addons.mooduo_studio import automacao as AU

    monkeypatch.setattr(AU, "tick", lambda conn: {"acoes": 2, "regras": 1})
    assert cli.main(["cron"]) == 0
    assert "'acoes': 2" in capsys.readouterr().out


def test_dfe_sem_empresas_imprime_a_mensagem_padrao(monkeypatch, capsys):
    from mooduo.addons.mooduo_dfe import servico as DS

    monkeypatch.setattr(DS, "executar", lambda conn: [])
    assert cli.main(["dfe"]) == 0
    assert "nenhuma empresa com certificado configurado" in capsys.readouterr().out


def test_dfe_imprime_um_resumo_por_linha(monkeypatch, capsys):
    from mooduo.addons.mooduo_dfe import servico as DS

    monkeypatch.setattr(DS, "executar", lambda conn: [{"empresa": "A", "novas": 2}, {"empresa": "B", "novas": 0}])
    cli.main(["dfe"])
    linhas = capsys.readouterr().out.strip().splitlines()
    assert len(linhas) == 2 and "'empresa': 'A'" in linhas[0] and "'empresa': 'B'" in linhas[1]


# --------------------------------------------------------------------------- orquestração do migrate()
def _dubles(monkeypatch, ordem):
    from mooduo import db, seed
    from mooduo.addons.mooduo_catalogo import fiscal_dados
    from mooduo.addons.mooduo_clientes import aliquotas_estado, localidades
    from mooduo.addons.mooduo_fatura import sincronizacao
    from mooduo.addons.mooduo_studio import regras_conta_bancaria, regras_contas
    from mooduo.modules import installer

    monkeypatch.setattr(db, "bootstrap", lambda cfg: ordem.append("bootstrap"))
    monkeypatch.setattr(installer, "install_all", lambda conn, path: ordem.append("install_all") or ["mooduo_core"])
    monkeypatch.setattr(seed, "ensure_node", lambda conn: ordem.append("ensure_node"))
    monkeypatch.setattr(seed, "seed", lambda conn: ordem.append("seed"))
    for nome, mod in (("contas_cliente", regras_contas), ("contas_bancarias", regras_conta_bancaria),
                      ("localidades", localidades), ("aliquotas", aliquotas_estado), ("fiscal", fiscal_dados),
                      ("sincronizacao", sincronizacao)):
        monkeypatch.setattr(mod, "garantir", lambda conn, _n=nome: ordem.append(_n))


def test_migrate_executa_as_etapas_na_ordem_certa_com_demonstracao(monkeypatch):
    ordem = []
    _dubles(monkeypatch, ordem)
    monkeypatch.setattr(settings, "seed_demo", True)
    assert cli.migrate() == ["mooduo_core"]
    assert ordem == ["bootstrap", "install_all", "ensure_node", "contas_cliente", "contas_bancarias", "seed", "localidades",
                     "aliquotas", "fiscal", "sincronizacao"]


def test_migrate_sem_demonstracao_nao_popula_empresas_de_exemplo(monkeypatch):
    ordem = []
    _dubles(monkeypatch, ordem)
    monkeypatch.setattr(settings, "seed_demo", False)
    cli.migrate()
    assert "seed" not in ordem and ordem[-1] == "sincronizacao" and "ensure_node" in ordem


def test_migrate_para_na_primeira_falha_sem_rodar_as_etapas_seguintes(monkeypatch):
    from mooduo.modules import installer

    ordem = []
    _dubles(monkeypatch, ordem)

    def quebra(conn, path):
        ordem.append("install_all")
        raise RuntimeError("migração quebrada")

    monkeypatch.setattr(installer, "install_all", quebra)
    with pytest.raises(RuntimeError, match="migração quebrada"):
        cli.migrate()
    assert ordem == ["bootstrap", "install_all"]


# --------------------------------------------------------------------------- logs
def _erro(**kw):
    base = dict(id=7, nivel="error", origem="server", situacao="nova", ocorrencias=3, primeira_vez="2026-11-20T08:00:00-04:00",
                ultima_vez="2026-11-20T09:00:00-04:00", metodo="POST", caminho="/frete/viagens/1/emitir-mdfe", http_status=500,
                mensagem="boom de teste", request_id="abc123", user_login="ana", company_id=None, detalhe=None, traceback=None)
    base.update(kw)
    return base


def test_logs_since_invalido_devolve_2_e_explica_no_stderr(capsys):
    assert cli.main(["logs", "--since", "ontem"]) == 2
    assert "--since inválido" in capsys.readouterr().err


def test_logs_em_texto_mostra_o_erro_e_o_cabecalho(monkeypatch, capsys):
    monkeypatch.setattr(applog, "recent_errors", lambda conn, since, **kw: [_erro()])
    assert cli.main(["logs", "--since", "1h"]) == 0
    saida = capsys.readouterr().out
    assert saida.startswith("desde ") and "== 1 erro(s) no banco" in saida and "boom de teste" in saida
    assert "#7 [error/server] nova ×3" in saida and "req=abc123 user=ana" in saida


def test_logs_filtros_da_linha_de_comando_chegam_na_consulta(monkeypatch):
    visto = {}
    monkeypatch.setattr(applog, "recent_errors", lambda conn, since, **kw: visto.update(kw) or [])
    cli.main(["logs", "--nivel", "warning", "--origem", "relay", "--limite", "5"])
    assert visto == {"situacao": "nova", "nivel": "warning", "origem": "relay", "limit": 5}
    cli.main(["logs", "--todas"])
    assert visto["situacao"] is None


def test_logs_em_json_e_valido_e_traz_so_o_que_foi_pedido(monkeypatch, capsys):
    monkeypatch.setattr(applog, "recent_errors", lambda conn, since, **kw: [_erro()])
    cli.main(["logs", "--json"])
    dados = json.loads(capsys.readouterr().out)
    assert set(dados) == {"desde", "erros", "pendentes"} and dados["erros"][0]["caminho"].endswith("emitir-mdfe")


def test_logs_json_com_arquivos_inclui_as_linhas(monkeypatch, capsys):
    monkeypatch.setattr(applog, "recent_errors", lambda conn, since, **kw: [])
    monkeypatch.setattr(applog, "file_entries", lambda since, min_level="WARNING": [{"ts": "2026-11-20T09:00:00-04:00", "level": "ERROR",
                                                                                      "service": "app", "msg": "falhou"}])
    cli.main(["logs", "--json", "--arquivos", "--nivel-arquivo", "ERROR"])
    dados = json.loads(capsys.readouterr().out)
    assert dados["linhas"][0]["msg"] == "falhou" and "erro_banco" not in dados


def test_logs_com_banco_fora_do_ar_ainda_le_os_arquivos(monkeypatch, capsys):
    def sem_banco(cfg):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(cli.db, "connect", sem_banco)
    monkeypatch.setattr(applog, "file_entries", lambda since, min_level="WARNING": [{"ts": "2026-11-20T09:00:00-04:00", "level": "WARNING",
                                                                                      "service": "app", "msg": "aviso do arquivo"}])
    assert cli.main(["logs"]) == 0
    saida = capsys.readouterr().out
    assert "banco indisponível" in saida and "connection refused" in saida and "aviso do arquivo" in saida


def test_logs_json_com_banco_fora_do_ar_marca_erro_banco(monkeypatch, capsys):
    def sem_banco(cfg):
        raise psycopg.OperationalError("sem rota")

    monkeypatch.setattr(cli.db, "connect", sem_banco)
    monkeypatch.setattr(applog, "file_entries", lambda since, min_level="WARNING": [])
    cli.main(["logs", "--json"])
    dados = json.loads(capsys.readouterr().out)
    assert "sem rota" in dados["erro_banco"] and dados["erros"] == [] and dados["linhas"] == []


def test_logs_com_erro_com_detalhe_e_traceback_imprime_os_dois(monkeypatch, capsys):
    monkeypatch.setattr(applog, "recent_errors", lambda conn, since, **kw: [_erro(detalhe={"campo": "x"}, traceback="Traceback...\nValueError: y")])
    cli.main(["logs"])
    saida = capsys.readouterr().out
    assert "detalhe: " in saida and '"campo": "x"' in saida and "ValueError: y" in saida


def test_logs_de_verdade_le_o_banco_de_teste_sem_quebrar(capsys):
    # sem dublê: usa a conexão real e a tabela mooduo_log_erro
    assert cli.main(["logs", "--since", "5m", "--todas"]) == 0
    assert "erro(s) no banco" in capsys.readouterr().out

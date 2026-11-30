# QA — linha de comando (`mooduo/cli.py`)

Arquivo: `tests/test_qa_cli.py`. Nada de rede nem de processo real: `uvicorn.run`, o relay para a nuvem (`relay_once`), a busca de DF-e
(`executar`) e o agendador (`tick`) são trocados por dublês. O `migrate()` **real** não é executado de novo (o `conftest` já o roda e ele
popula a demonstração): a orquestração é conferida com dublês que registram a ordem das chamadas.

| Caso de teste | Entrada | Resultado esperado | Arquivo::teste |
|---|---|---|---|
| Sem subcomando | `main([])` | `SystemExit(2)` com "usage" | `test_qa_cli.py::test_sem_subcomando_deve_encerrar_com_uso_e_codigo_2` |
| Subcomando desconhecido | `main(["voar"])` | `SystemExit(2)`, "invalid choice" | `::test_subcomando_desconhecido_deve_encerrar_com_codigo_2` |
| Argumentos inválidos | `--nivel debug`, `--origem marte`, `--nivel-arquivo TRACE`, `--port abc`, `--limite muitos` | `SystemExit(2)` | `::test_argumento_invalido_deve_encerrar_com_codigo_2` |
| Ajuda | `--help` | lista serve, migrate, relay, cron, dfe, logs; código 0 | `::test_ajuda_lista_todos_os_subcomandos` |
| migrate | `main(["migrate"])` | imprime "ordem de instalação: a → b → c"; log do serviço `app` | `::test_migrate_imprime_a_ordem_de_instalacao` |
| serve | `--host 127.0.0.1 --port 9123` | migra primeiro, depois `uvicorn.run("mooduo.web.app:app", host, port, proxy_headers=True)` | `::test_serve_migra_antes_de_subir_o_servidor_com_proxy_headers` |
| serve com padrões | sem argumentos | host 0.0.0.0, porta 8080 | `::test_serve_usa_host_e_porta_padrao` |
| serve com migração quebrada | `migrate` levanta | o servidor não sobe | `::test_serve_nao_sobe_o_servidor_se_a_migracao_falhar` |
| relay | `main(["relay"])` | usa `cloud_url` e `lote` da configuração; log do serviço `relay` | `::test_relay_envia_um_lote_com_a_configuracao_da_empresa` |
| cron | `main(["cron"])` | roda `tick` uma vez e imprime o resultado | `::test_cron_roda_o_agendador_uma_vez_e_imprime_o_resultado` |
| dfe sem empresas | `executar` devolve `[]` | "nenhuma empresa com certificado configurado" | `::test_dfe_sem_empresas_imprime_a_mensagem_padrao` |
| dfe com resumos | 2 resumos | uma linha por resumo | `::test_dfe_imprime_um_resumo_por_linha` |
| migrate() — ordem das etapas | dublês | bootstrap → install_all → ensure_node → contas → seed → localidades → alíquotas → fiscal → sincronização | `::test_migrate_executa_as_etapas_na_ordem_certa_com_demonstracao` |
| migrate() sem demonstração | `seed_demo=False` | não chama `seed` | `::test_migrate_sem_demonstracao_nao_popula_empresas_de_exemplo` |
| migrate() com falha | `install_all` levanta | para ali; nenhuma etapa seguinte | `::test_migrate_para_na_primeira_falha_sem_rodar_as_etapas_seguintes` |
| logs: período inválido | `--since ontem` | retorna 2 e explica no stderr | `::test_logs_since_invalido_devolve_2_e_explica_no_stderr` |
| logs em texto | 1 erro no banco | cabeçalho "desde", contagem, id, nível/origem, request id, usuário | `::test_logs_em_texto_mostra_o_erro_e_o_cabecalho` |
| logs: filtros | `--nivel`, `--origem`, `--limite`, `--todas` | chegam na consulta (`situacao=None` com `--todas`) | `::test_logs_filtros_da_linha_de_comando_chegam_na_consulta` |
| logs em JSON | `--json` | JSON válido só com `desde` e `erros` | `::test_logs_em_json_e_valido_e_traz_so_o_que_foi_pedido` |
| logs com arquivos | `--json --arquivos --nivel-arquivo ERROR` | inclui `linhas`; sem `erro_banco` | `::test_logs_json_com_arquivos_inclui_as_linhas` |
| logs com banco fora do ar | `db.connect` falha | mostra "banco indisponível" e ainda lê os arquivos | `::test_logs_com_banco_fora_do_ar_ainda_le_os_arquivos`, `::test_logs_json_com_banco_fora_do_ar_marca_erro_banco` |
| logs com detalhe/traceback | erro com `detalhe` e `traceback` | os dois aparecem | `::test_logs_com_erro_com_detalhe_e_traceback_imprime_os_dois` |
| logs reais | banco de teste sem dublê | código 0, cabeçalho de erros | `::test_logs_de_verdade_le_o_banco_de_teste_sem_quebrar` |

## Cobertura e lacunas

Antes (suíte inteira, `logs/cov_base.json`): `mooduo/cli.py` 67% (37 linhas sem cobertura: `main` e os subcomandos). Depois: ver o parágrafo
de cobertura no relatório da rodada (`docs/qa/web_app.md`). Lacuna deliberada: o `migrate()` real e o `serve` real (processo
uvicorn) não são exercitados aqui; o `migrate()` real é exercitado pelo `conftest` a cada sessão e o `serve` só faz sentido em teste de
fumaça no Docker (`docker compose up`), fora do pytest.

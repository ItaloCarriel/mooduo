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

## `criar-empresa --perfil` (instalação limpa com perfil)

Comando: `MOODUO_SEED_DEMO=0 MOODUO_ADMIN_PASSWORD=… python -m mooduo criar-empresa --perfil mooduo_interno --cnpj … --razao-social …`
(perfil em `mooduo/addons/mooduo_core/segmentos.py::PERFIS`). Grava o perfil em `mooduo_install_profile` **antes** de instalar, instala
só o fecho do perfil, nunca roda o seed, cria uma empresa e o administrador (senha só da variável, nunca impressa), aplica o ramo e liga só
os documentos fiscais do perfil. Banco sem perfil (clientes e demonstrações) segue igual.

Arquivos: `tests/test_perfil_mooduo_interno.py` (mapa, fecho, import de varejo sem guarda) e
`tests/perfil_interno/cenarios_mooduo_interno.py` (a base de verdade, num banco de teste próprio, rodada por um pytest filho sem o
`tests/conftest.py`).

| Caso de teste | Resultado esperado | Arquivo::teste |
|---|---|---|
| Perfis válidos | `validar_perfis` e `validar_mapa` sem erro | `test_perfil_mooduo_interno.py::test_mapa_e_perfis_validos` |
| Fecho | nenhum proibido; core, sync, studio, service, fiscal_br, dfe, email, financeiro e fatura dentro | `::test_fecho_do_perfil_sem_proibidos_e_com_o_que_a_mooduo_usa` |
| Manifesto puxando varejo | `validar_perfis` acusa | `::test_fecho_quebra_se_um_manifesto_passar_a_puxar_varejo` |
| Import de varejo sem guarda | falha com import novo de estoque/entrada/PDV/escrituração nos módulos do perfil | `::test_modulos_do_perfil_nao_importam_varejo_sem_guarda` |
| Banco sem perfil | nada escondido; `"estoque.movimento" in env` continua verdadeiro | `::test_sem_perfil_nada_fica_escondido_nem_fora_do_env` |
| Empresa e admin | 1 empresa (RO, Porto Velho, simples, ramo servicos), só o admin, nenhuma senha `mooduo` | `cenarios_mooduo_interno.py::test_cria_uma_empresa_e_so_o_administrador_sem_senha_publica` |
| Instalados | exatamente o fecho do perfil | `::test_instalados_sao_exatamente_o_fecho_do_perfil` |
| Tabelas | nenhuma tabela de Estoque, Entrada, PDV ou Escrituração | `::test_tabelas_de_varejo_nao_existem` |
| Reexecução | `criar-empresa` e `migrate` de novo não duplicam nem instalam fora do fecho | `::test_reexecutar_criar_empresa_e_migrate_nao_duplica_nem_instala_fora_do_fecho` |
| Recusas | `MOODUO_INSTALL_ALL=1`, `MOODUO_SEED_DEMO=1`, sem senha, outro CNPJ, outro perfil, Instalar Estoque/Entrada/PDV/Frete/Site | `::test_install_all_com_install_all_1_aborta`, `::test_instalar_modulo_proibido_e_recusado`, `::test_criar_empresa_recusa_*` |
| Rotas | `/estoque`, `/entrada`, `/pdv`, `/vendas`, `/compras`, `/dfe`, `/fiscal/sped` = 404 para o admin; home, Serviços, Clientes, Catálogo, Financeiro e Fiscal = 200 | `::test_rotas_de_varejo_404_para_o_admin`, `::test_health_e_telas_que_ficam` |
| Produto de serviço | abre e salva sem Estoque | `::test_produto_de_servico_abre_e_salva_sem_estoque` |
| NFS-e | O.S. → fatura → NFS-e (ADN simulado) autorizada; NF-e e NFC-e = `nao_habilitada` | `::test_ciclo_os_fatura_nfse_recebimento_e_estorno_sem_varejo` |
| O.S. sem varejo | recebimento, estorno do pagamento e da O.S. sem `UndefinedTable` | `::test_os_recebida_e_estornada_sem_varejo`, `::test_os_recebida_sem_estoque_nao_baixa_nem_quebra` |
| Regressão sem perfil | banco novo sem perfil instala o mesmo conjunto de antes (com o varejo) | `::test_sem_perfil_install_all_instala_o_mesmo_conjunto_de_hoje` |

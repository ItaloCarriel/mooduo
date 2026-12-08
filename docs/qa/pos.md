# QA — módulos de PDV (`mooduo_pos_base`, `mooduo_pos_retail`, `mooduo_pos_restaurant`)

## Situação real do código

Os três módulos de PDV são hoje **só manifesto (`mooduo_module.yaml`) e, no varejo e no restaurante, um `settings.yaml`**. O pacote
Python de cada um tem apenas um `__init__.py` vazio: **não existem models, migrations, views, rotas nem regra de negócio**
(`installable: false`, versão `0.0.1`, resumo "planejado"). Por isso **não há lógica de PDV para testar** (venda, sessão de caixa,
leitor de código de barras, NFC-e em contingência, comanda, divisão de conta). Os testes desta rodada protegem o contrato do que
existe e travam a premissa "planejado não é instalado nem aparece como app ativo". Quando o código nascer, os testes de comportamento
entram em arquivos próprios (`tests/test_qa_pdv_*.py`).

Arquivo: `tests/test_qa_pos_manifestos.py`.

## Casos de teste

| Caso de teste | Entrada | Resultado esperado | Arquivo::teste |
|---|---|---|---|
| Manifesto válido e nome igual à pasta | os 3 módulos | versão 0.0.1, categoria Vendas/PDV, resumo diz "planejado" | `test_qa_pos_manifestos.py::test_modulo_de_pdv_tem_manifesto_valido_e_nome_igual_a_pasta` |
| Não instalável, local-first | os 3 módulos | `installable=False`, `runtime=node_first`, sem `auto_install` | `::test_modulo_de_pdv_nao_e_instalavel_ainda_e_roda_no_balcao_local_first` |
| Dependências da base | `mooduo_pos_base` | core, sync, fiscal_br, financeiro (nessa ordem); não é app | `::test_dependencias_do_pdv_base_incluem_core_sync_fiscal_e_financeiro` |
| Varejo e restaurante | os 2 módulos | dependem só da base e são aplicativos | `::test_varejo_e_restaurante_dependem_so_da_base_e_sao_aplicativos` |
| Modelos transacionais declarados | manifestos | `pos.venda`, `pos.venda_item`; `rest.comanda`, `rest.comanda_item`, `rest.divisao_conta`; varejo sem | `::test_modelos_transacionais_declarados_seguem_o_prefixo_do_dominio` |
| Ordem de instalação | resolve_order | fiscal e financeiro antes da base; base antes de varejo/restaurante | `::test_ordem_de_instalacao_coloca_a_base_depois_do_fiscal_e_do_financeiro` |
| Desinstalar a base | downstream | derruba restaurante e varejo | `::test_desinstalar_a_base_do_pdv_derruba_varejo_e_restaurante` |
| Desinstalar o fiscal | downstream | derruba o PDV e o frete | `::test_desinstalar_o_fiscal_derruba_o_pdv_e_o_frete` |
| Resolver só o restaurante | targets | cadeia core → … → base → restaurante, sem o varejo | `::test_resolucao_so_do_restaurante_traz_a_cadeia_inteira` |
| Dependência inexistente | manifesto com `mooduo_pos_fantasma` | `ManifestError` citando o módulo | `::test_pdv_dependente_de_modulo_inexistente_e_erro_de_validacao` |
| Pacote sem código | pasta de cada módulo | só `__init__.py`, sem statements | `::test_pacote_python_do_pdv_nao_tem_codigo` |
| Sem models/migrations/views | pasta de cada módulo | nada além do pacote | `::test_pdv_nao_tem_models_migrations_nem_views` |
| Importa sem efeito colateral | `import mooduo.addons.mooduo_pos_*` | nenhum símbolo público | `::test_pacote_do_pdv_importa_sem_efeitos_colaterais` |
| Ninguém importa o PDV | varredura de `mooduo/**/*.py` | nenhuma referência ao pacote | `::test_nenhum_codigo_do_sistema_importa_o_pdv` |
| Estado no banco | `mooduo_module_state` | os 3 como `uninstalled` | `::test_pdv_fica_registrado_como_nao_instalado` |
| Tela de módulos | `module_overview` | não instalável, `uninstalled`, profundidade maior que a da base | `::test_tela_de_modulos_lista_o_pdv_como_nao_instalavel` |
| Menu do app | `apps_for` com módulos "instalados" | cartões PDV/Restaurante `ready=False` (sem rota) | `::test_apps_do_menu_do_pdv_nao_aparecem_ativos_sem_o_modulo_instalado` |
| Settings do varejo | `settings.yaml` | `pdv.venda_offline`, `pdv.pedir_cpf` (bool, por empresa, padrão ligado) | `::test_varejo_declara_as_configuracoes_do_caixa` |
| Settings do restaurante | `settings.yaml` | taxa de serviço int 0–30 (padrão 10) e dividir conta | `::test_restaurante_declara_taxa_de_servico_com_limites_e_dividir_conta` |
| Taxa de serviço, bordas | 0, 10, 30, " 15 " / -1, 31, 100, "abc", "", "10,5" | aceita as primeiras; `ValueError` nas demais | `::test_taxa_de_servico_aceita_valores_dentro_do_limite`, `::test_taxa_de_servico_recusa_valor_fora_do_limite_ou_nao_numerico` |
| Booleanos do formulário | "1", "true", "on", "0", "false", "", None | interpreta corretamente | `::test_configuracoes_booleanas_do_pdv_interpretam_o_formulario` |
| Chaves únicas no sistema | `load_registry` | nenhuma chave repetida entre módulos | `::test_chaves_do_pdv_nao_colidem_com_as_de_outros_modulos` |
| Seções marcadas como não instaladas | `load_registry(installed=...)` | `pdv` e `restaurante` com `installed=False` | `::test_secoes_do_pdv_ficam_marcadas_como_nao_instaladas_quando_o_modulo_nao_esta` |
| Padrões sem banco | `definition(...)` | padrão lido do YAML | `::test_defaults_do_pdv_sao_lidos_sem_banco_do_yaml` |
| Limite de campos por bloco | grupos do PDV | no máximo 5 por grupo | `::test_grupos_do_pdv_respeitam_o_limite_de_campos_por_bloco` |
| Contrato dos manifestos do frete e do fiscal | `mooduo_frete`, `mooduo_fiscal_br` | modelos declarados, runtime `node_only`, `company_id`, fiscal não publica | `::test_manifesto_do_frete_lista_os_seis_modelos_e_a_cadeia_fiscal`, `::test_manifesto_do_fiscal_declara_certificado_no_balcao_e_nao_publica_para_a_nuvem`, `::test_todo_modelo_do_frete_e_do_fiscal_declarado_existe_no_orm` |
| Manifestos inválidos | lista, sem licença, runtime errado | `ManifestError` clara; dependência implícita do core | `::test_manifestos_invalidos_sao_recusados_com_mensagem_clara` |

## Cobertura e lacunas

Os pacotes não têm linhas executáveis (`__init__.py` vazios): cobertura "100%" sem significado. **Lacuna total de comportamento**:
nada de venda, sessão de caixa, estoque, NFC-e (a emissão da NFC-e em si é coberta em `docs/qa/fiscal_br.md`), comanda ou divisão de
conta existe ainda. Os testes de manifesto ficam como rede de segurança: se alguém marcar `installable: true` sem criar migrations, ou
criar código sem ajustar o resumo "planejado", os testes avisam.

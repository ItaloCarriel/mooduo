# Bugs encontrados pela rodada de QA

Cada bug tem um teste que o prova. **Corrigido** = o teste está verde e protege a correção; **Aberto** = o teste está
marcado `xfail(strict=True)` com o código do bug (ele passa a falhar quando o bug for resolvido, para lembrar de tirar o xfail).
Bugs achados por área em outras frentes ficam em `docs/qa/BUGS_*.md`.

## Financeiro (lançamentos, baixa, relatórios)

### BUG-001 — Estornar a baixa não reabre a parcela · **Corrigido**
- **Correção:** `pagar_ou_receber` grava `fin_parcela_baixa` (parcela, pagamento, valor). `estornar_movimento` do
  pagamento devolve esse valor, reabre a parcela e tira o `pagamento_id` da linha. A fatura continua `lancada`.
- **Teste:** `tests/test_qa_pagamentos.py::test_estorno_de_pagamento_deve_reabrir_a_parcela_e_o_saldo`.

### BUG-002 — Fatura com baixa pode ser estornada sem desfazer o pagamento · **Corrigido**
- **Correção:** estornar a fatura estorna antes cada pagamento que a baixou (e com isso reabre a parcela) e, em seguida,
  gera o documento invertido. A parcela da fatura estornada fica `cancelada`, para não continuar em aberto.
- **Teste:** `tests/test_qa_pagamentos.py::test_estorno_de_fatura_ja_paga_estorna_o_pagamento`.

### BUG-003 — Duas baixas simultâneas da mesma parcela entravam em dobro · **Corrigido**
- **Como reproduzir:** duas transações chamam `pagar_ou_receber` na mesma linha a receber ao mesmo tempo.
- **Obtido (antes):** as duas liam o mesmo residual e geravam dois lançamentos de banco (R$ 300 para uma fatura de R$ 150).
- **Correção:** `pagar_ou_receber` trava a linha (`SELECT … FOR UPDATE`) antes de ler o residual; a segunda baixa espera e
  recebe “Esta linha já foi baixada” (`mooduo/addons/mooduo_fatura/servico.py`).
- **Teste:** `tests/test_qa_pagamentos.py::test_dois_recebimentos_simultaneos_nao_podem_quitar_a_mesma_parcela_duas_vezes`.

### BUG-004 — PDF do relatório com acento no nome quebrava o cabeçalho; meio centavo arredondava para baixo · **Corrigido**
- **Como reproduzir:** abrir `/financeiro/relatorios/balanco.pdf` (nome “Balanço …pdf”): o `Content-Disposition` saía em latin-1
  cru (ilegível em clientes HTTP). E `num_cont(Decimal("0.005"))` mostrava `0,00` (arredondamento do banqueiro) e valor negativo
  minúsculo aparecia como `(0,00)`.
- **Correção:** nome em `filename*=UTF-8''…` (RFC 6266) com `filename` ASCII; `num_cont` arredonda HALF_UP como o resto do
  sistema e zero não leva parênteses (`mooduo/web/financeiro_web.py`).
- **Testes:** `tests/test_qa_relatorios_web.py::test_pdf_do_relatorio_deve_vir_como_anexo_pdf`,
  `::test_num_cont_deve_formatar_em_reais_com_negativo_entre_parenteses`.

### BUG-005 — Primeira numeração simultânea de uma empresa nova dava erro de chave duplicada · **Corrigido**
- **Como reproduzir:** numa empresa ainda sem a sequência `fin.movimento.lancamento`, lance dois lançamentos ao mesmo tempo.
- **Obtido (antes):** `UniqueViolation … settings_sequencia_company_id_codigo_key` (uma transação vencia; as outras falhavam).
- **Correção:** `sequencia.obter` pega `pg_advisory_xact_lock` por empresa+código antes de criar a sequência e confere de novo
  (`mooduo/addons/mooduo_settings/sequencia.py`).
- **Teste:** `tests/test_qa_pagamentos.py::test_numeracao_de_lancamentos_simultaneos_nao_repete_numero`.

### BUG-006 — "Hoje" do financeiro usava a data em UTC · **Corrigido**
- **Como reproduzir:** com o processo em America/Manaus (UTC−4), lance qualquer documento depois das 20h: `data` ficava no dia
  seguinte, e a DRE/balanço "Ano até hoje" (que usa a data local) não o incluía. Pegou o teste
  `test_relatorios_seguem_o_plano_e_ignoram_rascunho`, que só falhava à noite.
- **Correção:** `servico._hoje` usa a data local (`mooduo/addons/mooduo_fatura/servico.py`).
- **Teste:** `tests/test_qa_lancamentos.py::test_deve_usar_a_data_de_hoje_quando_o_lancamento_nao_tem_data`.
- **Atenção:** outros pontos ainda usam `clock.now().date()` (UTC) para "hoje" — por exemplo a numeração por ano/mês em
  `mooduo_settings/sequencia.py` e módulos de serviço; revisar se a regra do dia local deve valer neles.

## Observações (não são bugs do sistema)

- `import mooduo.web.app` falha se os modelos dos módulos ainda não foram importados (o CLI e o lifespan fazem isso antes);
  testes que importam a web diretamente precisam carregar os modelos antes (`tests/test_qa_relatorios_web.py::_Web`).

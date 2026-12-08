# Bugs — catálogo, clientes, núcleo e configurações

Achados da rodada de QA destes módulos. Cada item diz como reproduzir, o esperado, o obtido e o teste que prova.

## Corrigidos nesta rodada

### BUG-SET-01 — mensagem "as parcelas somam 9E+1%" (baixa)
- **Onde:** `mooduo_settings/models.py`, `CondicaoPagamento._conferir`.
- **Como reproduzir:** criar uma condição de pagamento com uma única parcela de 90% (ou 60% + 50%).
- **Esperado:** "as parcelas somam 90%. Elas precisam somar 100%."
- **Obtido:** "as parcelas somam 9E+1%" (e "1.1E+2%" para 110%), porque `Decimal.normalize()` usa notação científica.
- **Correção:** `format(soma.normalize(), 'f')`.
- **Teste:** `test_qa_settings_regras.py::test_deve_recusar_condicao_sem_parcela_ou_que_nao_soma_100`.

### BUG-SET-02 — dinheiro arredondado pelo critério bancário (baixa)
- **Onde:** `mooduo_settings/models.py` (`SettingDef.parse`, tipo `money`) e `mooduo_settings/relatorio.py` (`_brl`).
- **Como reproduzir:** configuração em dinheiro com `0,005`, ou relatório com valor `-2.005`.
- **Esperado:** arredondar metade para cima, como o restante do sistema (`gerar_parcelas` já usa `ROUND_HALF_UP`): `0,01` e `R$ -2,01`.
- **Obtido:** `0,00` e `R$ -2,00` (arredondamento padrão do `Decimal`, metade para o par).
- **Correção:** `quantize(Decimal("0.01"), ROUND_HALF_UP)` nos dois pontos.
- **Testes:** `test_qa_settings_regras.py::test_deve_converter_dinheiro_para_texto_com_duas_casas` e `::test_deve_formatar_moeda_brasileira`.

## Abertos (teste `xfail(strict=True)` no lugar)

### BUG-CORE-01 — CEP e inscrição estadual só com letras são apagados em silêncio (baixa)
- **Onde:** `mooduo_core/models.py`, `_company_hook` (a correção não foi feita porque o arquivo tem alterações de outra sessão no `git status`).
- **Como reproduzir:** cadastrar empresa com CEP `abc` ou inscrição estadual `abc`.
- **Esperado:** erro "CEP: use os 8 números…" / "Inscrição estadual: use só os números… ou ISENTO", como acontece com `123` ou `1234567`.
- **Obtido:** `only_digits("abc")` devolve vazio e o campo é gravado como `NULL`, sem aviso: o usuário digita um valor inválido e ele some.
- **Correção sugerida:** recusar quando o texto informado não é vazio e não sobra nenhum dígito (comparar `vals["cep"]` antes e depois de `only_digits`).
- **Teste:** `test_qa_core_regras.py::test_deve_recusar_cep_e_ie_digitados_so_com_letras_em_vez_de_apagar_o_valor` (2 casos).

## Observações (não são bugs do código testado)

- **`mooduo_service/settings.yaml` inválido na árvore de trabalho.** Durante a rodada, o arquivo (alterado por outra sessão, ainda não commitado) tinha `help:` com `: ` sem aspas (linha 26 e 32), o que derruba a subida do app com `yaml.scanner.ScannerError` e quebra **toda** a suíte. Conferir antes do commit (`python -c "import yaml; yaml.safe_load(open('mooduo/addons/mooduo_service/settings.yaml', encoding='utf-8'))"`). As execuções de QA usaram a versão do `HEAD` desse arquivo.
- **Formulário parcial zera selects ausentes.** Um POST em `/produtos/<id>` só com `nome`, `sku` e `preco_base` troca `origem_mercadoria` e `tipo_produto` por vazio. É o comportamento do `FormHelper.parse` (campo do formulário que não veio = vazio); o navegador sempre envia os selects, então não é defeito. Os testes de tela levam isso em conta.
- **Conta de pagamento do cliente × conta padrão do faturamento.** O cadastro do cliente só aceita conta de pagamento com prefixo `2.1.01.001.` (validação em `_conta_do_grupo`), mas a conta padrão que a fatura usa para "a pagar" (`mooduo_fatura.servico.CONTAS["pagar"]`) é `2.1.01.002.003`. Quem quiser usar a conta padrão no cadastro do cliente recebe "precisa ser uma conta do grupo 2.1.01.001". Se a intenção é aceitar as duas, ajustar o prefixo; se não, nada a fazer. Fica para decisão do dono do plano de contas.

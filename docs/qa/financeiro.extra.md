## Cobertura e achados

- `mooduo_fatura` e `mooduo_financeiro` já passavam de 88% de linhas antes deste trabalho; o buraco real estava nas
  **regras de borda** (valor zero/negativo/máximo, data inválida, parcelas que não fecham, baixa repetida,
  concorrência) e nas **rotas HTTP** (`fatura_web.py` 41%, `financeiro_web.py` 29%). Os testes novos miram nisso.
- Concorrência usa duas ou mais conexões reais (threads) numa empresa criada só para o teste (`tests/qa_helpers.py`),
  que é apagada ao final. A baixa simultânea da mesma parcela e a primeira numeração simultânea de uma empresa
  nova revelaram bugs reais (BUG-003 e BUG-005, corrigidos).
- Estorno depois da baixa (BUG-001 e BUG-002) segue **aberto**: os testes estão como `xfail(strict=True)` e
  viram falha vermelha no dia em que o comportamento for corrigido (aí é só remover o `xfail`).
- Fora do escopo desta rodada: cálculo de imposto na entrada de NF-e (ver `docs/qa/entrada.md`).

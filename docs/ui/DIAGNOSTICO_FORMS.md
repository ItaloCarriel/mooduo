# Diagnóstico das telas (List, Form, Kanban, Search) — 30/11/2026

Inventário das visões XML base (sem heranças) de todos os módulos, feito para a padronização dos formulários
(`docs/ui/PADRAO_FORMS.md`). Preenchimento medido no banco real (base ainda pequena: 31 parceiros, 163 produtos,
32 vendas, 9 compras, 17 OS, 51 faturas, 3 pets), então serve de indício, não de regra.

## Situação por tipo de tela

| Tela | Qtde | Situação | Nota |
|---|---|---|---|
| Form | 65 (+heranças) | Cadastros grandes (Cliente, Produto) já tinham topo estratégico, abas por tarefa e blocos de até 5 campos, com teste. Documentos (Venda, Compra, Fatura, OS) tinham grupos sem título, gerencial e campos raros no topo e aba só para "Notas". 40 forms simples (2–10 campos) sem abas, ok. | 6/10 antes, 8/10 depois das levas 1 e 2 |
| List | 64 | 51 começam com o link do registro; média de 4,9 colunas (só 1 com mais de 8); das 10 com situação, só 5 usam `badge`; nenhuma usa colunas opcionais. | 7/10 |
| Kanban | 6 (+2 heranças) | Só produto, parceiro, categoria, geração da escrituração e OS (geral e pet). Estrutura igual (título, 2 linhas, rodapé). | 7/10 (pouca cobertura) |
| Search | 64 | 20 sem nenhum filtro, 45 sem agrupar por, 9 só com 1 campo; 19 completas (campos + filtros + agrupamentos). | 5/10 |

## Inconsistências entre módulos (forms)

- Nome da aba do "resto": `Outros` (produto, cliente), `Outras informações` (venda, compra, fatura), `Observação` (pet),
  `Notas` (venda, compra, fatura, carrinho) → padronizado para **Outras informações**, última aba, com o grupo
  **Observação** dentro.
- Grupos do topo sem título em Venda, Compra e Fatura (só 1 seção com título em cada) → seções com título.
- Campos automáticos/gerenciais no topo (conta analítica, etiquetas, comissão do comprador, serviço de campo).
- OS com 13 abas, duas delas para dados nunca preenchidos (Selo/Inmetro e NF de conserto: 0%).
- Fatura apontava para `observacao`, que não existe em `fin.movimento` (o campo é `narracao`, 29% preenchido e invisível).
- `<header>` do XML não é desenhado: botões e barra de situação vêm do código (`flow_buttons`, `cfg.stages`).
- Obrigatório não tem asterisco no form genérico (só o Studio usa `.o-req`); mudar exige `_arch.html`.
- Extensão de visão que não acha o alvo é ignorada em silêncio por `V.resolve` → reorganizar blocos pode
  desligar uma tela por ramo sem erro. `tests/test_padrao_forms.py` resolve de forma estrita para pegar isso.

## Campos pouco usados (preenchimento nos registros reais)

- **Produto (163):** 0% em preço a prazo/caixa/revendedor, desconto à vista, margem de revenda, promoção (5 campos),
  custo médio, histórico de compra, redução da base ICMS, reforma tributária, estoque mín./máx., reposição, balança,
  farmácia, ANP/GLP; abertos e usados: código, código de barras (61%), preço (58%), custo/margens/atacado (47%), NCM (96%),
  CST/alíquota ICMS (95%), PIS/COFINS (75%).
- **Cliente (31):** 0% em RG/órgão/expedição, família, cônjuge, moradia, cartão, avalista, análise de crédito, dados
  de funcionário (exceto código 13%), venda a prazo/PDV; usados: CPF/CNPJ (84%), telefone (58%), endereço (~65%),
  IE (48%), papéis cliente/fornecedor.
- **Venda (32):** referência 72%, analítica 56% (automática), vendedor 22%, etiquetas 22%, condição/forma 28%, desconto 0%.
- **Compra (9):** forma de pagamento 89%; comprador, condição, comissão, observação 0%.
- **OS (17):** serviço de campo, selo, Inmetro, NF de conserto, laudo, horas, quilometragem, renavam 0%.
- **Fatura (51):** narração 29%, vencimento 43%, transporte e origem da nota ~0% (só devoluções).

Medidas antes/depois de cada form: veja os PRs #23 e #24.

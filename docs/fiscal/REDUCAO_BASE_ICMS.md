# Redução da base de cálculo do ICMS (CST 20)

## Onde fica
Três campos, na regra do NCM/CEST por estado (`fiscal_tributacao`), no grupo de tributação (`fiscal_grupo_tributacao`) e no produto (`core_produto`). Migração `mooduo_catalogo/migrations/0023_reducao_base_icms.sql` (idempotente; o percentual tem de ser maior que 0 e menor que 100).

| Campo | O que é |
| --- | --- |
| `icms_reducao_base_percentual` | percentual que sai da base (ex.: 41,6667 para carga de 7% sobre 12%) |
| `icms_reducao_base_fundamento` | norma, anexo e item (ex.: RICMS/RO, Anexo II, Parte 2, item 18) |
| `icms_reducao_base_condicao` | o que a lei exige e o sistema não confere (origem, espécie, termo de acordo…) |

Telas: Produto › Fiscal › "Redução da base de cálculo do ICMS (CST 20)"; NCM e CEST › aba "ICMS por estado" (colunas da linha); Grupo de tributação › "Tributação de saída" e "Tributação adicional".

## Fluxo de dados
`dados_fiscais` (regra do NCM, CEST por cima) → `ajustar_ao_regime` → `reaplicar_em_produtos` / gancho do produto.

* Regime normal: CST 00 com percentual vira **20** (e 10 vira 70). CST sem base a reduzir (40, 41, 50, 60…) tira a redução.
* Simples e MEI: o CSOSN não tem redução. A regra continua em CST (20), o produto recebe **102** (tabela de equivalências: 20 → 102) e a redução fica guardada, sem efeito. Se a empresa voltar ao regime normal, o produto volta para 20.
* A regra do estado manda: regra sem redução tira a redução do produto na reaplicação; grupo sem redução também.

## Emissão (NF-e/NFC-e)
* CST 20: `pRedBC`, `vBC` reduzida e `vICMS` sobre a base reduzida. `vNF` não muda.
* A redução é da operação **interna**. Na interestadual a nota sai em CST 00, pela alíquota interestadual cheia (o Anexo II não dá a redução para a saída interestadual; revisar com o contador).
* `vICMSDeson` + `motDesICMS` só saem se o produto tiver o motivo da desoneração (3, 9 ou 12). RO não obriga para a redução de base; fica opcional.
* CST 20 sem percentual trava a emissão e aparece na lista de pendências do produto. CST 70/10 (ST) continua sem suporte do emissor, como antes.

## Anexo II gravado (RICMS/RO consolidado até o Dec. 31.618/26)
| Grupo | Item | Alíquota | Redução | Carga |
| --- | --- | --- | --- | --- |
| Peixes frescos, resfriados ou congelados (NCM 0302, 0303, 0304) | Parte 2, item 08 | 12% (art. 12, I, "b", 3) | 58,3333% | 5% |
| Carnes e comestíveis do abate de aves, suínos, bovinos, ovinos e coelhos | Parte 2, item 18 | 12% (art. 12, I, "b", 2) | 41,6667% | 7% |
| Motocicletas novas (8711) | Parte 2, item 10 | 19,5% (art. 12, I, "e") | 38,4615% | 12% |
| Reboques e semirreboques (8716) | Parte 2, item 35 | 19,5% (art. 12, I, "e") | 58,9744% | 8% |

O que ficou de fora (fonte ambígua, espécie com isenção própria, fora do item) está na prévia `previa_reducao_base_icms.xlsx`.

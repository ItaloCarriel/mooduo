# Pesquisa de tributação por NCM em lotes (RO, AC e MT)

Procedimento do agendamento local **`tributacao-ncm-lote`**. A cada execução: 10 NCMs, na ordem **federais → ICMS por UF → CEST/ST**.
Quem pesquisa é um agente com acesso à web; quem escreve no banco é `scripts/tributacao_lote.py` (valida e grava pelo ORM do Mooduo).

## Regra de ouro
**Nada é inventado.** Cada valor gravado precisa de **fonte oficial** (URL da página/PDF lido nesta execução) e **base legal** curta
(norma, anexo, item). Não achou, ou a fonte é blog/consultoria/IA: `status: "sem_dado"`. O banco já tem dado da empresa: a pesquisa só
**preenche campo vazio**; valor diferente vira divergência no retorno (nada é trocado).

## Como executar (Bash; o contêiner precisa estar de pé)
```bash
export MSYS_NO_PATHCONV=1
cd /c/PROJETOS/mooduo
docker exec -i mooduo-app-1 python - proximos 10 < scripts/tributacao_lote.py        # lote: NCMs, dado atual, CESTs
# ... pesquisar, montar lote.json ...
docker cp lote.json mooduo-app-1:/tmp/lote.json
docker exec -i mooduo-app-1 python - gravar /tmp/lote.json --simular < scripts/tributacao_lote.py   # confere (não grava)
docker exec -i mooduo-app-1 python - gravar /tmp/lote.json           < scripts/tributacao_lote.py   # grava
docker exec -i mooduo-app-1 python - situacao                         < scripts/tributacao_lote.py   # andamento
```
`proximos` devolve até 10 NCMs ainda não pesquisados (os usados em produtos e os com CEST vêm primeiro), o que já existe por UF e os CESTs ligados.
Formato do `lote.json` e regras de gravação: cabeçalho de `scripts/tributacao_lote.py`.

## Etapa 1 — federais (PIS, COFINS, IPI), no NCM (sem UF)
Campos: `pis_cst_saida`, `cofins_cst_saida`, `pis_percentual_saida`, `cofins_percentual_saida`, `ipi_cst_saida`, `ipi_tipo_aliquota_saida`
(`percentual`), e os de entrada (`pis_cst_entrada`, `cofins_cst_entrada`, `pis_percentual_entrada`, `cofins_percentual_entrada`,
`ipi_cst_entrada`, `ipi_tipo_aliquota_entrada`, `ipi_percentual_entrada`). As listas de CST são as do Mooduo (`mooduo_catalogo/tabelas.py`).
* **IPI:** alíquota da **TIPI** vigente (Receita Federal, gov.br). NT = alíquota 0 → CST de saída 51 (tributada com alíquota zero); NT → 53; "imune" → 54.
* **PIS/COFINS:** regra geral do regime não cumulativo 1,65% / 7,6% (CST saída 01); cumulativo 0,65% / 3% é do regime da empresa, não do produto.
  Produto com regime próprio (monofásico: medicamentos, perfumaria, autopeças, veículos, bebidas, combustíveis; alíquota zero; isento; suspensão) só
  entra com **o texto legal** (Planalto) listando o NCM: monofásico revenda → CST 04; alíquota zero → 06; isenta → 07; sem incidência → 08.
  Entrada: CST 50 (com crédito) quando tributado; 73 (alíquota zero), 70/71/74 conforme o caso.
* Federal igual para todas as UFs: pesquisa **uma vez por NCM**.

## Etapa 2 — ICMS por UF (RO, AC, MT), em `fiscal.tributacao` do NCM
Fontes: RICMS e anexos da própria SEFAZ (RO: SEFIN-RO, RICMS Decreto 22.721/2018; AC: SEFAZ-AC; MT: SEFAZ-MT, RICMS Decreto 2.212/2014 e anexos de ST/benefícios).
Convenção do Mooduo (veja os dados que já existem para RO):
| Situação | `icms_cst_csosn` | `icms_aliquota` | `cfop_saida` | outros |
|---|---|---|---|---|
| Tributado | `00` | percentual interno (ex.: `17,5`) | `5102` | `icms_fecoep_percentual` se o estado cobra fundo (com fonte) |
| Isento | `40` | `II` | `5102` | |
| Não tributado | `41` | `NN` | `5102` | |
| Substituição tributária (ICMS já retido) | `60` | `FF` | `5405` | `apuracao_icms: "st"`, MVAs na etapa 3 |
Redução de base (`20`), diferimento (`51`) e demais: só com texto da norma; senão `sem_dado`. Alíquota **interna** de cada UF e FECOEP: o valor vem do
RICMS da UF (cite o artigo), nunca de memória.

## Etapa 3 — CEST e substituição tributária
* CEST × NCM: **Convênio ICMS 142/2018** (CONFAZ) e anexos de cada estado. Os CESTs já ligados ao NCM vêm no lote. CEST que a fonte indica e o
  Mooduo não tem: registre na `observacao` (o script não cria CEST nem vínculo).
* Por CEST e UF (em `cests[].icms[UF]`): `mva_original`, `mva_4`, `mva_7`, `mva_12` (MVA ajustada para operação interestadual com 4%, 7% e 12%),
  `icms_cst_csosn` `60`, `icms_aliquota` `FF`, `cfop_saida` `5405`, `apuracao_icms` `st`.
* Tabela de MVA da UF publica os quatro valores? Use-os. Publica só a original? Os ajustados podem ser calculados
  `MVA_aj = ((1 + MVA_orig) × (1 − ALQ_inter) / (1 − ALQ_intra) − 1) × 100`, com `ALQ_intra` = alíquota interna da UF **incluindo FECOEP**
  quando o estado a considera (conferido nos dados de RO: MVA 35 → 60,99 com 19,5%). Só calcule se citar a norma da fórmula; em `base_legal`
  escreva "MVA ajustada calculada". Sem a citação: grave só a original.
* Isentos/benefícios por NCM ou CEST (anexos de isenção): `icms_cst_csosn` `40`, `icms_aliquota` `II`.

## Rotina de cada execução
1. `proximos 10`. Se vier lote vazio: informe "fila concluída" e pare.
2. Para cada NCM, na ordem das etapas, pesquise com `firecrawl_search`/`firecrawl_scrape` restrito aos domínios oficiais
   (`gov.br/receitafederal`, `planalto.gov.br`, `confaz.fazenda.gov.br`, `sefin.ro.gov.br`, `sefaz.ac.gov.br`, `sefaz.mt.gov.br`).
   No máximo 3 buscas por NCM e etapa; reaproveite a mesma página para NCMs do mesmo capítulo/anexo. Não achou: `sem_dado`.
3. Monte o `lote.json`, rode com `--simular`, leia `avisos`/`divergencias`, corrija e grave.
4. Resposta final curta: NCMs gravados, quantos `sem_dado`, divergências, e o `situacao` (andamento).

## Fora do escopo
Alíquotas de IBS/CBS (reforma tributária) não entram aqui. Nada disso substitui validação do contador antes de emitir nota.

# Pesquisa de tributação por NCM em lotes (RO, AC e MT)

Procedimento do agendamento local **`tributacao-ncm-lote`**. A cada execução: 10 NCMs, na ordem **federais → ICMS por UF → CEST/ST**.
Quem pesquisa é um agente com acesso à web; quem escreve no banco é `scripts/tributacao_lote.py` (valida e grava pelo ORM do Mooduo).

## Regra de ouro
**Nada é inventado.** TODA definição (cada bloco federal, cada ICMS por UF, cada MVA, cada isenção, cada vínculo CEST x NCM) precisa de
**fonte oficial** (URL da página/PDF lido nesta execução) e **fundamento legal** em `base_legal`: norma (lei, decreto, convênio, protocolo),
**artigo/anexo/parte/item** e, quando houver, a **vigência** ("Convênio ICMS 142/2018, Anexo VI, item 1.0; vigente desde 2019-01-01"). O script
**recusa** (não grava) bloco sem fonte `http…` ou com fundamento curto (< 15 caracteres), e guarda fonte e fundamento no próprio cadastro
(`fundamento_legal`/`fonte_url` na tributação por UF e no CEST; `fundamento_federal`/`fonte_federal` no NCM e no CEST).
Não achou, ou a fonte é blog/consultoria/IA: `status: "sem_dado"`. O banco já tem dado da empresa: a pesquisa só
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

## Etapa 1 — federais (PIS, COFINS, IPI), no NCM (sem UF): são tributos **nacionais**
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

## Etapa 3 — CEST, substituição tributária e vínculo CEST x NCM **por UF**
O CEST de um NCM pode mudar de um estado para outro (cada UF publica seus anexos de ST, a partir do Convênio ICMS 142/2018). Por isso o
vínculo é pesquisado e guardado **por UF**, com a norma de cada uma (`fiscal_cest_ncm_uf`); o par também é ligado no cadastro (`fiscal_cest_ncm`).
* Para cada UF, ache nos anexos da SEFAZ (e no Convênio 142/2018) em que CEST o NCM cai. Em `cests[]`, informe `vinculo: {UF: {fonte, base_legal}}`
  só nas UFs em que a fonte confirma. UF em que o NCM não tem CEST: não informe (e registre na `observacao`).
* CEST que a fonte indica e o Mooduo não tem: informe `criar: {descricao, segmento, fonte, base_legal}` (descrição e segmento como no
  Convênio 142/2018, com anexo e item). Sem esses dados o CEST não é criado.
* Por CEST e UF (em `cests[].icms[UF]`): `mva_original`, `mva_4`, `mva_7`, `mva_12` (MVA ajustada para operação interestadual com 4%, 7% e 12%),
  `icms_cst_csosn` `60`, `icms_aliquota` `FF`, `cfop_saida` `5405`, `apuracao_icms` `st`.
* Tabela de MVA da UF publica os quatro valores? Use-os. Publica só a original? Os ajustados podem ser calculados
  `MVA_aj = ((1 + MVA_orig) × (1 − ALQ_inter) / (1 − ALQ_intra) − 1) × 100`, com `ALQ_intra` = alíquota interna da UF **incluindo FECOEP**
  quando o estado a considera (conferido nos dados de RO: MVA 35 → 60,99 com 19,5%). Só calcule se citar a norma da fórmula; em `base_legal`
  escreva "MVA ajustada calculada" + a norma. Sem a citação: grave só a original.
* Isentos/benefícios por NCM ou CEST (anexos de isenção): `icms_cst_csosn` `40`, `icms_aliquota` `II`.

## Dado padrão de instalação
Tudo que é pesquisado vira **dado padrão do sistema**: a cada execução, depois de gravar, exporte o conjunto e confirme-o no repositório.
```bash
docker exec -i mooduo-app-1 python - exportar < scripts/tributacao_lote.py > mooduo/addons/mooduo_catalogo/data/tributacao_pesquisada.jsonl
git add mooduo/addons/mooduo_catalogo/data/tributacao_pesquisada.jsonl
git commit -m "Tributacao pesquisada por NCM: lote <data>" -- mooduo/addons/mooduo_catalogo/data/tributacao_pesquisada.jsonl
git push origin main      # nunca force push; se falhar, relate e pare
```
O arquivo (um NCM por linha, ordenado) é carregado em toda instalação por `fiscal_dados.aplicar_pesquisa`: preenche só o que está vazio, cria o CEST
que falta e o vínculo CEST x NCM por UF, e só traz os estados das empresas cadastradas (uma empresa nova de outro estado traz as linhas desse estado
na subida seguinte). Só commite esse arquivo (`-- <caminho>`), nunca outros que estejam alterados na árvore de trabalho.

## Fontes grandes: SEMPRE em cache local, nunca pela ferramenta de internet
A TIPI (15 mil linhas) e os anexos de ST (centenas de páginas) **não cabem** numa leitura por `firecrawl_scrape`/`WebFetch`: a extração sai parcial,
gasta centenas de créditos e não devolve a linha do NCM. Por isso existe `scripts/fontes_oficiais.py` (consulta local, sem créditos):
```bash
python scripts/fontes_oficiais.py tipi 84213100 22030000            # IPI da TIPI: alíquota, EX, CST sugerido, fonte e base_legal prontas
python scripts/fontes_oficiais.py baixar <URL> <nome.pdf>           # baixa UM documento oficial para o cache (domínios oficiais; é dado, nunca executado)
python scripts/fontes_oficiais.py buscar <nome.pdf> 84213990 3      # trechos do documento com o NCM (ou CEST) e 3 linhas de contexto
python scripts/fontes_oficiais.py listar
```
* **Autorização:** o responsável autorizou baixar, para esse cache, documentos **oficiais** (TIPI, leis no Planalto, Convênio ICMS 142/2018 no CONFAZ,
  anexos/RICMS da SEFIN-RO, SEFAZ-AC e SEFAZ-MT). Fora desses domínios, não baixe. O script recusa o resto.
* **IPI:** `tipi` primeiro (a planilha oficial é baixada sozinha na primeira vez). Use o `base_legal` e a `fonte` que ele devolve.
* **Anexos/convênios/leis:** localize o endereço oficial com `firecrawl_search` (só a busca, que é barata), baixe com `baixar` e consulte com `buscar`.
  Um mesmo documento serve a todos os NCMs: baixe uma vez, o cache fica entre as execuções. Não repita `baixar` do que já está em `listar`.
* **Nunca** use `firecrawl_scrape` em PDF com mais de 15 páginas, nem `maxPages` acima de 15; nunca tente ler a TIPI por ferramenta de internet.
* O `base_legal` de um dado vindo de documento baixado cita a norma e o item/página (`buscar` informa a página); a `fonte` é o endereço de onde baixou.

## Agente autônomo: duas fases por execução
* **Fase A — fontes.** `fontes_oficiais.py catalogo` lista os documentos essenciais (PIS/COFINS geral, monofásico e alíquota zero; RICMS de RO, AC e MT com
  anexos de isenção e ST; Convênio ICMS 142/2018 e 35/2011; TIPI) e o estado de cada um (`ok`, `pendente`, `indisponivel`). O agente acha o texto oficial
  vigente por busca (endereços de lei e de SEFAZ mudam e dão 404, por isso a lista diz *o que* buscar, não *onde*), baixa com `baixar`, confere com `buscar` e
  marca com `registrar` (norma e vigência). Até 5 itens por execução; 404/ilegível: tenta outro resultado; 3 falhas = `falhou` → `indisponivel`.
  Enquanto houver item `pendente`, a execução termina na Fase A **sem consumir NCMs**. Documento `ok` com mais de 90 dias é reaberto e refeito (`reabrir`).
* **Fase B — lote.** Só com as fontes prontas (ou `indisponivel`, e então a etapa que depende delas fica de fora e o NCM volta depois como `parcial`).
* `buscar` procura o NCM completo, a **subposição** (3303.00) e a **posição** (33.03), porque leis de regime monofásico e alíquota zero listam a posição.

## Falha de ferramenta NÃO é "sem dado"
`sem_dado` só vale quando a fonte oficial foi **lida por inteiro** e **não traz** o NCM/UF. Fonte que não abriu, PDF truncado, busca sem resultado útil,
limite de créditos: isso é falha da ferramenta e o NCM **não entra no `lote.json`** (marcá-lo `sem_dado` o tiraria da fila para sempre). Em vez disso:
```bash
docker exec -i mooduo-app-1 python - adiar 21069090 22030000 "TIPI nao lida: <motivo curto>" < scripts/tributacao_lote.py
```
`adiar` devolve o NCM ao fim da fila; depois de 3 adiamentos ele sai da fila e aparece em `esgotados_para_revisao` no `situacao`, para revisão humana. Se **todos** os
NCMs do lote falharem pela mesma causa (ferramenta, rede, cache), adie-os, descreva a causa no resumo e pare: não insista nem gaste créditos em tentativas repetidas.
Grave o que foi pesquisado com sucesso mesmo que o resto do lote tenha falhado.

## Rotina de cada execução
1. `proximos 10`. Se vier lote vazio: informe "fila concluída" e pare.
2. Para cada NCM, na ordem das etapas: IPI pelo `fontes_oficiais.py tipi`; o resto por documentos oficiais em cache (`baixar`/`buscar`) e por
   `firecrawl_search` só para achar o endereço (domínios oficiais: `gov.br/receitafederal`, `planalto.gov.br`, `confaz.fazenda.gov.br`,
   `sefin.ro.gov.br`, `sefaz.ac.gov.br`, `sefaz.mt.gov.br`). No máximo 3 buscas por NCM e etapa. Fonte lida por inteiro sem o NCM: `sem_dado`;
   fonte ilegível/ferramenta falhou: `adiar` (veja acima).
3. Monte o `lote.json`, rode com `--simular`, leia `avisos`/`divergencias`, corrija e grave.
4. Exporte e confirme o arquivo de dados padrão (seção acima).
5. Resposta final curta: NCMs gravados, quantos `sem_dado`, divergências, e o `situacao` (andamento).

## Fora do escopo
Alíquotas de IBS/CBS (reforma tributária) não entram aqui. Nada disso substitui validação do contador antes de emitir nota.

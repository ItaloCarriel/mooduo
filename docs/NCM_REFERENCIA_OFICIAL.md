# Atualização diária de referências fiscais NCM

## O que já existe

- `mooduo_catalogo/data/ncm.csv`: 10.520 códigos no seed atual, com descrições hierárquicas concatenadas; `fiscal_dados.aplicar_ncms` inclui ausentes sem sobrescrever.
- `fiscal_dados.aplicar_pesquisa` aplica pesquisas do JSONL, preenchendo vazios e usando somente UFs cadastradas.
- `scripts/tributacao_lote.py` pesquisa lotes RO/AC/MT, fundamentação legal, divergências, tentativas, simulação e gravação pelo ORM. A gravação atual usa ambiente administrativo e a primeira empresa; não deve ser acionada automaticamente sem revisar escopo.
- `dados_fiscais` resolve NCM e CEST por UF/regime; `reaplicar_em_produtos` respeita grupo, trava e tributação padrão. O cálculo fiscal considera parâmetros da operação.

## Fonte de nomenclatura, verificada em 27/12/2026

A [Receita Federal](https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/classificacao-fiscal-de-mercadorias/download-ncm-nomenclatura-comum-do-mercosul) aponta para o [JSON público do Classif](https://portalunico.siscomex.gov.br/classif/api/publico/nomenclatura/download/json).
Ele traz somente o catálogo vigente, não uma série histórica nem uma tabela de alíquotas.
A resposta de 27/12/2026, Resolução Gecex nº 948/2026, tinha 15.157 entradas hierárquicas e 10.516 códigos completos. SHA256 observado `fad54bfd1e78ee389dbf9f205e32697c1772243f91ee49dade5c4276d9623305`.
Em relação ao seed, nenhum código novo e quatro ausentes: 36917329, 38119099, 39164090, 73063000. Ausência não é prova do motivo/data de revogação.

### Executar em staging

```bash
python scripts/ncm_referencia.py --saida /pasta-isolada/ncm-referencia
# Na próxima checagem, informar o último manifesto oficial:
python scripts/ncm_referencia.py --saida /pasta-isolada/ncm-referencia --anterior /pasta-isolada/ncm-referencia/classif-AAAA-MM-DD-HASH.json
```

Para reprocessar o JSON oficial salvo, usar `--arquivo` e `--data` da própria referência. O programa confere formato, data, vigência, código, duplicatas, volume e integridade do manifesto anterior. Guarda hash dos bytes recebidos, impressão semântica, ato e vigência de cada folha. Gera candidato atômico e idempotente (não destrutivo) com novos, ausentes para revisão e diferenças oficiais. Não escreve no banco nem no CSV, nem aciona emissão fiscal.

## Tributação: etapas seguintes

1. Consultar diariamente a legislação e tabelas oficiais. Uma regra fiscal é versionada por vigência, UF/município quando aplicável, regime, operação, classificação e fundamento; não é consequência automática apenas do NCM. A operação interna é o cenário de referência, sem substituir a operação interestadual real.
2. Validar as classes e indicadores no [Swagger oficial da Calculadora, ambiente piloto](https://piloto-cbs.tributos.gov.br/servico/calculadora-consumo/api/swagger-ui/index.html). Em 27/12 o OpenAPI foi obtido em `/servico/calculadora-consumo/api/api-docs`; as rotas GET verificadas na versão piloto incluem `/calculadora/dados-abertos/versao`, `/calculadora/dados-abertos/classificacoes-tributarias/cbs-ibs?data=2027-01-01` (170 classes nesse dia) e `/calculadora/dados-abertos/classificacoes-tributarias/ncm-aplicavel?cClassTrib=000001&ncm=01012100&dataOcorrenciaFatoGerador=2027-01-01`. A última confirma aplicabilidade de **uma combinação**, não atribui classificação fiscal ao produto automaticamente.
3. A versão piloto observada era `V0074`, banco em 26/11/2026. A consulta `/calculadora/dados-abertos/aliquota-uniao?data=2027-01-01` retornou 11,2%, divergente da regra comunicada em [24/12/2026](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs/). Não importar essa alíquota piloto como produção. Preferir ato vigente e verificar versão quando a base for atualizada.
4. Preparar lote com sugestões fundamentadas (vigência, hipóteses, cClassTrib/CST, regras PIS/COFINS enquanto vigentes, IBS/CBS/IS quando aplicáveis). Manter valores oficiais separados das exceções específicas, detectar conflito, não sobrescrever override nem reclassificar produto. Validar grupo, regime, empresa, trava, CEST, natureza da operação e destino; sem propagação retroativa de alterações em documentos já autorizados.
5. Antes de ativar a publicação automática, provar teste de PostgreSQL com duas empresas, reexecução, concorrência, rollback e snapshot fiscal por data; manter os avisos de dados ausentes ou conflitantes. Testar NF-e/NFC-e e demais documentos em homologação, sem emitir nota real.

Este recorte é infraestrutura de referência de nomenclaturas e **não** atesta conformidade fiscal, atualização diária dos tributos, implementação das APIs de apuração, nem deploy em produção.

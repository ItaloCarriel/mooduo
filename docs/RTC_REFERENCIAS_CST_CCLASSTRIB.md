# Referências técnicas RTC, CST/cClassTrib e CBS

## Fontes constatadas em 27/12/2026

O [Portal SVRS](https://dfe-portal.svrs.rs.gov.br/Nfe/Documentos) publicou em 23/12/2026 a **IT 2025.002 v1.80** (tabela CST e cClassTrib), e em 24/12/2026 a **IT 2026.002 v2.00** (tabela CBS).
Foram obtidas as duas planilhas públicas pelos botões oficiais de download do portal:

- cClassTrib, SHA256 `e4cbe31a983f60e11dc14f377b0b417a1a3732915029040a75c2a8fe9d27e007`, abas cClass 2026-12-01/CST 2026-09-01 e domínios tpDoacao/tpRBSN: 182 classes, 18 CST, três classes com fim de vigência em 01/01/2026. A planilha inclui descrições específicas, redação/links legais, vigência, reduções CBS e IBS separadas, indicadores por DF-e, monofasia, créditos presumidos, estorno e outros. Não inclui uma classificação pronta de todos os NCMs.
- CBS, SHA256 `f27db0f330cb1aff747b52e49a434a7429dc18b3f650b4c1c401b02b4bbc1765`: 2026: 0,9%; 2027: 10,4% para destaque documental (Resolução Senado nº 61/2026, redução legal de 0,1 ponto percentual). Não confundir alíquota documental com incidência/recolhimento. O [comunicado de 24/12](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs/) exige acompanhar as etapas de transição e o regime; uma alíquota não se aplica indistintamente.
- A [API Conformidade Fácil](https://dfe-portal.svrs.rs.gov.br/Cff/Noticias/2981) `https://cff.svrs.rs.gov.br/api/v1/consultas/classTrib` requer mTLS com certificado ICP-Brasil, JSON e recomenda um GET por dia. Não é a API com credencial Receita Integra e não foi chamada com certificado fictício/real.
- [Calculadora piloto](https://piloto-cbs.tributos.gov.br/servico/calculadora-consumo/api/swagger-ui/index.html): contratos GET `/calculadora/dados-abertos/versao`, `/calculadora/dados-abertos/classificacoes-tributarias/ncm-aplicavel` com cClassTrib, NCM, dataOcorrenciaFatoGerador, e `/calculadora/dados-abertos/aliquota-uniao?data=...`. Consultas públicas reais de 27/12 retornaram versão do banco V0074 (26/11), 18 CST, 170 classes em 01/01/2027 e consulta de alíquota documental de janeiro divergente (11,2%). O mesmo NCM 01012100 foi aceito para classes 000001 e 200001; portanto elegibilidade não escolhe tratamento tributário.

## Como usar em laboratório

```bash
# Na estação de pesquisa (dependência opcional já usada em scripts/fontes_oficiais.py):
python -m pip install openpyxl
python scripts/rtc_referencia.py --saida /staging/rtc
# Ou, para repetir exatamente a leitura de dois arquivos previamente coletados:
python scripts/rtc_referencia.py --classes ./classes.xlsx --cbs ./cbs.xlsx --saida /staging/rtc
```

A leitura valida limites ZIP/bytes, cabeçalhos, códigos, flags, vigências, datas e percentual documental da versão revisada. Uma mudança de versão ou dado divergente deve ser revisada, não aplicada automaticamente. O arquivo de saída é atômico e imutável, com versão, hash da origem e dados normalizados. O uso de arquivo informado é identificado como tal (não é prova da origem). Nenhuma função escreve no ERP.

A função `consultar_piloto` consulta somente um par explícito, sem dados de empresa/produto. `conferir_candidato` exige contexto de referência (NCM, CST, cClassTrib, data, modelo, regime, origem/destino e tipo de venda), compara vigência, documento, resposta exata da elegibilidade e versão/alíquota do piloto. Divergências ou fonte desatualizada falham de forma conservadora; uma resposta positiva continua somente prova de compatibilidade técnica, nunca autorização para aplicar a classificação ao cadastro.

## PIS/COFINS

O [manual EFD-Contribuições](https://sped.rfb.gov.br/estatico/50/EBBAE05B916BD7AC405A6FA579E4733E2E29D1/Manual%20de%20Escritura%C3%A7%C3%A3o%20da%20EFD-Contribui%C3%A7%C3%B5es%20-%20PJ%20do%20Lucro%20Presumido%20-%20PVA%20Vers%C3%A3o%202.04.pdf#page=26) indica tabelas 4.3.10 (incidência monofásica/revenda), 4.3.13 (alíquota zero), 4.3.14 a 16 (isenção, não incidência, suspensão). Acesso aos downloads oficiais SPED testado em 27/12 retornou HTTP 503. Não foi possível verificar formato/faixas/descrições/vigências completas, portanto não há parser nem lote inferido. Uma tabela de natureza da receita da escrituração não é, automaticamente, uma regra fiscal para qualquer produto.

## Ponto de integração (ainda não ativado)

- O catálogo existente resolve `dados_fiscais` a partir de NCM, CEST e UF e chama `ajustar_ao_regime`, que usa as alíquotas versionadas por regime.
- Em `mooduo_fiscal_br/faturamento.py`, `_ibs_cbs_do_produto` usa dados do produto/grupo, com fallback no NCM; as alíquotas IBS dependem do destino.
- Antes de ligar a referência, preparar proposta/registro versionado de regra **por contexto** de venda interna, data de fato gerador, papel do contribuinte, regime (incluindo opção regular IBS/CBS), descrição do produto, CEST/benefício/enquadramento e fundamento legal. Interpretação e aprovação da hipótese continuam necessárias mesmo que a validação técnica seja positiva. Não substituir dados do produto/grupo/trava, nem alterar uma venda interestadual para interna.
- Testar integração PostgreSQL em duas empresas, migração e rollback; manter snapshots de documentos emitidos. O recorte atual não altera resolução, XML ou pagamento.


# RTC — DPS Nacional 1.02 (recorte de laboratório)

Consulta em 02/01/2027. O Portal Nacional confirmou a coexistência de
dois contratos de emissão/compartilhamento. O release de 08/12/2026
introduziu a NT009 (1.02); o leiaute 1.01 permanece em operação durante
a transição. A recomendação de adequação até 01/01/2027 não equivale a
uma data confirmada de desligamento do 1.01.

Fontes oficiais:

- [Releases 1–3 em produção](https://www.gov.br/nfse/pt-br/noticias/releases-1-2-e-3-em-producao).
- [Documentação atual e endpoints por versão](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual).
- [Cronograma e implantações](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/atualizacoes-e-implantacoes).
- [XSD v1.02 (08/12/2026)](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/esquemas-xsd-v1.02-20261208.zip/@@download/file).
  SHA-256 `1674752917cda3f7d7ba318c4550e2dd9a1c5af93009680f24f42616db4529e3`;
  o ZIP integral fornecido pelo Portal (10 XSD) foi preservado byte a byte.
- [Comunicado conjunto RFB/CGIBS sobre a transição](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs):
  janeiro/fevereiro mantêm o regime de testes RTC e os tributos antigos.

## Diferença técnica confirmada no XSD

| Elemento | 1.01 do emissor atual | 1.02 neste recorte |
|---|---|---|
| DPS/@versao | 1.01 | 1.02 |
| infDPS/finNFSe | não montado | obrigatório, regular = 0 |
| infDPS/indDest e dest | não montados | indicador obrigatório; grupo de destinatário distinto |
| infDPS/IBSCBS | não montado | grupo declarado opcional no XSD; CST e cClassTrib em valores/trib |
| conferência XSD | matriz vigente | pacote 1.02 explicitamente fixado |

A documentação de produção lista o Swagger da Sefin 1.02 em
`https://sefin.nfse.gov.br/v2/docs/index`, distinto do 1.01. Não
substituímos URLs, matriz, assinatura, roteamento, persistência, API,
parser de retorno, cancelamento ou emissão do ERP.

## Contrato isolado

`nfse_nacional.builder_v102.montar(dps, ind_dest=..., destinatario=...,
rtc=...)` monta e valida a DPS **não assinada**, usando os campos
compatíveis do builder 1.01 e os novos campos na ordem do XSD real.
Aceita apenas ambiente 2, prestação nacional ordinária pelo prestador,
emissão com fuso e competência explícitas, tomador identificado, não
os novos fatos geradores 99.xx.

O indicador de destinatário e a presença do grupo IBS/CBS são decisões
explícitas; informações contraditórias são recusadas. Para o teste
ordinário, somente o par 000/000001 é admitido, fornecido pelo chamador;
cIndOp e indFinal também devem ser informados. Não há seleção automática
por NBS, município ou código de serviço. O exemplo sem grupo RTC está
limitado a cenários sintéticos de MEI/Simples integral; não é uma decisão
sobre a obrigatoriedade fiscal de uma empresa nem sobre sua opção de RTC.

O ZIP integral foi colocado em `emissor/xsd/nfse_nacional/SNNFSe_1.02.zip`
e verificado por SHA-256 antes da compilação. Somente as quatro
dependências da DPS são extraídas para diretório temporário,
com nomes fixos; XMLSchema é compilado sem rede. Pacote ausente ou
adulterado bloqueia a montagem. Não há integração com qualquer emissor.

## Testes e limites

Cenários sintéticos conferem ordem, indicador/destinatário, grupo
declarado, recusa de campos incompatíveis, pacote adulterado, XSD
real, assinatura local com certificado descartável e regressão da
emissão simulada 1.01. Um XML válido no XSD não prova validação de
regras de negócio, classificação, autorização da Sefin ou tributos
devidos. O campo cIndOp passa pela sintaxe, não pela tabela semântica.

Ainda faltam os grupos especiais (reduções, créditos, diferimento, bens,
imóveis, condomínios, novas operações e ajustes), PIS/COFINS federal,
regras tributárias por regime/data, tabelas NBS/cIndOp/cClassTrib
revalidadas, mapeamento dos dados reais autorizado, retorno NFSe
1.02/cancelamento e idempotência cruzada. Emitir com versões paralelas
exigirá política de vigência e corte explicitamente confirmada,
roteamento/assinatura próprios, validação de retorno e prova em ambiente
restrito sem duplicar Id de DPS. Não habilitar novos endpoints no ERP
nem transmitir ou contabilizar este exemplo.

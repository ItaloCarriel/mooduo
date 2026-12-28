# RTC — valores finais de NF-e/NFC-e, recorte de laboratório

## Fontes revisadas em 28/12/2026

[Portal SVRS NF-e](https://dfe-portal.svrs.rs.gov.br/Nfe/Documentos),
download público de `NT_2026.012_Preco_de_Gondola_vFinal.pdf`, versão 1.00,
24/12/2026 no SVRS, SHA256
`83b4270a7ae82beead97a007e74f691dcb236a9ae9b8461cf79d135fed48ae98`.
O [portal nacional](https://www.nfe.fazenda.gov.br/portal/listaConteudo.aspx?tipoConteudo=04BIflQt1aY%3D)
lista a mesma NT em 23/12/2026. A referência deste recorte é a cópia
integral baixada do SVRS (12 páginas).

| Etapa NT 2026.012 | Homologação | Produção |
| --- | --- | --- |
| Novos campos e consistência | 25/01/2027 | 15/03/2027 |
| Obrigatoriedade | 15/03/2027 | 05/04/2027 |

A transição da incidência tributária e o cronograma de validações do
autorizador são fatos distintos. O calendário da tabela não autoriza
emitir campos novos antes de o pacote XSD e a UF autorizadora suportarem.

## Escopo implementado (sem conectar ao emissor)

- Valida valores finais explicitamente fornecidos para documento de modelo
  55 ou 65: grupo unitário/total do produto e pares líquido/final de
  desconto, frete, seguro e outras despesas.
- Aplica as duas fases do cronograma, em data local de autorização.
  Antes dos campos, não exige nada e aponta incompatibilidade local se
  um candidato tentar informá-los; durante a fase opcional verifica
  consistência se informados; na obrigatória exige o grupo do produto e
  os valores finais das despesas/desconto com valor bruto positivo.
- Compara valor unitário final × quantidade com tolerância de centavo
  somente na finalidade normal, valor final não menor que bruto,
  líquido não maior que bruto e os nove totais W01b–W01j (soma exata
  dos campos presentes, zero explícito não é ausência).
- Mantém as chaves e valores de origem sem mutação. As referências
  1369–1405 nas pendências são códigos da NT, não rejeições recebidas
  da SEFAZ. Grupo incompleto/domínio inválido é uma validação local.

## Fronteiras para próxima etapa

O XML do produto deve continuar distinguindo preço líquido (NT 2026.008),
preço bruto e preço final. A distribuição de IBS/CBS/IS por componente
precisa de cálculo documentado e validado; não somar indiscriminadamente
tributos destacados, não incorporar nos campos brutos nem mudar vItem.
O preço comercial previamente anunciado (inclusive desconto integral)
não pode receber os mesmos tributos duas vezes. Preservar o tratamento
da operação original nas devoluções/recusas; IS específico e monofásicos
por quantidade são atribuídos ao produto; retenção anterior não constitui
novo valor. O CRT 1 sem opção regular não acrescenta novamente tributos do
DAS; CRT 2 sem opção regular só IBS regular, quando devido; CRT 3 e opções
regulares têm tratamento próprio. O MEI não preenche IBSCBS. Não há
cálculo por regime neste recorte.

No main 4fafe12, `emissor/nfe/builder.py` totaliza vNF e IBSCBSTot,
mas não contém vItem/vNFTot ou vProdFinal. `faturamento._montar` calcula
IBS/CBS via cadastro e monta a forma de pagamento pelo valor comercial
líquido existente; apenas CRT 3 gera o grupo. Isso não prova que as
novas totalizações/documentos ou a cobrança pós-março estejam corretas.
É necessário adaptar a matriz aos schemas oficiais, calcular os valores
a partir do contexto fiscal real e criar testes de XML, pagamentos,
devoluções e PDV antes da publicação. Nenhuma emissão, alteração de preço
ou ajuste de cliente é executada por este módulo.

## Outras constatações oficiais da revisão diária

- NT 2025.002 v1.62 (23/12 SVRS, 24/12 portal nacional): SHA256
  `31e2a73c09055732d8c7098539be674485badbe7d3d324670a52ff777b5fbc4e`.
  Alterações imediatas B25-80, UB18-10, UB37-10, UB56-20, UB95a-20 e
  UB100-10. A p. 7 confirma que até 28/02 a produção aceita os
  percentuais 2026 e 2027 no destaque em teste: IBS UF 0,1 ou 0,05%;
  IBS municipal 0 ou 0,05%; CBS 0,9 ou 10,4%. Não incorporar IBS/CBS
  experimentais ao valor cobrado do adquirente. Isso não é autorização
  para substituir regras de exceção ou combinar alíquotas arbitrariamente.
  Revisar a aplicação destas regras no emissor, especialmente depois de
  março, em complemento ao #435.
- NT 2026.011 v1.01, SHA256
  `c4c43c3cb3cc48a4ad556b455f223a27c9b2cd5e661e2547e593acf222c084da`:
  ajustes imediatos 2P21-70/P23-10; a tabela da p. 4 conserva etapas de
  novos eventos em 11/01 (teste) e 18/01 (produção), e 08/03 e 05/04
  para o segundo grupo. Não transmitir eventos nesta revisão.
- NCM Classif de 28/12 (Res. Gecex 948/2026): 10.516 folhas / 4.641 nós,
  hash bruto `9161ab89f2abee4dee6eae8ae7057027131fdae2f5e2cb91f6c534a093926f3a`,
  mesmo hash semântico `3486220d25f9c2243b28251ae0b9acb7a6e2402425f8adfcdf09d3658dbfba44`
  do dia anterior: nenhuma folha nova, ausente ou alterada. Quatro
  diferenças anteriormente assinaladas frente ao seed continuam em revisão,
  nunca automaticamente removidas.
- Planilhas oficiais CST/cClassTrib e alíquota CBS foram novamente
  baixadas: hashes idênticos ao levantamento de 27/12 (#441).
- A [Resolução CGSN 199/2026](https://www.in.gov.br/en/web/dou/-/resolucao-cgsn-n-199-de-18-de-dezembro-de-2026-752249777)
  publicada anteriormente, altera dispositivos e partilhas do Simples
  com previsão de efeitos em 01/01/2027. Verificar interação com o acordo
  de prorrogação antes de aplicar alíquotas/partilhas. Nenhum PGDAS-D
  calculado ou alterado aqui.
- Portal SPED: rota pública [Tabelas do Sistema](https://www.sped.fazenda.gov.br/spedtabelas/AppConsulta/publico/aspx/ConsultaTabelasExternas.aspx?CodSistema=SpedPisCofins)
  responde, mas conteúdo integral das tabelas de operações com contribuição
  ainda não foi confirmado. Não inferir CST de PIS/Cofins pelo NCM.

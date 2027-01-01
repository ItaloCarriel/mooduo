# Calculadora RTC oficial — comparação laboratorial (regime regular)

Este recorte é independente da emissão, escrituração, apuração assistida, classificação
em lotes e pagamentos. Não altera nenhuma alíquota, cadastro, nota, lançamento ou
comportamento do Mooduo. Não é uma API pública do ERP. O cliente fica desabilitado
sem habilitação explícita e foi concebido somente para cenários sintéticos.

## Fonte e versões auditadas em 27/12/2026

- [Publicação oficial RFB/Cotec 342/2026](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/novembro/receita-federal-publica-primeiro-codigo-fonte-aberto-no-github-e-amplia-transparencia-da-reforma-tributaria/).
- [Regime regular 1.7.3, fonte fixada](https://github.com/ReceitaFederal/calculadora-rtc-regime-regular/tree/0d4b073da96db8d015e50736d1552bbc7623224e),
  migração da base V0074 (26/11/2026).
- [Exemplos no mesmo commit](https://github.com/ReceitaFederal/calculadora-rtc-regime-regular/blob/0d4b073da96db8d015e50736d1552bbc7623224e/docs/exemplos.md).
  Contrato confrontado com OperacaoInput, ItemOperacaoInput, AliquotasNominaisInput,
  ObservabilidadeController, ObservabilidadeService, DadosAbertosController,
  VersaoOutput e VersaoAplicacaoService do mesmo commit.
- [Simples Nacional 1.0.2, fonte identificada](https://github.com/ReceitaFederal/calculadora-rtc-simples-nacional/tree/a926d5a76095ac0295a6612a9a54db7ffead2396).
  É outro motor, não se usa automaticamente o regular para o Simples. Os exemplos
  desse commit repetem o regime regular; o contrato de entrada/saída do Simples
  precisa ser auditado separadamente antes de implementar.

A RFB disponibiliza execução local, com Java 25, Maven e SQLite embarcado
somente leitura no perfil offline. O simulador web não é serviço de cálculo em
produção. Não mandar dados de clientes para URLs do simulador online. A versão
declarada pelo serviço e o hash da fonte revisada não atestam o binário instalado;
a validação independente do artefato/JAR, banco e respectivas somas é exigida
antes de qualquer utilização operacional. Não foi iniciado Java, Docker, VPS
ou serviço remoto neste recorte.

## Importante: transição de janeiro/fevereiro de 2027

A revisão 1.7.3 é anterior ao [comunicado conjunto de 24/12/2026](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs/).
Mesmo para janeiro e fevereiro, o motor aceita alíquotas nominais nos itens e
classifica a resposta de 2027 como simulação, não como tributação devida.
O exemplo de base unificada da própria revisão ignora PIS/COFINS por ano em
2027; isso não representa a transição anunciada. Não foi conectado esse endpoint.
Não usar a alíquota ilustrativa dos exemplos nem presumir que a tabela incorporada
está vigente após o comunicado. Não derivar classificação, base ou alíquota
apenas do NCM nem impor venda interna a uma operação interestadual.

O adaptador exige base e alíquotas explícitas, vindas do cenário sintético.
Não calcula base, não escolhe regimes e não configura a tributação do produto.
Rejeita campos nominais antes de 2027; exige todos os três percentuais depois.
As respostas de janeiro/fevereiro permanecem sinalizadas para revisão.
IS, monofasia e regimes especiais, NFS-e, CT-e, MDF-e e Simples precisam de
casos próprios. Este primeiro recorte só envia mercadorias de NF-e/NFC-e com
grupo básico IBS/CBS; se o motor exigir grupos adicionais, o item não é tratado
como calculado. Não interpretar erro do motor desatualizado como decisão fiscal.

## Integração e segurança

O cliente `mooduo.integrations.calculadora_rtc_lab` faz somente:

1. GET `http://127.0.0.1:8080/api/calculadora/dados-abertos/versao`: confirma o
   build exato informado pelo operador, V0074, data 26/11 e perfil offline.
2. POST `/api/calculadora/observabilidade/regime-geral`: dados sintéticos e sem
   identificadores reais; a operação recebe um identificador aleatório. Decimal
   é serializado como número JSON sem passagem por float.
3. Confirma cabeçalhos de versão da resposta e consulta novamente a versão.
   Os estados de todos os itens devem corresponder exatamente às entradas.
   Respostas HTTP 200 com erro por item não se tornam resultados completos.
   Não autoriza totais parciais. A memória retornada fica no JSON imutável
   da evidência, juntamente com digests SHA256 da entrada/retorno e versão.
   Não há persistência automática, nem log de entradas/retornos.
   Não há função que converta a evidência em valor a recolher, XML ou fatura.

O endereço é numérico loopback e sem URL fornecida pelo usuário. Apenas a porta
local pode ser escolhida. Não segue redirecionamentos, ignora proxies de
ambiente, limita tempo, tamanho de resposta e número de itens. Rejeita JSON
ambíguo, metadados diferentes e respostas malformadas. Configuração em
`offline` deve também ser aplicada no executor: rede isolada, sem egress,
serviço não publicado, JAR e DB verificados por digest, sem credenciais reais.
A verificação da versão por HTTP não substitui o controle de artefatos.

## Validação antes de evolução

Os testes locais usam `httpx.MockTransport` e dados fictícios. Validam o
contrato, erros e simulações, não a implementação Java nem as regras fiscais
vigentes. Próximo passo: laboratório com a versão oficial atualizada,
compilação/artefatos verificáveis, execução sem rede, dataset versionado e
comparação item a item com o cálculo existente do Mooduo. Publicação,
integração automática ao cadastro/venda, alterações de layout, apuração
assistida, split payment e pagamento real continuam fora deste PR.


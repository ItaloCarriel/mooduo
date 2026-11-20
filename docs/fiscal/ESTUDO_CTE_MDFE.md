# Estudo: CT-e e MDF-e no Mooduo

Estado: **estudo, nada implementado.** Base: os XSD oficiais já instalados (`PL_CTe_400` com NT 2026.005 e `PL_MDFe_300b` com
NT 2025.001) e o que o Mooduo já tem (núcleo do emissor, recebimento de CT-e, entregas, cadastro de parceiros). Pontos de
**regra legal** estão marcados *(confirmar)*: dependem do MOC/Ajuste SINIEF e do contador, não do XSD.

## 1. A pergunta que decide tudo: o que a empresa faz com o transporte?

A NF-e/NFC-e/NFS-e nascem da **fatura de venda**. CT-e e MDF-e não nascem de uma venda; nascem de um **serviço de transporte**
e de uma **viagem**. Quem precisa de quê:

| Situação da empresa | CT-e | MDF-e |
|---|---|---|
| Vende mercadoria e **contrata** transportadora | não emite; **recebe** o CT-e do transportador (o `mooduo_dfe` já baixa "CT-e tomados") | não emite |
| Vende e entrega com **frota própria** (carga própria) | não emite (o frete próprio vai na NF-e: `transp`) | *(confirmar)* pode ser obrigatório em viagem interestadual com carga própria |
| É **transportadora** (presta frete a terceiros) | emite CT-e (modelo 57; OS se for serviço a pessoa/CT-e OS; GTVe para valores) | emite MDF-e por viagem |
| Os dois (vende e também cobra frete de outros) | os dois | os dois |

No Odoo da empresa existem modelos de CT-e e de controle de frete; antes de modelar é preciso saber se eles registram CT-e
**emitidos** pela empresa ou apenas os **recebidos**. Isso muda o escopo de "grande" para "pequeno".

## 2. CT-e 4.00 (o que o XSD exige)

* **Tipos** no pacote: CT-e (57), **CT-e OS**, **CT-e Simplificado**, **GTVe**. Cada um tem seu XSD de entrada e seu `proc*`.
* **Modais** (um grupo por modal dentro do CT-e): rodoviário, rodoviário OS, aéreo, aquaviário, ferroviário, dutoviário e
  multimodal. Para quem entrega por estrada, o realista é **rodoviário**.
* **Blocos obrigatórios do CT-e**: `ide` (CFOP, natureza, modelo, série, número, tipo de CT-e e de serviço, município de envio,
  modal, **tomador**, indicador de IE do tomador, datas de saída/chegada), `emit`, `rem` (remetente), `dest`, valores da
  prestação (`vPrest` e componentes), impostos (`imp`: ICMS, **IBS/CBS**), informações da carga, documentos transportados
  (chaves das NF-e) e o modal. A **Reforma Tributária** (NT 2025.001, 2026.004, 2026.005) já está no leiaute (IBS/CBS, vTotDFe,
  vínculo de pagamento do split, Simples Nacional).
* **Eventos** do pacote: cancelamento, **CC-e**, comprovante de entrega (e seu cancelamento), insucesso de entrega (e
  cancelamento), prestação em desacordo (e cancelamento), EPEC (a NT 2026.004 impede novas), registro multimodal, GTV,
  apropriação de crédito presumido, vínculo de pagamento (e cancelamento), tributação do Simples Nacional (e cancelamento).
* **Transporte/assinatura**: SOAP 1.2 com `cteDadosMsg`; a assinatura e a URL de cada UF estão como "a conferir" na matriz e em
  `autorizadores.yaml` (a tabela `uf_autorizador` ainda não tem `cte`/`mdfe`).

## 3. MDF-e 3.00b (o que o XSD exige)

* **Blocos obrigatórios**: `ide` (UF de início e fim, modal, tipo de emitente, **municípios de carregamento** 1..50), `emit`,
  `infModal` (rodoviário: veículo de tração e reboques, condutores, RNTRC, CIOT, vale-pedágio, contratantes, pagamento do
  frete), `infDoc` (**municípios de descarga** 1..1000, cada um com as chaves de NF-e/CT-e transportados), `seg` (seguro),
  `tot` (valor e peso da carga), lacres, autorizados a baixar o XML.
* **Eventos**: encerramento, cancelamento, **inclusão de DF-e**, **inclusão de condutor**, pagamento da operação,
  alteração do pagamento e confirmação do serviço de transporte. A NT 2026.001 trata da obrigatoriedade do **CIOT**
  *(confirmar a regra e a data de vigência)*.
* O MDF-e **agrupa documentos já autorizados**: precisa de NF-e/CT-e com chave de acesso. Não pode nascer de uma fatura isolada.

## 4. Como encaixar no Mooduo sem quebrar a regra "toda emissão é por fatura"

* **CT-e**: faz sentido nascer de uma **fatura de cliente de frete** (linhas de serviço de transporte, como a NFS-e nasce das linhas
  de serviço). A fatura traz tomador, valores e a forma de cobrança; faltam os dados de transporte (remetente, destinatário, carga,
  documentos transportados, modal, veículo). Esses dados ficam numa **ficha de frete** ligada à fatura (nova tela no Fiscal).
* **MDF-e**: **não** nasce de fatura. Nasce de uma **viagem** (nova tela): escolhe veículo, condutor e as NF-e/CT-e
  autorizadas que seguem nele (as "Entregas" do Mooduo, `ped.carrinho`, são o ponto de partida natural para listar o que sai).
  O encerramento da viagem é um evento do MDF-e.
* Reaproveita tudo do emissor: assinatura, validador XSD, SOAP/mTLS, roteamento, matriz de versões, persistência
  (`fiscal.emitido` já comporta `cte` e `mdfe`), ficha, histórico e a habilitação por empresa (já existem `fiscal_emite_cte` e
  `fiscal_emite_mdfe`).
* Leitura/ficha do CT-e: a leitura de CT-e já existe em `mooduo_dfe.leitura` (para os recebidos) e serve para a ficha dos emitidos.

## 5. Cadastros que faltam (não existem hoje)

* **Veículos de frota** (placa, UF, RENAVAM, tara, capacidade, tipo de rodado e de carroceria, RNTRC). O módulo de serviços tem
  veículos de **clientes** (para ordens de serviço), não frota própria.
* **Condutores** (CPF, nome) e **proprietário do veículo** (quando de terceiro, com RNTRC).
* **Seguro de carga** (seguradora, apólice, averbação), **CIOT**, **vale-pedágio**, contratante do frete.
* **RNTRC do emitente** e município/UF de base. O parceiro já tem o papel "Transportadora".

## 6. Fases propostas (cada uma com testes contra o XSD oficial e commit)

| Fase | Entrega | Depende de |
|---|---|---|
| A | **CT-e recebido na ficha e no estoque**: vincular o CT-e tomado à entrada (frete na NF-e de compra) | nada novo; só se for o caso (seção 1) |
| B | Cadastros de frota, condutores e seguro | decisão da seção 1 |
| C | **CT-e rodoviário** (builder, validação, envio, eventos cancelamento/CC-e/comprovante de entrega, IBS/CBS) pela fatura de frete | URLs/assinatura do CT-e conferidas; certificado de teste |
| D | **MDF-e rodoviário** pela viagem (builder, envio, encerramento, cancelamento, inclusão de DF-e/condutor, CIOT) | fase B; NF-e/CT-e autorizados |
| E | DACTE/DAMDFE (impressão) | `brazilfiscalreport` já gera DACTE; DAMDFE a confirmar |
| F | Outros modais (aéreo, aquaviário, ferroviário), CT-e OS, GTVe, contingência (SVC/offline do MDF-e) | demanda real |

Risco principal: **regra de obrigatoriedade e de autorizador por UF** (Rondônia) para CT-e/MDF-e precisa ser conferida na relação
oficial de webservices e com o contador; sem isso a emissão de produção continua bloqueada (como na NF-e).

## 7. Decisões que preciso do responsável antes de começar

1. A empresa **presta frete a terceiros** (emite CT-e) ou só **contrata/entrega carga própria**?
2. Há **frota própria** fazendo **viagens interestaduais**? (define se o MDF-e é obrigatório para vocês)
3. Qual **modal** (só rodoviário?) e há **CIOT/vale-pedágio** (transportador autônomo)?
4. O **controle de frete/CT-e do Odoo** registra CT-e emitidos por vocês ou recebidos? Deve ser migrado para o Mooduo?
5. Confirmar com o **contador**: obrigatoriedade de MDF-e para carga própria e as datas da NT 2026.001 (CIOT).

# Frete no Mooduo: o que o mercado faz e o que implementamos

Complementa [ESTUDO_CTE_MDFE.md](ESTUDO_CTE_MDFE.md). Fontes consultadas em 20/11/2026: documentação do TMS Senior
(Vale-Pedágio no MDF-e), blog técnico da EGS Sistemas (checklist antes do MDF-e), Mobiis (como CT-e e MDF-e se conectam),
FAQ da ANTT sobre o CIOT e o Portal do MDF-e (SVRS). Só ideias de organização e regras públicas: nenhum código nem
leiaute de terceiros; o XML sai dos XSD oficiais.

## 1. O que os sistemas de transporte fazem de comum

| Prática de mercado | O que vimos | No Mooduo |
|---|---|---|
| **Um registro de operação** concentra tudo (contrato de transporte na EGS; manifesto/romaneio + CTRB/RPA na Senior) e dele saem CIOT, CT-e e MDF-e | O dado nasce uma vez e alimenta os documentos; a Mobiis aponta a divergência entre planejado e declarado como o maior risco | **Viagem** (`frete.viagem`): rota, veículos, condutores, documentos, CIOT, pedágio, pagamento e seguro. O MDF-e sai dela |
| **Ordem da operação**: CIOT → NF-e → CT-e → MDF-e | CIOT gerado ANTES; sem ele o MDF-e do prestador é rejeitado | A emissão **recusa** viagem de prestador sem CIOT (a menos da dispensa do art. 29 da Portaria SUROC 6/2026) |
| **Parâmetros que travam o erro antes da SEFAZ** ("CIOT obrigatório", "Vale-pedágio obrigatório", conferência das parcelas) | EGS valida parcelas e CIOT antes de transmitir | `montar_mdfe` junta num só aviso o que falta (RNTRC, CIOT, fornecedora do vale, PIX, vencimento...) |
| **Documentos transportados vêm dos já emitidos** (importar NF-e/CT-e) | O MDF-e é montado a partir dos CT-e/NF-e selecionados | Linha da viagem aponta a NF-e/CT-e **autorizado**; chave, valor, peso e município de descarga são lidos do XML |
| **Cadastros de frota**: veículo, reboque, proprietário/terceiro, eixos, condutor | Eixos definem a categoria do pedágio; veículo de terceiro leva RNTRC do proprietário | `frete.veiculo` e `frete.condutor` |
| **Vale-pedágio independe do CIOT** e é antecipado (Lei 10.209/2001) | Senior gera o grupo `valePed` sempre que houver vale informado | Grupo gerado sempre que houver valor de vale na viagem |
| **Encerramento do MDF-e** puxa o do CIOT em sistemas integrados | EGS: "Encerramento CIOT" | MDF-e: encerra pela tela. O CIOT fica **fora** (ver 3) |
| **Frete recebido e enviado juntos** | TMS de embarcador e de transportadora compartilham a base | App **Frete**: viagens (enviado) + atalho para CT-e tomados (recebido, em Notas recebidas) |

## 2. Regras que mudam o desenho (públicas, conferir com o contador)

* **CIOT**: obrigatório no MDF-e rodoviário do prestador de serviço, por conta de terceiros e remunerado (Ajuste SINIEF
  3/2026; NT 2026.001). A SEFAZ rejeita com **684** a partir de **23/11/2026**. Carga própria, sem frete cobrado, fica fora.
  A obrigação do CIOT nasce da **operação**, não do documento (ANTT, FAQ 6.18/6.19/13.9).
* **Quem gera o CIOT**: instituição de pagamento (contratou autônomo/TAC) ou integração direta com a ANTT (transportadora
  com mais de 3 veículos na própria frota).
* **MDF-e agrupa documentos já autorizados** (NF-e ou CT-e). Carga própria também emite quando houver NF-e em viagem
  interestadual (confirmar o alcance com o contador).
* **Prazos**: MDF-e cancelável em até 24 h e sem documento em circulação; CIOT cancelável até 24 h antes do início e
  encerrado em até 5 dias da data prevista.

## 3. O que está feito e o que falta

Feito (testes contra os XSD oficiais `PL_MDFe_300b`, SEFAZ simulada):

* **MDF-e 3.00 rodoviário** completo no emissor (`emissor/mdfe/`): chave de acesso, QR Code, assinatura, validação no XSD,
  envio síncrono com idempotência (539 → consulta), rejeição registrada, eventos **cancelamento (110111), encerramento
  (110112) e inclusão de condutor (110114)**, CIOT (vários), vale-pedágio, contratante, pagamento do frete (à vista/a
  prazo, PIX/banco), seguro, reboques, proprietário de terceiro.
* **URLs oficiais do MDF-e** (SVRS, Ambiente Nacional, todas as UFs) conferidas no portal em 20/11/2026.
* **Módulo Frete** (`mooduo_frete`): frota, condutores, viagens, emissão/encerramento/cancelamento, ficha no Fiscal.

Falta / a conferir (nada disso foi inventado; está sinalizado no código):

1. **WSDL do MDF-e** responde 403 sem certificado. Nome da mensagem (`mdfeDadosMsg`), namespace e se o envio síncrono vai
   em GZip+Base64 estão em constantes em `emissor/mdfe/transmitter.py`. **Validar na primeira homologação real.**
2. **CIOT**: o Mooduo **registra** o código gerado (instituição de pagamento ou ANTT); a **geração** pela API da ANTT /
   instituição é integração à parte (exige credenciais).
3. **CT-e** (frete a terceiros): fase seguinte; o MDF-e já aceita CT-e transportado.
4. Inclusão de DF-e (110115), pagamento da operação, MDF-e de contingência, DAMDFE (impressão), outros modais.
5. Vigência do pacote de CT-e/MDF-e com a Reforma Tributária (informada: 03/08/2026) a conferir na NT.

## 4. CIOT pela API da ANTT (feito em 20/11/2026)

Fonte oficial: *Documento de Contrato de Serviço do PEF, versão Piso Mínimo de Frete 1.2* (gov.br/antt, "CIOT para todos").

* REST/JSON com TLS e **autenticação mútua** (certificado A1/A3 com CNPJ). Hosts: produção
  `https://appservices.antt.gov.br/pefServices/api/{servico}`, homologação `https://appservices-hml.antt.gov.br/pefServices/api/{servico}`
  (homologação não gera CIOT válido). Sucesso: `Codigo` 110 (inserido) ou 111 (consulta).
* Serviços implementados (`mooduo_frete/ciot.py`): ConsultarSituacaoTransportador, ConsultarFrotaTransportador,
  DeclaracaoOperacaoTransporte (carga lotação), CancelamentoOperacaoTransporte, EncerramentoOperacaoTransporte e
  ConsultarCIOTGerado. Botões **Declarar CIOT** e **Encerrar CIOT** na viagem.
* **Só a transportadora que ela mesma transporta** usa a API direta (veículo na frota dela no RNTRC; o Mooduo confere com
  ConsultarFrota antes). Contratação de autônomo/TAC ou subcontratação: **instituição de pagamento**; o código vai à mão.
* O CIOT no MDF-e é o `IdOperacaoTransporte` de 12 números; o código verificador (4) forma o CIOT completo de 16 usado
  em cancelar/encerrar.

**Identificador (12 números):** o GeradorCIOT oficial (DLL .NET) não calcula nada: ele chama um serviço da ANTT. Lido do IL da DLL,
sem executá-la: `POST <base>/token` com o cabeçalho `chave` devolve `{"token"}`; `POST <base>/gerar` com `Authorization: Bearer`
e corpo `{"cpfCnpj"}` devolve `dados.ciot`. O Mooduo reproduz isso (`GeradorCiot`, botão **Gerar CIOT**). A chave de API
**não está no código**: fica em Configurações › Frete › CIOT, por empresa. O serviço só existe em produção (não há homologação do
gerador): gerar é ação real e a tela pede confirmação. A DLL desliga a verificação do certificado do servidor; o Mooduo não.

**A conferir na homologação:** unidade de `PesoCarga` (enviado em kg), nome do campo de peso no encerramento (a tabela e o
exemplo JSON divergem), tabela de `CodigoNaturezaCarga`, carga fracionada e TAC-agregado (só lotação foi feita) e CIOT em
contingência.

## 5. Preenchimento automático nos formulários

Ao escolher um campo, o formulário preenche o que for óbvio, **só em campo vazio** (`static/frete.js` + `sugestoes()` no servidor):
cidade de carregamento → UF de início; tipo "prestador" → tipo de transportador ETC; veículo de terceiro → proprietário como
contratado e RNTRC; remetente e destinatário da ficha de CT-e → CFOP 5353 (mesma UF) ou 6353 (outra UF).

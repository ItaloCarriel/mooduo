# Receita Integra: Apuração Assistida CBS — primeiro recorte de integração

Data da conferência: 27/12/2026. Código isolado em `mooduo/integrations/apuracao_cbs.py`.
**Não está ligado à aplicação, não cria contas a pagar e não movimenta tributos.**
Nenhuma credencial real, inscrição de cliente ou chamada externa foi utilizada.

## Contrato oficial conferido

- [Documentação da Apuração CBS](https://docs.receitafederal.gov.br/apuracao-cbs/):
  [guia assíncrono v1.2](https://docs.receitafederal.gov.br/apuracao-cbs/guiaapiassincrona.html);
  [débitos](https://docs.receitafederal.gov.br/apuracao-cbs/debito.html),
  [créditos](https://docs.receitafederal.gov.br/apuracao-cbs/credito.html),
  [pagamentos](https://docs.receitafederal.gov.br/apuracao-cbs/pagamentos.html) e
  [recolhimentos](https://docs.receitafederal.gov.br/apuracao-cbs/recolhimentos.html) v1.5;
  [situação](https://docs.receitafederal.gov.br/apuracao-cbs/situacao-solicitacao.html) v1.4,
  [link de retorno](https://docs.receitafederal.gov.br/apuracao-cbs/download.html) v1.1.
  Versões de 11/12/2026.
- [Receita Integra — autenticação](https://docs-integrarfb.estaleiro.serpro.gov.br/autenticacao/):
  OAuth2 Client Credentials. O acesso temporário dura uma hora; a credencial
  autorizada no portal possui Client ID e Client Secret. O token temporário
  não deve ser salvo como credencial permanente.
- [RFB — liberação das APIs de 11/12 (atualizada 14/12)](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/liberadas-novas-apis-para-apuracao-de-cbs).
- [Comunicado RFB/CGIBS de 24/12](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs/):
  piloto segue aberto com parada momentânea na virada do ano; ambiente Beta volta em 04/01/2027.
  Testar PCONT e RAD não equivale a pagar tributo real.

A base de rede é `https://api.receitafederal.gov.br`. OAuth em `POST /token`.
Rotas de consulta com prefixo `/prr-apuracao-cbs/v2` (produção restrita, padrão do
cliente) ou `/apuracao-cbs/v2` (produção explicitamente selecionada, **não ativada**).
Não deduzir acesso a um ambiente a partir do acesso a outro.

| Operação | Método e caminho após prefixo |
|---|---|
| Débitos | POST /debitos/{cnpj-base} |
| Créditos | POST /creditos/{cnpj-base} |
| Pagamentos já realizados | POST /pagamentos/{cnpj-base} |
| Recolhimentos RAD realizados | POST /recolhimentos/{cnpj-base} |
| Status | GET /situacao/{tiquete} |
| Link temporário | GET /download/{tiquete} |

As quatro consultas usam CNPJ base de oito dígitos e credencial da matriz ou
representação autorizada; sem webhook, usam corpo com `urlRetorno` vazio.
A abertura retorna HTTP 201 com tíquete e estimativa; o status é consultável
em GET. O arquivo JSON só é buscado após conclusão, com URL temporária
obtida pelo endpoint específico, sem transmitir token OAuth ao armazenamento.

O retorno é **incremental**, não saldo integral de todo histórico. Havendo consulta
concluída nos últimos três meses, a janela é limitada pelas alterações dos
últimos oito dias; sem consulta nesse intervalo, inicia no mês corrente.
Uma lacuna não deve ser preenchida inferindo dados nem sobrescrevendo apurações
anteriores com lista vazia. A cota é de quatro aberturas por API/credencial/dia
e reinicia à meia-noite. Há limite de quatro horas para processar e 48h para
recuperar o arquivo. A futura fila deve persistir intenções e acompanhar o
relógio oficial, sem abrir outra consulta após timeout ambíguo.

## O que o cliente faz

- Vincula credencial e consulta ao UUID interno da empresa, CNPJ base, ambiente,
  identificador da credencial e inscrição do titular/procurador. Autorização real
  e guarda persistente de solicitações deverão ser fornecidas pela camada de serviço.
- Aceita apenas as operações acima; não há método de emissão de DARF ou pagamento.
- Solicita o token com credencial resolvida pelo servidor e o mantém só em memória,
  sem imprimir o token ou os segredos. Renova antes de expirar e não repete abertura
  automaticamente após 401, 429, timeout ou outros erros.
- Exige uma reserva durável por meio da interface ControleConsultasCBS, antes de
  efetuar o POST, e só consulta IDs internos obtidos de seu repositório.
- Rejeita redirecionamento e URLs de download fora da lista autorizada de hosts
  exatos. A documentação não fornece o host definitivo do objeto de retorno:
  não há host real pré-configurado. A operação falha até essa lista ser
  confirmada de fonte oficial/ambiente restrito. Não aceitar URLs/hosts vindos da
  tela de usuário. Transporte TLS verificado, sem proxy indevido, regras de saída
  e logs de depuração de rede desativados são requisitos de implantação. O cliente
  usa transporte explícito sem o logger de requisições do HTTPX.
- Limita tamanho, rejeita JSON inválido/ambíguo, exige que o arquivo esteja ligado
  ao tíquete, ao CNPJ base e ao consumidor esperado, retorna decimais sem float.
  Isso ainda não equivale à validação integral dos schemas oficiais de dados.

## Pendências para operar (sem atalhos)

1. Settings secret nativo e serviço com ACL/RLS; vínculo por matriz,
   ambiente e procurador. Credenciais criptografadas, sem sync central/MCP/export,
   não registrar corpos de autenticação ou URLs assinadas. Nenhum segredo na tela,
   logs, DB de cliente errado ou fixture. Mostrar estado de autorização/revogação.
2. Implementar armazenamento/auditoria do contrato ControleConsultasCBS: reserva
   atômica por credencial/API/dia, ID único, tentativas em estado incerto, posição
   de recuperação, limite de polling/expiração, persistência após crash e isolamento
   em duas empresas. Nunca reabrir por timeout sem reconciliação.
3. Schema JSON oficial completo por consulta, leitura em lote com limite, cifragem,
   trilha de importação idempotente e reconciliação por documento, período, evento.
   Não converter o arquivo em contas a pagar/baixa/lançamento automaticamente.
4. Prova end-to-end no piloto/restrito com credenciais autorizadas e dados de teste,
   limites de produção e recuperação verificadas. DNS/hosts e egress allowlist
   confirmados. Depois, prévia de telas nativas para aprovação.
5. DARF PCONT e RAD estão documentados e liberados para os ambientes indicados pela
   RFB, mas emissão exige contrato próprio, revisão de débitos/documentos elegíveis,
   intenção explícita, conciliação e rastreio sem pressupor pagamento. Não incluídos.
6. IBS tem contrato **separado** da CGIBS:
   [Apuração Assistida IBS](https://cgibs.gov.br/apuracao-assistida-do-ibs),
   [MOC 1.10](https://cgibs.gov.br/upload/arquivos/202609/23171119-moc-api-apuracao-assistida-ibs-v1-10-23092026.pdf).
   Não reaproveitar credencial/autenticação da CBS. Primeira etapa documentada para
   homologação (habilitação, notificação e download); etapas posteriores dependem
   de liberação/contratos. Split payment possui documentação de PSP própria,
   não uma operação de cobrança do cliente de apuração.

## Provas locais

`tests/test_apuracao_cbs_cliente.py`: 48 casos sintéticos, oito combinações
consulta/ambiente, fluxo OAuth e expiração, reserva antes do POST, isolamento do
escopo, recusa de status inconclusivo, erro/429/timeout sem repetir, URL
maliciosa/expirada/redirect, retorno errado e ambíguo, Decimal e limites.
Executados com Python 3.12 e HTTPX 0.28.1; Ruff do repositório aprovado.
Sem acesso externo; persistência e schema completo ainda não implementados.


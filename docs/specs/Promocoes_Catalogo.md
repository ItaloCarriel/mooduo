# Campanhas de Promoções no Catálogo

Referência: aprovação visual de 22/12/2026. Este documento separa o que é
entregue em cada etapa do que só será habilitado depois dos testes de integração.

## Contrato de preço e segurança

- A vigência usa instantes com fuso horário: início inclusivo, fim exclusivo.
  Rascunho nunca calcula preços; liberar uma campanha futura produz Agendada.
  A situação Ativa/Encerrada deriva do relógio, sem depender de cron.
- Uma campanha tem canais, prioridade, cumulatividade, condições por cliente,
  forma de pagamento, cupom e valor mínimo. Regras por produto/categoria
  calculam percentuais, valor fixo, preço unitário fixo, leve N/pague M ou brinde.
- O cálculo é em Decimal; o desconto não pode produzir uma linha zero;
  preço mínimo e margem mínima são validados. Brinde não é linha de venda
  gratuita: devolve intenção para um fluxo próprio de estoque/fiscal.
- O motor é puro e não grava nada. Aplica apenas regras da empresa do contexto.
  Maior prioridade primeiro; somente campanhas explicitamente acumuláveis
  podem compor descontos. Uma campanha aplica no máximo uma regra por linha.
  A especificidade produto vence categoria dentro da mesma campanha.
- O resultado discrimina campanha/regra, desconto, item e quantidade elegível;
  o preço-base do produto não é substituído.
- Não afirme que quota está reservada só porque simulou. O saldo precisa ser
  fornecido por uma camada transacional, que trava, valida, grava uso e garante
  idempotência por venda. Offline não deve aplicar campanha limitada sem saldo
  de reserva previamente garantido.
- As condições de forma de pagamento devem ser reavaliadas ao fechar o pedido.
  Pagamento misto só qualifica se todas as formas estiverem permitidas.

## Entregas e critérios de aceite

1. Motor puro: regras, conflitos, limites, arredondamento, vigência, isolamento e
   testes. Este estágio não ativa menus ou campanhas na produção.
2. Persistência com ORM e política de multiempresa; formulários nativos, lista
   ordenável, busca, Kanban (mobile padrão) e painel com drill-down. Gestor
   autorizado libera/pausa; alteração de regra ativa deve ser versionada.
3. Integração de preços: PDV online, pedidos de venda, e-commerce incluindo
   vitrine/carrinho/finalização; decidir e testar compatibilidade com o preço
   promocional existente por produto, tabelas de preços e cupom de Entregas.
   Recalcular antes de cobrar, não depois. Salvar snapshot comercial e trilha
   de uso em transação; nenhuma linha negativa ou zero.
4. Offline e marketplaces: snapshot de regras validado, expiração, cotas
   reservadas e sincronização com adaptadores realmente disponíveis; não
   anunciar canal externo como integrado antes do teste de ponta a ponta.
5. Relatórios e painel: receita efetivamente concluída, descontos líquidos,
   quantidades, margem com custo histórico disponível, comparação com período
   anterior. Cancelamentos/estornos devem reduzir os totais corretos.

Nenhum deploy parcial. Todos os fluxos de pagamento e fiscal usam exclusivamente
dados sintéticos durante os testes; não transmitir NF-e ou cobrar de verdade.

### Reserva transacional (etapa 3, infraestrutura)

`promocoes_uso.reservar` é chamada pelo adaptador autorizado dentro da mesma
transação do documento, com itens, custos e contexto obtidos pelo servidor.
O preço esperado deve coincidir com a nova simulação. O identificador de
tentativa do documento deve ser estável; uma repetição idêntica devolve o
snapshot, mas um carrinho diferente exige outra tentativa. Reservas e usos
confirmados consomem cota; apenas liberação sem cobrança ou estorno integral
comprovado devolvem cota. A reserva não vence automaticamente enquanto o resultado
de uma cobrança puder estar pendente. O adaptador precisa reconciliar essas
tentativas. Brinde e estorno parcial ainda exigem seus respectivos contratos.
O serviço não confirma pagamento, não transmite documentos fiscais e não é uma
rota HTTP. Nenhum canal está disponível só pela existência deste serviço.

### Adaptador de e-commerce (em validação)

A vitrine calcula ofertas de uma unidade sem reservar cota. O carrinho calcula
quantidade, valor mínimo e cupom no servidor, sobre o preço da tabela do site;
o preço cadastrado não muda. O checkout verifica novamente o total exibido,
a precisão comercial das linhas e o resultado sob trava antes da reserva
do pagamento. A reserva e o pedido são atômicos; o gateway só confirma após
a validação de valor e identidade que já existia, sem recálculo após cobrança.
Cancelamento manual sem pagamento libera a cota somente após a verificação
do pedido de venda vinculado. Pedido web encaminhado leva o preço comercial
congelado e não recebe novo desconto na confirmação de Vendas.

Grupo de cliente e formas ERP são associados explicitamente em Configuração
do Site, nunca por e-mail ou pela coincidência dos identificadores públicos.
Brindes e estorno financeiro parcial/gateway aguardam fluxo próprio. Nenhuma
campanha deve ser liberada em produção enquanto as integrações estiverem
incompletas.

### Caixa conectado e convivência com a ficha de produto (em validação)

O preço de canal positivo é a base. Se a promoção antiga da ficha está vigente
e reduz esse preço, ela prevalece (datas antigas inclusivas); nenhuma campanha
nova acumula sobre ela. Uma lista de preços mais barata nunca é aumentada. A
campanha nova tem início inclusivo/fim exclusivo por instante. A mesma regra
é aplicada à vitrine e ao PDV conectado. O PDV não acumula automaticamente
campanha com descontos manuais existentes. O painel do caixa cota antes da
cobrança; ao escolher/remover formas ou cupom, recalcula no servidor. A
finalização compara a soma das formas efetivas ao preço recalculado, reserva
e aplica descontos exatos por linha, confirma o uso somente após gravar a
venda e fatura. Se uma forma da composição não é elegível, o benefício de
pagamento não se aplica. A devolução integral em dinheiro comprovada no próprio caixa permite estornar uso.
O PDV offline não aplica nova campanha, nem reprecifica venda já paga
durante a sincronização; reservas offline e brindes ainda não habilitados.
Vendas identifica o vínculo persistido do e-commerce e os fluxos internos
de preço congelado, preservando os preços aceitos sem novo desconto.

### Pedido de venda interno (em validação)

O formulário usa seu diálogo nativo de confirmação, com valores anterior,
desconto e final incluindo frete. Um identificador da composição cotada inclui
cliente, forma, condição, itens, valores e benefícios. Se qualquer condição
mudar, o pedido continua rascunho até nova confirmação; API sem aceitação
explícita não aplica campanhas silenciosamente. A reserva acontece na
confirmação, na transação do pedido; os valores unitários efetivos têm seis
casas e são conferidos pela soma por linha e total. Desconto manual e cupom
monetário de Entregas continuam sem acumulação automática. Pedido encaminhado
da loja, PDV e demais fluxos que já negociaram preços não recebem novamente
campanhas; para utilização registrada da loja conferimos itens e total contra
o snapshot. Na venda interna a reserva só passa a confirmada quando a fatura
de venda é lançada, evidenciando faturamento, não recebimento de dinheiro.
A fatura em rascunho não é receita e editar valores promocionais faz o
lançamento ser recusado. O cancelamento isolado da fatura rascunho não libera
cota enquanto o pedido segue válido; cancelamento integral do pedido e
estornos, inclusive parciais, ainda exigem reconciliação própria.

A reserva do pedido interno agora inclui o frete, cliente, forma, condição e
cupom contratados, vinculados ao identificador imutável do ledger. Refaturar
após cancelar uma fatura em rascunho não autoriza trocar esses valores:
o lançamento recusa mudança nos dados comerciais aceitos e mantém a
reserva. A prévia de vitrine também é testada contra o histórico integral
antes e depois (inclusive quando há reservas legítimas de outras compras).

### Cancelamento de pedido interno sem faturamento (em validação)

O pedido promocional confirmado recebe a ação nativa Cancelar pedido após
cancelar a fatura em rascunho. Não libera a cota se ainda houver fatura válida,
documento fiscal, cobrança/baixa histórica ou entrega registrada. A reserva,
os carrinhos não entregues, as parcelas remanescentes e o estado do pedido são
encerrados juntos, com isolamento da empresa e transação. Não permite reabrir
o pedido ou a entrega cancelados e não faz nenhuma chamada a SEFAZ/gateway.
A operação repetida não devolve cota novamente. Esta ação não se aplica a
venda faturada, pedido originário da loja nem devolução parcial.

### Devoluções contábeis em Vendas (em validação)

O painel considera a coorte de utilizações confirmadas no período selecionado
e desconta as devoluções atualmente lançadas vinculadas às linhas da fatura
interna. Uma devolução estornada deixa de deduzir o resultado. Receita de
mercadoria volta pelo valor efetivamente lançado, desconto pelo bruto
proporcional menos o líquido devolvido e margem pelo custo unitário histórico.
O histórico de utilizações e a quantidade originalmente beneficiada seguem
imutáveis; a coorte não é um balancete com posição retroativa de devoluções.
Nem devolução contábil parcial/integral nem o seu estorno provam reembolso no
gateway ou liberam cota. Uma fatura integralmente estornada com documento de estorno lançado também
deixa de compor receita, sem duplicar a dedução das devoluções. Reconciliação
de cancelamento de venda faturada para liberar cota e dos canais externos
ainda aguardam integração dedicada.

### Formas permitidas e cupom da venda interna (em validação)

A condição de pagamento aceita uma coleção explícita de formas ativas da
empresa. O servidor exige que todas as formas do pagamento misto pertençam a
essa coleção. O antigo campo singular é migrado e aceito somente como entrada
de compatibilidade, convertida para a coleção; não há acumulação implícita.
Formas de outra empresa ou inativas não podem ser configuradas.
O cupom do Catálogo é separado em `venda.pedido.cupom_promocao`, no formulário
nativo, sem reaproveitar o código ou desconto monetário do cupom de Entregas.
A confirmação inclui o cupom no token e snapshot e recusa cotação obsoleta.

### Grupo de cliente na loja (em validação)

Em Site → Configuração → Vínculos comerciais, o administrador escolhe uma
conta existente da loja e vincula explicitamente um cliente ativo do ERP da
mesma empresa. O e-mail nunca é utilizado como prova de vínculo. Desvincular,
arquivar o cadastro/grupo ou revogar a sessão impede novos benefícios. Não
concede acesso a documentos ou dados do cliente ERP. O grupo elegível deriva
do vínculo e da sessão autenticada, incluindo vitrine, carrinho, frete e
checkout; visitantes não têm grupo. O fechamento bloqueia a conta e as
relações comerciais enquanto reserva o preço, guarda apenas os IDs no
snapshot interno e recusa um total desatualizado. A mudança posterior não
altera pedidos já aceitos. A relação de contas não é usada para alterar o
fluxo de cadastro/faturamento ERP de pedidos existentes.

### Formas de pagamento na loja (em validação)

Em Site → Configuração → Formas ERP para promoções, o administrador associa
cada componente real das opções de checkout a uma forma ERP ativa da empresa.
Mercado Pago Pix e cartão têm opções distintas; InfinitePay com ambos ativos
exige o mapeamento de ambos, sem presumir Pix. Um mapa ausente/incompleto não
qualifica a condição. O comprador confere o total para a forma selecionada
antes de fechar, sem criar uma cobrança na cotação. Qualquer troca de forma,
mapeamento ou preço requer nova conferência, e a reserva usa configuração
travada e registra os identificadores efetivos. A forma manual a combinar
é uma condição comercial selecionada, não prova de recebimento de dinheiro.

### Cancelamento de pedido promocional encaminhado pela loja (em validação)

A ação Cancelar da ficha existente verifica que o pedido manual continua
pendente/recebido, sem checkout online ou confirmação prévia. Quando existe
venda vinculada, exige que ela pertença à empresa ativa, esteja em rascunho
ou confirmada sem faturamento, e suas faturas estejam previamente canceladas.
Verifica também baixas, cobranças e entregas registradas. O pedido original,
a venda, as parcelas e os carrinhos são encerrados e a cota liberada na mesma
transação. Uma trava ocupada provoca uma rejeição para tentar novamente, não
um cancelamento parcial. Repetir o cancelamento não libera cota novamente;
vendas canceladas não podem ser reabertas nem faturadas. Cobrança online,
pagamento confirmado ou venda faturada exigem reconciliação dedicada;
a modalidade Mercado Pago integral sem baixa é tratada abaixo.


### Reembolso e devolução por canal (em validação)

No PDV a reserva congela cada forma, seu tipo e valor na composição realmente
aceita. Depois do cancelamento, a cota só é devolvida automaticamente quando
toda a composição era dinheiro e as fatias gravadas e os movimentos de
estorno local correspondem exatamente ao total e às formas originais.
Alterar o cadastro de Pix para dinheiro posteriormente não prova reembolso.
Cartão, Pix, crediário e demais formas sem comprovação financeira ficam com
a cota consumida; o painel exclui vendas canceladas dos indicadores
comerciais, independentemente de ainda haver conciliação a fazer.

No Mercado Pago o worker existente consulta o pagamento pelo GET
autenticado após webhook válido. A evidência exige ID, referência do
checkout, vendedor, ambiente, moeda, meio, montante original e valor
reembolsado coerentes. Reembolso parcial confirmado registra o valor sem
devolver cota; reembolso integral confirmado em pedido promocional ainda
não encaminhado, sem baixa financeira e sem checkout de outro provedor,
encerra o pedido e estorna a utilização na mesma transação. Avisos repetidos
não duplicam o estorno, aprovação antiga não reabre a cobrança. A ficha e
a confirmação pública distinguem parcial/integral de pagamento aprovado.
Pedido vinculado em rascunho ou confirmado só é cancelado junto com a
utilização se todas as faturas já estiverem canceladas e não houver
histórico fiscal, estoque, cobrança, baixa, estorno, devolução ou entrega.
A evidência do gateway é preservada mesmo se uma trava ou esses documentos
impedirem a operação; a ficha da loja permite ao administrador usar
Conciliar reembolso depois de conferir e cancelar rascunhos pendentes.
A ação não dispara nenhum gateway e é repetível. Não se cria nova venda
nem nova fatura promocional após a evidência de reembolso. Ainda não há
operação automática de estorno da venda faturada ou refund do InfinitePay: nenhuma
chamada de criação de reembolso é feita. A prova do reembolso usa a
[documentação da Payments API](https://www.mercadopago.com.br/developers/pt/docs/checkout-bricks/additional-content/payment-management/cancellations-and-refunds).

### Brindes: base transacional, ainda sem oferta comercial

O motor calcula a quantidade elegível e, separadamente, as unidades do
brinde. O histórico de intenção possui chave da utilização, regra, item,
produto de brinde, ambas as quantidades e custo unitário congelado.
A cota soma unidades elegíveis dos descontos e das intenções vinculadas
a usos reservados/confirmados; não soma as unidades doadas como se fossem
unidades compradas. A FK confere a identidade exata do brinde cadastrado
na regra e a RLS limita a empresa. Enquanto não houver conciliação própria, a transição monetária
de um uso com intenção de brinde é recusada, preservando sua cota.
Não se cria item de venda a preço zero.

A tabela é **somente a base do fluxo**: intenção não é reserva física,
faturamento, documento fiscal nem saída de estoque. Nenhum adaptador
grava intenções ou oferece brindes enquanto não houver garantia de
estoque e operação fiscal específica. A liberação da campanha de brinde
é recusada, e a leitura dos canais exclui regras de brinde antes do motor,
inclusive se uma configuração legada tiver sido liberada; assim outros
descontos válidos continuam funcionando. O próximo passo deve assegurar
estoque real com concorrência de todos os movimentos e tratamento fiscal
por empresa/UF/regime antes de habilitar a oferta. Sem transmissão fiscal,
sem cota garantida offline e sem lançamento em produção nesta etapa.

### Proteção física (infraestrutura em validação)

A migração de Entrada cria a reserva física por empresa, depósito (ponto),
produto e intenção comercial exata, incluindo quantidade. A admissão exige
utilização reservada, depósito ativo e produto físico ativo sem controle de
lote. Somente saldo sem lote e saldo total suficientes no próprio depósito
podem sustentar a reserva. Não altera o livro de movimentos, nem emite nota.
O saldo negativo legado continua permitido quando não existe reserva.

Todos os INSERT/UPDATE/DELETE no livro de movimentos, inclusive estornos,
ajustes e mudanças de lote, passam por uma trava transacional comum com a
admissão. A conferência verifica o saldo resultante; se uma transação disputa
uma chave, ela é recusada para repetir a operação (SQLSTATE 55P03), sem
aguardar duas chaves em ordem inversa. A trava exige READ COMMITTED, padrão
do aplicativo; leitura do saldo ocorre depois da trava. Reserva ainda não
pode ser alterada nem excluída: o próximo fluxo deve comprovar consumo ou
liberação fiscal/estoque em operação própria. Não há writer comercial, nem
habilitação de campanha nos canais nesta etapa. A aplicação futura precisa
traduzir a disputa/insuficiência em aviso de nova cotação antes da cobrança,
conferir tipo contábil e custo histórico e suportar sua conciliação.

### Admissão atômica interna de brindes

O serviço privado em Entrada recalcula o plano e preço aceitos sob a trava
de cota da empresa, verifica depósito explícito, produto físico ativo e
sem lote, custo médio unitário positivo e precisão exata das quantidades.
Congela o custo, identidade e depósito no snapshot. Num único savepoint
grava utilização, descontos eventualmente elegíveis, intenções e reservas
de estoque; qualquer falha de saldo, lock ou plano divergente desfaz a
tentativa inteira. O fingerprint distingue a admissão de brinde da
reserva monetária ordinária; a retentativa idêntica confere a reserva
existente, não duplica estoque/cota nem recalcula custo.
Não há confirmação de consumo/liberação, emissão fiscal ou baixa. Nenhum
canal chama esse serviço enquanto faltar a configuração fiscal, a prova
de conciliação e as guardas de ciclo de vida do estoque. O teste chama
esse método somente com dados sintéticos e campanhas liberadas por fixture.

### Integridade do cadastro durante a reserva

Enquanto há hold físico, o depósito não pode ser inativado e o produto
não pode ser arquivado, transferido de empresa, passar a controlar lote,
virar mão de obra nem trocar de tipo. O tipo não pode passar a ser
incompatível com estoque nem ser arquivado. Nome e preço continuam
editáveis: custo e preço comercial são snapshots separados. As chaves
referenciais incluem a elegibilidade do cadastro para que o banco
proteja inclusive produto global usado por uma empresa que não aparece
na RLS do contexto de edição. Sem liberar/consumir o hold (etapa futura),
não há desvinculação. Nenhuma promoção é oferecida por esse mecanismo.

### Brinde: minuta fiscal específica (infraestrutura, não habilita oferta)

A migração Entrada `0016_config_fiscal_brinde` guarda minutas de remessa
própria em versões imutáveis, por empresa ativa, produto físico, depósito,
UF e município de origem/destino, CRT, perfil de inscrição estadual e
consumidor final. A vigência tem início inclusivo e fim exclusivo. A versão
mais recente para o cenário e data prevalece; expiração ou ausência bloqueia,
sem recorrer a outra configuração. A autoria exige administrador identificado,
e a RLS e as FKs isolam os dados por empresa e depósito. Não existe endpoint
público nem alteração automática de tributos do cadastro de produto.

O responsável fornece natureza, CFOP explícito, fundamento, valor fiscal
unitário positivo, códigos e bases unitárias/alíquotas ICMS, PIS, COFINS,
IPI e IBS/CBS conforme o contrato. Não há CFOP, isenção, alíquota, preço
ou regra de venda presumidos. A estrutura inicial admite somente os grupos
listados no validador, não representa todos os cenários fiscais e não autoriza
emissão: não cobre ST, DIFAL, regimes especiais, redução/diferimento de IBS/CBS,
CRT 2/4 nem grupo IBS/CBS do Simples. Os zeros explícitos não significam
dispensa legal. As cidades e CFOP precisam existir nos cadastros vigentes.
Os dados dos testes são exclusivamente sintéticos.

Antes de abrir a oferta: adicionar aprovação fiscal separada da minuta,
revogação imediata versionada, validação de NCM/CEST e da tabela cClassTrib
vigente, snapshot da configuração aceita (revalidado antes da cobrança),
montagem da NF-e específica sem cobrança (tPag 90) em homologação e validação
XML/regras fiscais, sem derivar a tributação da venda. Também faltam prova de
autorização e movimento único vinculado para consumir/resolver a reserva e
controle de reversão. Não emitir nem entregar brindes com esta infraestrutura.

### Brinde: aprovação explícita e revogação imediata (infraestrutura)

Entrada 0017 acrescenta revisão no mesmo dia (ordem por início e revisão,
sem fallback), eventos imutáveis de aprovação/revogação com responsável
administrador identificado, razão e snapshot. Minutas antigas continuam sem
aprovação. Inserções e leitura de uma minuta aprovada serializam por empresa
com try-lock transacional; revogação não reativa. A nova revisão ainda não
aprovada bloqueia oferta. Aprovação valida NCM ativo e CEST compatível pelo
vínculo oficial cadastrado (ou declaração expressa de não aplicabilidade),
origem, identificação e unidade do produto. Na futura admissão, comparar
snapshot atual com aprovado; alteração fiscal exige nova revisão. Ainda não
há aprovação legal automática nem emissão/cobrança/canais habilitados.

Referência oficial extraída em 23/12/2026:
https://dfe-portal.svrs.rs.gov.br/Dfe/Documentos, publicação 30/10/2026,
Tabela IT 2025.002 v.1.71 - cClassTrib.xlsx
(SHA256 d104ce4df4d2fd8ea6329ce794d8d8ce03855f3adc1692b99f5446d87c4c71f8).
Apenas classe 000001/CST 000 (grupo integral, indNFe=1) é estruturalmente
suportada; não inferir que se aplica a qualquer brinde nem usar outras classes
000 específicas. Prazo de revisão **interno** da referência até 31/01/2027
(não é fim de vigência legal); revisar tabela oficial e aprovar novamente.
Validação estrutural não é validação tributária ou autorização SEFAZ.

### Brinde: prova fiscal aceita na reserva física (infraestrutura)

A cotação fiscal interna exige destinatário identificado (cliente ativo da
empresa ou compartilhado autorizado), CPF/CNPJ válido, endereço/CEP/IBGE
completos e indicação explícita de consumidor final no documento comercial
autorizado pelo adaptador. Guarda apenas identidade do cadastro por hash e
ID do parceiro, o cenário e a aprovação vigente de cada produto; não
duplica documento pessoal/endereço no snapshot comercial.

A admissão exige a prova fiscal aceita, revalida a revisão aprovada, a
vigência e o cadastro sob travas transacionais antes de gravar uso, intenção
e hold. A impressão de idempotência inclui a prova fiscal; o retriable
mesmo documento só reutiliza o hold se a prova fiscal permanecer idêntica.
A migração Catálogo 0031 bloqueia atualização do snapshot, identidade,
valores ou data de reserva, preservando as transições do ciclo. A guarda
interna `revalidar_reserva_fiscal` exige mesmo documento e hold íntegro,
reconsulta a aprovação e não libera cota nem cobra se faltar a prova ou
se a aprovação for revogada, expirar ou o cadastro mudar.

Nada disso libera a campanha de brinde nos canais ou autoriza a emissão
da NF-e. Ainda faltam o XML específico sem pagamento, conciliação fiscal e
física, integração real dos canais e regras de cancelamento. Não usar
este serviço para cobrar ou gerar documento autorizado.

### Brinde: prévia privada NF-e 55 sem pagamento (infraestrutura)

A função interna `previa_homologacao` lê a reserva física e fiscal atual
sob as mesmas travas, reconsulta os cadastros e revalida a aprovação e
identidade do destinatário. Não aceita emitente ou destinatário arbitrários,
número, série, data de emissão, ambiente ou tributos informados pelo
navegador. Usa apenas o cenário e dados aprovados de cada intenção;
não copia qualquer tributação, valor unitário ou desconto da venda.

A montagem utiliza o builder existente: NF-e modelo 55, tpAmb 2,
numeração fictícia fixa, finalidade normal de saída, natureza e CFOP
aprovados, tPag 90 e vPag 0, sem fatura ou cobrança. A base unitária
expressamente aprovada é multiplicada pela quantidade e arredondada
a centavos por linha (ROUND_HALF_UP), aplicando as alíquotas explícitas.
O valor fiscal positivo do brinde não representa preço cobrado ao cliente.
Naturezas distintas, divergência de contexto, valores fora do limite,
aprovação expirada/revogada, ou IPI informado bloqueiam. O IPI fica fora
deste recorte porque o builder comum ainda omite o grupo se o valor for
zero e não inclui o IPI no vNF; não descartar tributo nem presumir
não incidência. A prévia é XML não assinado, sem valor fiscal, não aloca
numeração, não persiste documento e não movimenta estoque.

Testes sintéticos cobrem Simples e regime normal, ICMS/PIS/COFINS/RTC,
arredondamento e soma por linha. Somente no teste, uma cópia é assinada
com certificado efêmero e validada no XSD oficial versionado no repositório.
A validação é estrutural, não prova autorização SEFAZ, cobertura tributária
ou conformidade legal. A integração de banco verifica que alterar o
destinatário bloqueia e que a prévia não altera ledger, estoque, fiscal
ou financeiro. Falta ainda revisar IPI/totalizadores e o fluxo real de
autorização, conciliação física e fiscal, reversões e canais. Nenhuma
campanha de brinde pode ser ofertada ou emitida a partir desta etapa.

### Brinde: diagnóstico de candidato fiscal (não consome reserva)

A infraestrutura interna de conciliação consulta exclusivamente
`fiscal_emitido` por empresa e origem reservada `catalogo.promocao.brinde`
+ ID do uso, sem aceitar XML, chave ou protocolo informados pelo usuário.
Origem ausente/ambígua, cadastro alterado, ausência de tentativa de
comunicação ou evento de cancelamento bloqueiam. A leitura volta a validar
a reserva e exige o documento fiscal no ambiente configurado, modelo 55,
emissão normal, situação autorizada, cStat, protocolo e chave coerentes.

O diagnóstico confere o procNFe e a cópia local assinada, o XSD oficial
versionado registrado (vigente no recebimento), digest do protocolo,
integridade de assinatura, chave calculada e data/numeração; recusa a
numeração fictícia da prévia. Compara todos os grupos e itens da remessa
com o recorte aprovado, inclusive tPag 90 sem cobrança, e exige vínculo
explícito no infCpl: SHA-256 do ID da utilização, empresa, fingerprint e
snapshot imutável. Não presume equivalência entre a NF-e de venda e de
brinde. O retorno contém apenas IDs, hashes e estado diagnóstico;
`permite_consumir` é sempre falso.

**Não é autorização da SEFAZ.** A integridade da assinatura usando o
certificado embutido não comprova identidade ICP-Brasil, e o histórico
local não comprova sozinho que o autorizador respondeu. Falta a intenção
de emissão imutável (origem, chave, ambiente, hash dos bytes assinados,
identidade do certificado), o fluxo protegido de emissão/consulta e
registro confiável da resposta original. Não usar esta conferência para
liberar estoque, confirmar/estornar cota ou adotar registro externo.
Testes usam somente certificados efêmeros e protocolos sintéticos,
sem SOAP, sem transmissão, incluindo casos de corrupção de digest,
assinatura, origem, vínculo, pagamento, destino, itens e cancelamento.

### Brinde: identidade da intenção anterior à transmissão (infraestrutura)

A intenção não é uma NF-e autorizada e não reserva nova numeração. A
função pura `promocoes_brinde_intencao.identidade` recebe somente os bytes
da NF-e já preparada e assinada, o certificado esperado (DER público)
do futuro contexto protegido do emissor, o contexto fiscal e a utilização
reservada. Recusa prévias, modelo/ambiente diferentes, datas incoerentes,
chave calculada divergente, certificado diferente, assinatura inválida,
algoritmo incompatível com o pacote vigente e conteúdo distinto da remessa
aprovada. O mesmo comparador de grupos é usado no diagnóstico posterior;
a preparação não inventa protocolo ou resposta externa. A identidade
congela a chave, série, número, ambiente, CNPJ emitente, depósito,
versão XSD, hash do snapshot comercial e hashes SHA-256 dos bytes exatos
assinados e do certificado esperado. Alterar até a serialização dos bytes
produz outro hash; não há substituição silenciosa.

A migração Entrada 0018 armazena apenas metadados e uma trilha de intenção
append-only, isolada por empresa, com autor administrador identificado.
Exige utilização reservada, mesmo emitente, todas as linhas com hold do
mesmo depósito, identidade da chave coerente e exclusividade por uso,
chave e numeração/ambiente. Não depende da tabela fiscal opcional. Os
estados/eventos de preparação são deliberadamente limitados a
`envio_iniciado` e `retorno_desconhecido`; não permitem concluir uma
autorização, iniciar outra tentativa, consumir ou liberar estoque/cota.
Registro de envio iniciado representa a intenção de iniciar comunicação,
não a comprovação da entrega de uma mensagem ao autorizador.

**Ainda sem writer operacional, rota, assinatura real ou transmissão.**
Os futuros serviços deverão carregar o certificado pelo contexto fiscal
validado, verificar ICP-Brasil, escolher a numeração pelo emissor real,
revalidar a reserva e persistir intenção e bytes assinados duravelmente
antes de qualquer rede; depois de estado desconhecido não gerar outra
chave automaticamente. A evidência de autorização deve ser capturada
pelo transporte confiável do emissor, ligada à mesma intenção e resposta
original, não por JSON/XML enviado pelo usuário nem por registro local
forjado. Será necessária conciliação por chave, regras de nova tentativa,
revogação e integração transacional com estoque. Até esse fluxo existir,
o diagnóstico anterior mantém `permite_consumir=false` e o brinde
permanece indisponível nos canais.

### Brinde: persistência privada da preparação assinada

A migração Entrada 0019 acrescenta uma tabela privada para os bytes
assinados, com FK composta ao hash da intenção e conferência SHA-256
nativa no PostgreSQL. O XML (que contém dados do destinatário) é
acessível somente ao administrador identificado da empresa autorizada,
sem modelo/rota de listagem, sem anexos e sem cópia para o ledger
comercial. As linhas e seus bytes são imutáveis. O evento de início
exige o XML correspondente já presente na base; não se admite anexar
XML após existir evento. A posse do XML e a existência do evento não
comprovam transmissão ou autorização. O banco e seus backups precisam
manter os mesmos controles de acesso dos demais documentos fiscais.

O serviço privado `persistir_preparacao` exige transação do documento e
administrador identificado. Revalida o hold e aprovação fiscal, emitente,
destinatário e ambiente; lê o certificado pelo cofre DFe sob travas de
cadastro, exige CNPJ de raiz compatível e validade temporal, verifica a
assinatura exata com seu DER público. O serviço não carrega certificado
via parâmetros do usuário e não instancia transporte. Somente homologação
neste recorte. Grava metadados e bytes juntos em savepoint, sem gerar
número, documento fiscal, tentativa, movimento, fatura ou protocolo.
Repetição byte a byte com identidade idêntica é idempotente; mudança de
certificado, reserva, documento, XML ou numeração exige conciliação.
Bloqueia, na preparação, NF-e local pré-existente por chave, origem ou
numeração/ambiente; a futura integração com o emissor ainda deve garantir
exclusividade da numeração contra outros fluxos concorrentes.

Não há chamada desse serviço por canais, nem envio automático. A futura
orquestração precisa confirmar a transação em disco antes de qualquer
rede (savepoint não equivale a commit), providenciar número pelo emissor
e proteger a evidência original capturada pelo transporte confiável.
Ausência de comprovação independente da cadeia ICP-Brasil/autorizador e
retorno desconhecido mantêm a reserva intacta, sem tentar outra chave.
Testes usam unicamente certificado efêmero, cadastros e XML de fixture
sem valor fiscal; não contatam SEFAZ.

### Brinde: intenção durável de tentativa e consulta

A migração Entrada 0020 cria uma trilha imutável de tentativa por utilização
e operação (uma autorização e, após resultado desconhecido, uma consulta).
Cada linha referencia o XML preparado, hash e evento obrigatório da
intenção e conserva o hash do envelope SOAP exato a preparar, hash do
destino resolvido pelo roteamento oficial existente, autorizador, pacote
XSD, lote e autor. O envelope não é publicado, não é enviado nem aceita
destino externo informado pelo usuário. Roteamento não verificado, mudança
de pacote ou divergência do XML bloqueiam. A consulta usa a mesma chave,
não remonta a nota nem abre nova tentativa de autorização.

O serviço privado exige conexão autocommit ociosa, revalida a associação
explícita do administrador ativo à empresa e usa transação de topo com
`synchronous_commit=on`. Reconsulta a utilização e recupera o XML do
armazenamento protegido, revalida a aprovação, certificado, cadastro e
identidade com o serviço de preparação. O evento de início e os metadados
de tentativa ficam na mesma transação. Só retorna o identificador e os
hashes depois do COMMIT; não retorna XML, credenciais, URL, recibo ou
autorização. Concorrência, falha de commit e uso em savepoint bloqueiam.
A marca de incerteza exige claim anterior exclusivo, sem aceitar protocolo,
resposta externa ou chave arbitrária. Uma tentativa já registrada não pode
criar novo envio; a consulta também é única nesta etapa.

Não existe worker, operação de rede nem permissão de consumo. A futura
integração deve reconstruir e comparar o envelope, destino e contexto,
revalidar o certificado e usar transporte mTLS confiável com política
de **uma única chamada** (não a retentativa padrão do ClienteSoap), guardar
resposta bruta com a identidade da tentativa e tratar falhas/rejeições
sem presumir autorização. Mesmo um claim confirmado no banco, resultado
desconhecido ou consulta registrada não comprova envio ou autorização.
Após queda, nunca reenviar automaticamente ou gerar nova chave. Regras
para nova consulta sob supervisão, prova autenticada e conciliação física
continuam pendentes. Testes não chamam nenhum autorizador.

### Brinde: laboratório de retorno fiscal (sem rede)

O diagnóstico privado reconstitui a identidade assinada com o certificado
esperado e compara todos os campos congelados da intenção, inclusive
empresa, uso, depósito, chave, data, snapshot e certificado. Reconstitui
o compromisso do envelope e destino a partir da operação e lote gravados,
não aceita URL ou credencial arbitrária. Divergência bloqueia.

O laboratório recebe somente uma resposta sintética em memória, com
horário de captura e status HTTP. Não usa callbacks de rede. Limita o
corpo, recusa DTD, SOAP sem corpo exclusivo e serviço inesperado; valida
os XMLs de retorno pelos XSDs oficiais do pacote vigente. Compara ambiente,
chave da consulta e protocolo, status, digest da assinatura original e
datas. HTTP não conclusivo, timeout, resposta inválida, rejeição,
documento não localizado e eventos são diagnósticos distintos; nenhum
libera reserva. Retorna hashes e códigos, sem XML, chave, protocolo,
motivo arbitrário ou dados do cliente.

Mesmo quando o protocolo sintético é coerente, a origem é invariavelmente
`fixture_sintetica`, `evidencia_autenticada=false` e
`permite_consumir=false`. Não grava no banco, nem adota protocolo como
autorização. O worker real e a captura autenticada, única e durável do
transporte mTLS ainda precisam de implementação e validação separadas.

### Brinde: numeração reservada na sequência NF-e comum

A migração Fiscal 0012 instala uma reserva imutável por empresa e uso,
única por série/número, inclusive entre ambientes, seguindo o mesmo
critério da sequência existente. Não força a instalação de Catálogo ou
Entrada. A reserva exige os módulos e o uso com estoque reservado, e o
serviço privado revalida o cenário fiscal, depósito, certificado,
emitente e administrador vinculado. Somente homologação. O próximo
número segue o maior entre documentos existentes e reservas; não escolhe
lacunas, não aceita número da interface e não cria documento fiscal.
Repetição idêntica retém a mesma numeração.

A mesma trava transacional do emissor padrão protege alocação, escrita
NF-e por número explícito e a guarda de inutilização. Disputa retorna
erro antes da transmissão. Nenhum documento fiscal comum pode ocupar
número reservado, nem adotar origem de brinde sem fluxo próprio. O XML
preparado deve corresponder à numeração já reservada, ao uso e ao snapshot.
A reserva e o hold não podem ser liberados por uma falha ou revogação;
a futura conciliação precisa comprovar o destino da numeração. A regra
pressupõe a sequência local existente por empresa, não resolve números
utilizados fora desta instalação ou múltiplos bancos para o mesmo CNPJ.

Não há chamada por tela, canal ou worker, e a operação não emite,
inutiliza, gera XML ou movimenta estoque. A futura orquestração deve
gerar e assinar a remessa vinculada e confirmar o registro durável antes
da rede; testes usam apenas banco descartável e certificado efêmero.

### Preparação assinada da remessa (homologação, integração privada)

A reserva de numeração compartilha a sequência da NF-e comum; uma semente
imutável congela hora, fuso, código numérico, chave, conteúdo e certificado.
A preparação assinada obtém o documento exclusivamente do uso reservado,
carrega o certificado A1 do cofre DFe sob travas e usa o algoritmo da matriz
fiscal vigente. A gravação da identidade e dos bytes assinados ocorre antes
de qualquer tentativa de comunicação, dentro de transação própria com commit
síncrono. Repetição revalida os bytes exatos armazenados, sem nova assinatura.
Divergência de cadastro, certificado, ambiente ou pacote exige conciliação;
não se reemite a remessa silenciosamente. O retorno interno contém somente
identificação do uso, hash e estado de preparação, sem XML nem credenciais.
A prévia continua fictícia. Nenhuma rota, worker, comunicação com autorizador,
autorização fiscal, cobrança ou baixa de estoque é habilitada por essa etapa.

### Laboratório de captura de retorno (sem comunicação externa)

O laboratório recompõe o envelope SOAP e destino pelo mesmo builder e
roteamento que congelaram os hashes do claim. A sessão só possui
MockTransport local; não aceita sessão ou transporte externo. Uma única
chamada preserva status HTTP e bytes originais, inclusive erro, sem
redirect ou retry; timeout e limite de tamanho não geram protocolo.
A tabela de laboratório, distinta de qualquer evidência autenticada,
vincula a captura à tentativa e aos hashes, protege o corpo e impede
duplicidade, alteração e promoção da origem sintética. Mesmo um retorno
coerente nunca autoriza o documento ou o consumo do estoque. O caminho
real ainda exige captura independentemente autenticada por mTLS, commit
durável antes da chamada única e conciliação após incerteza.

### Cerca durável de execução (sem comunicação externa)

A migração Entrada 0022 registra uma única execução por tentativa, com
identificador próprio e compromisso dos hashes XML, requisição, destino e
certificado, em homologação. O serviço privado relê a reserva e a preparação
assinada e recompõe os compromissos antes da gravação, dentro da transação
de topo com commit síncrono. Não devolve URL, XML ou permissão para enviar.
Repetição, inclusive após crash, não recebe uma nova execução. Uma consulta
exige autorização previamente comprometida e o evento de incerteza. A cerca
não é prova de chamada nem de resposta. O laboratório e a execução são
mutuamente exclusivos por uso inteiro (também entre autorização e consulta),
serializados pela mesma trava transacional, com RLS e imutabilidade.

Não há worker mTLS ativo. O futuro escritor de resposta real deve ter uma
identidade independente (chave privada protegida do worker, verificação por
chave pública confiável e compromisso com essa execução) e armazenamento
separado do laboratório. Uma linha de execução por si só, ou dados fornecidos
pelo usuário/SQL, jamais comprovam a origem do retorno.

### Contrato de atestado independente do retorno (não operacional)

Entrada 0023 guarda candidatos a atestado em tabela imutável separada do
laboratório. Vincula a execução, tentativa, empresa e reserva, operação,
data da execução e hashes do XML, requisição, destino e certificado; limita
status, corpo e hash e exige chave pública identificada por SHA-256 e
assinatura Ed25519 de 64 bytes. SQL não verifica a assinatura, nem autoriza
o consumo. O candidato jamais é considerado confiável só por estar no banco.

O verificador privado usa exclusivamente a chave pública fixada na
configuração de implantação `MOODUO_BRINDE_ATESTADO_CHAVE_PUBLICA` (32 bytes
em hex minúsculo); não recebe chave do candidato nem de tela/banco.
Sem configuração válida, bloqueia. A assinatura cobre domínio binário
exclusivo v1, JSON canônico UTF-8 ASCII, timestamps UTC com microssegundos,
identidades, hashes, operação, ambiente 2, origem, status, estado, hash
do corpo e fingerprint da chave. Verifica todos os compromissos contra a
execução e o corpo original e recusa outra chave, tentativa ou horário.
Mesmo atestado válido não é protocolo de autorização nem permite consumo.

A chave privada do futuro worker deve ficar fora do processo web/ERP,
separada de qualquer caminho de fixture e nunca em código ou logs. Não
existe signer genérico, writer real, rota ou worker neste recorte. O futuro
orquestrador deve reler o claim fiscal validado, usar mTLS com destino
confiável e chamada única; uma assinatura do worker prova sua declaração
de captura, não a validade fiscal do retorno. Rotação/recuperação de chave
e fonte autenticada do worker requerem validação independente. Testes
usam exclusivamente chaves efêmeras, bytes fictícios e banco descartável.

### Worker privado de transporte (bloqueado, sem execução externa)

O serviço `promocoes_brinde_worker.executar` é interno e não é montado em
rota, CLI, agenda ou canal. Só poderá atuar em homologação (2), com
`MOODUO_BRINDE_WORKER_HOMOLOGACAO=1`, chave Ed25519 privada RAW de 32 bytes
montada por arquivo exclusivo do processo independente, modo 0400/0600
e proprietário correto, sem symlink, e fingerprint correspondente à
chave pública fixada. Nenhuma configuração real foi criada. O segredo
não deve estar montado ou acessível no processo web/ERP.

Revalida o uso, cenário fiscal, identidade dos bytes, certificado do
cofre e requisição/destino pelo roteamento verificado; compromete execução
única em transação de topo, antes de uma chamada mTLS. A conexão dedicada
mantém locks de sessão de cota e cenário fiscal até concluir persistência,
inclusive entre commits. O snapshot é conferido antes do primeiro commit;
mudanças de configuração que não usam essas travas exigem governança
operacional. TLS usa o contexto A1 e cadeia fiscal existente, autenticação
do servidor e hostname obrigatórios, mínimo TLS 1.2. Sem proxy, redirect,
retentativa, sessão ou corpo injetado pelo chamador. Captura o status e
bytes originais dentro do limite, inclusive erros; timeout ou falha não
geram protocolo. A captura é assinada dentro do próprio worker,
validada pela chave pública e persistida em nova transação durável,
junto à marca de retorno ainda não conciliado. Falha após a cerca
não libera nova execução, numeração, reserva física ou cota.
Nenhum retorno é autorização fiscal. Testes de transporte são somente
MockTransport sem assinatura real, testes de storage usam chave efêmera,
e falha antes de commit impede até a tentativa de comunicação.
Ainda falta ensaio mTLS/isolamento da implantação e adoção fiscal independente.

### Conciliação privada do par atestado (sem adoção)

`promocoes_brinde_conciliar_atestado.conciliar` abre uma transação de topo
com administrador vinculado, relê a reserva, a intenção e o XML imutável
da empresa ativa, revalida contexto, numeração, semente e certificado, e
recusa qualquer uso de laboratório. Não recebe retorno, XML ou chave
pública do operador. As capturas são relidas com suas tentativas e
execuções; cada uma tem o claim recomposto e o atestado verificado pela
chave fixada. O classificador puro valida envelope, serviço, XSD do
pacote, ambiente, chave, status, digest e horários. A rota de laboratório
continua retornando exclusivamente diagnóstico não autenticado.

Uma assinatura válida não permite consumo. Sem as duas capturas há
pendência. Exige consulta posterior à captura da autorização e execução
distinta, mesma identidade certificada. Só há candidato à adoção quando
ambos forem positivos (100/150), sem eventos, com o protocolo integral
idêntico (hash de XML em C14N exclusivo) e hora dentro da janela da
autorização. Rejeição, timeout, eventos, protocolo anterior/divergente
ou consulta não localizada mantêm a reserva. Resultado não expõe XML,
protocolo literal ou endereço; sempre sem autorização de consumo. Ainda
não grava documento fiscal nem conciliação definitiva, não consome
estoque e não libera a cota. Testes usam chaves efêmeras e SOAP fictício;
o ambiente real continua bloqueado.

### Preparação durável do XML processado para adoção

Entrada 0024 e `promocoes_brinde_adocao.preparar` congelam o candidato
somente após repetir integralmente a conferência das duas capturas.
Montam o nfeProc a partir dos bytes assinados imutáveis e do protocolo
original da autorização, confirmando seu hash C14N após reencapsular.
A rotina local de conferência reaplica o XSD do pacote congelado,
assinatura, digest, chave, protocolo, número, cenário e conteúdo da
reserva. Guarda bytes e hashes, IDs dos dois atestados, fingerprint
da chave fixa, protocolo, cStat, horário e versão. RLS restrita ao
administrador vinculado e trigger verificam identidade, ordem temporal,
hash do proc e das duas capturas, ambiente 2, reserva ativa, exclusão
do laboratório e imutabilidade. Retry precisa corresponder integralmente
às fontes, que são revalidadas; não substitui XML nem hashes.

A tabela não é prova de autorização por si só: PostgreSQL confere
vínculos, não assinatura Ed25519. O emissor comum permanece impedido
de ocupar a numeração de brinde; uma inserção SQL nessa tabela jamais
autoriza inserção em fiscal_emitido ou movimentação física. A adoção
definitiva exigirá um escritor independente, papel de banco exclusivo
e de privilégio mínimo e verificação criptográfica de novo; o papel
normal do ERP não pode adquirir tal autorização via contexto da sessão.
Nenhuma credencial ou infraestrutura real foi ativada. A preparação
não altera cota, estoque ou documento fiscal.

#### Bloqueio de adoção definitivo: identidade e propriedade no PostgreSQL

A revisão de `mooduo/db.py` identificou um pré-requisito de implantação:
`bootstrap` cria o banco com o papel normal da aplicação como proprietário,
e `repair_ownership` transfere tabelas/visões/sequências de outros donos
para esse mesmo papel em cada migração. Um proprietário consegue substituir
a função/trigger de proteção ou desabilitar triggers de sua tabela. Portanto
acrescentar apenas um papel de escritor e verificar `session_user` no
trigger existente não estabelece uma fronteira de proteção contra esse papel
normal. Tampouco basta FORCE ROW LEVEL SECURITY para impedir DDL do dono.

A futura adoção exige separar o papel migrador/proprietário do papel de
execução do ERP, sem associação que permita SET ROLE, sem CREATE no
esquema protegido, sem privilégios de alterar funções, triggers ou tabelas
protegidas; a rotina de reparação não pode devolver esses objetos ao
ERP. Preservar os privilégios DML estritamente necessários para os fluxos
normais, incluindo as permissões de leitura/locks indispensáveis ao
escritor; revisar funções SECURITY DEFINER e search_path. O escritor
dedicado deve revalidar o par atestado e candidato byte a byte sob as
travas da reserva, possuir apenas os privilégios de inserção/consulta
necessários, e não ser dono nem superusuário. A execução normal não pode
forjar o vínculo de adoção, mudar uma adoção nem executar DDL sobre seus
objetos.

Antes de habilitar qualquer adoção, a separação deve ser exercitada em
banco descartável com ambas as identidades reais de conexão, verificando
SQL direto, SET ROLE, ALTER TABLE DISABLE TRIGGER, DROP/CREATE OR REPLACE
FUNCTION, acesso entre empresas, repetição, rollback e concorrência. Também
é necessário testar bootstrap/migração/reinício sem restituir propriedade
ao papel comum e verificar faturamento ordinário e Estúdio; a implantação
de produção é uma etapa distinta. Até lá a proteção de 0012 permanece
exatamente como está, nenhum candidato autoriza entrada fiscal e nenhuma
reserva física é consumida. Não há credenciais, mudanças de papéis ou
banco de produção nesta etapa.

**Laboratório de privilégio (sem implantação).** O teste
`tests/test_promocoes_papeis_lab.py` cria um banco e três papéis de login
aleatórios, exclusivos e descartáveis, aplica a migração Fiscal 0012
inalterada sobre dependências mínimas sintéticas e fecha/remove apenas os
recursos que criou. O ERP recebe leitura da reserva e INSERT fiscal
ordinário; o escritor do laboratório pode reservar número, mas não
lançar documento. O teste exige conexão com identidade real (session_user
e current_user), recusa SET ROLE ao dono, DDL, alteração de funções,
desabilitação de triggers, TRUNCATE e objetos temporários/sombreados;
verifica imutabilidade, reserva de número, emissão ordinária e rejeição
do brinde no emissor comum. A consulta da reparação legada confirma que
ela selecionaria a tabela para devolver a posse ao ERP, sem executá-la.
O teste também distingue RLS sob contexto declarado de autenticação
efetiva da empresa: GUCs continuam controláveis pelo runtime e não
autenticam identidade. Não há escritor de adoção, migração de papéis
ou autorização de consumo. Validação em PostgreSQL real via CI é
obrigatória; resultado sintético/SQL incorporado não equivale a isso.

**Ensaio com instalação real e pré-verificação.** O segundo teste do
laboratório usa dois objetos Settings exclusivos e efêmeros (migrador e
executor), com banco aleatório e sem modificar settings globais. Passa
somente Settings do migrador a `db.bootstrap` e `install_all`, aplica
migrações reais, cria objeto administrativo sintético e repete o
bootstrap/reparo e instalação. Confere que a posse de tabelas e funções
fiscais, Studio e do objeto reparado permanece no migrador. O executor
recebe somente o conjunto de DML/leitura usado pelo ensaio, não uma
política completa do ERP; registros ordinários são rascunhos locais.
O teste chama a primitiva real `studio._ddl`: no migrador a operação
sintética é registrada; no executor não tem DDL e a transação não deixa
mudança ou registro. Isso identifica uma incompatibilidade real da
arquitetura atual do Estúdio, não comprova seu uso completo pelo executor.

A função experimental `db_papeis.verificar_executor_brinde` é somente
leitura, sem chamada no startup nem no emissor. Verifica identidade real,
ausência de associações a outros papéis e privilégios de criação/TEMP,
resolução canônica de esquemas, RLS e propriedade das duas tabelas,
nega gravação da reserva ao executor comum e identifica as duas
guardas de 0012 habilitadas sob dono separado. Concessão indevida deve
falhar fechada. Não é verificação criptográfica do corpo da função nem
atestado de origem da sessão. O ensaio exige PostgreSQL real e ainda
não autoriza implantação. Em uma solução de produção a credencial
migradora nunca estará no processo do ERP; operações de DDL do Estúdio
precisarão de canal independente, validação estrutural restrita,
autorização e auditoria. Não conceder novamente a posse ou SET ROLE ao
runtime para manter a compatibilidade do Estúdio.

### Cota offline preparada (ainda sem entrega ao caixa)

Catálogo 0032 e `mooduo_pos_retail.promocoes_offline.preparar` acrescentam
a preparação de uma cesta exata a partir de venda em andamento, caixa e
sessão da empresa ativa, sem cliente, cupom, desconto legado ou brinde e
somente com forma dinheiro ativa. O adaptador usa os itens e os preços
do servidor (não valores fornecidos pelo navegador), sem alterar a venda,
gerar cobrança ou movimentar estoque. A reserva usa o ledger e a mesma
trava transacional das campanhas conectadas; o identificador offline é
separado das referências normais. Uma cesta com UUID distinto não pode
reservar novamente a mesma venda. O prazo é limitado a 30 minutos e ao
primeiro encerramento entre as regras aplicadas, sem fallback de preço.
Retry idêntico devolve a mesma reserva, e divergências são recusadas.
Cota vencida continua comprometida: o servidor não sabe se houve
pagamento desconectado. Transições normais, edição de consumo e exclusão
são bloqueadas por serviço e triggers, preservando histórico e cota.
Essa proteção não resolve a propriedade do ERP sobre objetos PostgreSQL
descrita acima.

Não foi criada rota de emissão de voucher nem alteração do navegador.
O resultado interno sempre informa `permite_cobrar_offline=False`.
Antes de oferta efetiva, falta emissão assinada **após commit**, identidade
e registro durável por terminal, proteção de replay em abas/dispositivos,
verificação local de vigência com relógio confiável, resgate transacional
da cesta exata e conciliação financeira/estoque/fiscal na sincronização.
Não liberar cota apenas pelo vencimento nem reaplicar promoções de
cadastro alterado depois de o cliente pagar. Cestas variáveis, outros
meios e cotas distribuídas exigirão política própria de admissão.

### Candidato offline assinado após commit

Catálogo 0033 armazena somente um candidato de voucher por uso, imutável,
associado à reserva, administrador, fingerprint, bytes canônicos, hash,
assinatura Ed25519 e prazo. RLS exige administrador vinculado e autoria na
inserção. O guard confere identidade/estado/hora/hash da reserva; não é
verificação criptográfica no banco. O emissor privado do PDV usa conexão
independente autocommit ociosa, transação de topo com commit síncrono,
vínculo ativo, releitura da venda, sessão, forma e campanha, e trava da cota.
Uma reserva não comprometida antes da conexão não pode ser lida nem
assinada. Recompõe impressão (inclui o custo, sem publicá-lo) e confere
cada desconto com o ledger e os totais exatos, assina bytes limitados no
domínio exclusivo v1 e só retorna o candidato depois de COMMIT. Retry
verifica a assinatura existente e todos os compromissos, inclusive autor
e chave, sem substituir bytes. A expiração não libera cota.

Chave distinta do fiscal, ambiente desabilitado por padrão, segredo RAW
de 32 bytes em arquivo exclusivo do processo futuro (POSIX, 0400/0600,
sem symlink), chave pública fixa na implantação. Nenhuma credencial real
ou processo foi ativado. Verificador JS isolado, não carregado pelo PDV,
reaplica WebCrypto Ed25519 na mesma sequência de bytes, chave/identidade,
cesta e totais esperados, data/hora UTC no instante de referência informado;
não trata relógio local como evidência. Testes usam chaves efêmeras e
interoperabilidade Python/Node, sem cobrança nem documentos fiscais.
O candidato sempre tem `permite_cobrar_offline=False`.

A integração de verdade precisa de uma fonte de tempo independente e
confiável enquanto desconectado, registro local durável e consumo único
por terminal (replay/cópias/abas), vínculo de dispositivo, conciliação
sem reprecificar e guarda de aplicação independente. A separação de
propriedade de banco segue pré-requisito: o ERP proprietário não pode
ser tratado como fronteira de segurança. Não existe rota publicando o
voucher; nenhum candidato autoriza receber pagamento ou movimentar estoque.

### Registro local de candidato (laboratório)
O módulo `pdv_promocao_registro.mjs` permanece isolado, sem importação pelo
caixa ou service worker. Usa um banco IndexedDB próprio, sem mexer na fila
`mooduo-pdv`. A assinatura, identidade, cesta e intervalo são revalidados
antes de qualquer escrita sobre cópia dos argumentos. UUID é chave primária;
uso e venda/empresa têm índices únicos. Registro idêntico é idempotente;
mudanças de terminal, chave, bytes, assinatura ou identidade são recusadas.
Transação readwrite com durabilidade strict retorna somente após oncomplete,
serializando disputas de duas abas. Uma única transição monotônica
registrado → em_reconciliacao demonstra a reserva local de tentativa; não
há reset, liberação de cota ou baixa de pagamento. Após interrupção, nova
tentativa requer conciliação, não repetição.

Essa persistência é local ao perfil/origem. Não prova identidade de
dispositivo nem tempo, não resiste a limpeza/cópia/alteração por scripts
com privilégios da origem, e não pode ser usada como autorização de
cobrança. O sistema ainda precisa de evidência independente desses fatos,
conciliação server-side da venda e decisão segura em caso de perda do
registro local. Todos os retornos mantêm permite_cobrar_offline=false.

Teste de navegador sintético: `MOODUO_TEST_CHROMIUM=/caminho/chromium
pytest tests/test_promocoes_offline_voucher.py -k registro_indexeddb`
(requer Playwright e Chromium próprios de teste). Duas abas disputam
registro e tentativa, a conexão aborta após add, persistência relaxed é
recusada e reabertura do perfil preserva o estado. A origem é interceptada
pelo teste; nenhum endpoint real é acessado. Sem o executável de teste
configurado, esse teste específico é pulado, não substituído por mock.

### Triagem de alegação de venda desconectada
Catálogo 0034 vincula uma alegação imutável e pendente ao candidato
comprometido (empresa/uso, uuid_local e venda únicos por empresa). Função
interna, sem rota e desabilitada por padrão. Usa conexão própria com
commit síncrono, administrador ativo vinculado, mesma trava de cota, releitura
do candidato e recomposição integral do snapshot/ledger no instante da
emissão assinada, não no momento atual nem no horário declarado pelo
terminal. Assim uma alegação tardia pode ser registrada para conferência
sem recalcular preço, desde que os bytes e valor em centavos coincidam.
A hora de recebimento é atribuída pelo PostgreSQL; hora e terminal
declarados permanecem **não comprovados**, inclusive dentro da vigência.
Retry idêntico retorna o mesmo recibo; divergência é recusada sem
sobrescrever a anterior. RLS e guard reforçam vínculo e imutabilidade,
não verificam a assinatura no SQL nem corrigem propriedade dos objetos.
Sem prova independente de tempo, terminal e venda, não há pagamento,
lançamento fiscal, movimentação de estoque, consumo/liberação de cota
ou alteração da fila antiga. Não expor como autorização.

### Fronteira planejada de DDL (sem execução)

O Studio atual chama `create_model`, `add_field`, `install_module` e
`_ddl` na mesma transação do ERP; remoção e reinstalação também podem
ler SQL/metadados históricos. Apps e a instalação por empresa chamam
`instalar_modulo`, que resolve `a_instalar` e executa migrações em arquivo;
`install_all` é uma operação mais abrangente de implantação. Nenhuma delas
pode receber a credencial de dono na conexão comum. `is_developer`
aceita contexto de sistema e consulta uma tabela da sessão: não serve como
autenticador independente do canal DDL. DDL é global à instalação, mesmo
quando a tabela resultante tenha RLS por empresa.

O contrato experimental `mooduo/ddl_intencao.py` gera apenas uma revisão
canônica inerte. A primeira lista de operações é criar modelo próprio
(escopo empresa), adicionar campo escalar ao modelo do mesmo módulo,
e instalar módulo nativo previamente permitido com todas as dependências
na ordem apurada. Recusa SQL, nomes fora do namespace, alteração de núcleo,
expressões, relacionamentos, defaults, índices, importação e remoção.
A política de revisão é fornecida por um operador independente, não pelos
dados enviados pelo ERP; incorpora instalação/ator, identidade do artefato,
hash de estado protegido, ordem completa, UUID e validade curta. Uma
assinatura Ed25519 do operador sobre bytes canônicos e domínio separado só
serve para conferir a revisão exata, reavaliada contra estado atual. Não
assume que o objeto ContextoRevisao ou uma GUC autentique a origem.

Próxima etapa do canal: construir a fonte independente desses valores
(inclusive inventário real, perfil e `a_instalar`, digest do código
imutável, ACLs, ator e sessão administrativos), proteger tabelas de
metadados Studio/instalação contra DML do ERP, separar conexão do dono
do processo comum e verificar novamente sob trava. Um executor terá que
consumir o UUID uma única vez em transação com resultado e auditoria
duráveis protegidos, inclusive disputa/retry, e construir somente DDL
de código confiável; nunca chamar `_down` sobre strings do banco nem
executar código/ligações de metadados não confiáveis. A prova de assinatura
sozinha não consome nonce. Este módulo não oferece execução, fila, rota ou
chave privada. `executavel=false` é invariável. Não muda rotas, ACLs,
credenciais, schema, Studio, instalação ou fluxo fiscal atuais. Testes
sintéticos cobrem o contrato e substituição de contexto/chave/estado/ordem.

### Fonte de metadados DDL (laboratório)

`ddl_estado.capturar_contexto` prepara o snapshot apenas em conexão nova
do proprietário da instalação, autocommit ocioso, sem pool comum.
Transação REPEATABLE READ READ ONLY, caminho canônico e identidade DB
verificados; recusa papel comum com associação, DDL/TEMP ou flags
privilegiadas. Inventário fechado de 15 tabelas Studio, três tabelas
da instalação, usuário/vínculos e duas sequências; cada objeto deve ser do
dono e sem DML efetivo do ERP, inclusive grants por coluna/uso de sequência.
Novos metadados exigem revisão explícita do inventário. O ator externo
deve estar ativo e ser administrador desenvolvedor no DB protegido;
isso não autentica a sessão do ator. Sem ler senhas ou tokens, o hash
cobre metadados Studio (exceto conteúdo de auditoria), estado de instalação,
flags e vínculos do ator, campos físicos dos modelos registrados e a
ordem nativa de instalação solicitada. O histórico SQL entra somente
como digest, nunca como instrução. Não retorna as linhas de metadados.

Teste em instalação descartável por dois logins reais: cria ator e
modelo por código nativo de fixture, verifica igualdade da leitura e
mudança de hash por metadado alterado, recusa sessão comum inclusive com
GUC declarada, DELETE de todos os metadados, sequência e alteração de
permissão, recusa grant indevido por coluna e objeto não previsto.
Nenhum grant/schema novo de produção. A política integral do ERP ainda
precisa ser desenhada: como modificar usuários/cron por canais separados,
autenticar operador independentemente, atestar código/manifests imutáveis
e schema físico e proteger os demais dados/ACLs. O snapshot é só uma
leitura consistente e não trava a futura execução; não é autorização
nem serialização de alterações. O digest de release continua declarado
pelo operador. Ainda não existe executor, recibo operacional de consumo ou API.

O ensaio de revisão não reutiliza o login da instalação. A migração
Entrada 0013 cria a tabela temporária `_cfop_padrao` com ON COMMIT DROP:
o objeto é removido, mas o namespace temporário da sessão instaladora
pode sobreviver até o fechamento da conexão. O laboratório verifica
essa condição no PostgreSQL real, exige rejeição da sessão instaladora
e abre nova conexão de login para a revisão. Mantém o caminho de
resolução canônico estrito, sem limpar ou aceitar esquemas extras.
A instalação integral inclui o módulo Studio `mooduo_x_cfop`, criado
pela migração Entrada 0004; o snapshot deve capturá-lo ao lado do
módulo sintético de revisão, sem filtrar os metadados nativos.

### Canal de marketplace na versão atual

Auditoria do repositório: apenas PDV, Vendas e E-commerce possuem
adaptador operacional de promoções. O módulo 99Food
(`mooduo_food99`) tem cliente de API para consulta/estado de pedidos
e webhook que guarda eventos em quarentena, sem ingestão de vendas
nem integração de campanhas/preços. Entrega 99 é transporte, não
marketplace de preço. Não há adaptador de campanhas de marketplace
publicável no código atual. A simulação pura conhece o identificador
`marketplace` como possibilidade futura; a persistência operacional
recusa esse canal antes de consultar a conexão, calcular preço ou
reservar cota. Não criar botão, endpoint externo, desconto retroativo,
estoque ou cobrança com base em evento de plataforma sem contrato de
preços e homologação da integração. O teste
`test_promocoes_canais.py` exige essa rejeição explícita.

### Recibo de revisão DDL no laboratório (sem execução)

O contrato de revisão assinada e a leitura de metadados agora têm um
ensaio de consumo único. Somente nomes descartáveis
`mooduo_test_papeis_<16 hex>` com logins correspondentes podem criar
`ddl_revisao_recibo_lab`, fora de qualquer migration, rota, pool,
bootstrap ou configuração produtiva. O login comum não tem DML, leitura,
grant de coluna ou ownership de recibos. A função verifica identidade
do login do dono, catálogo/ACL e estrutura da tabela, trava recibos e
inventário de metadados em ordem fixa, reconstrói a revisão na mesma
transação, usa relógio do banco e verifica assinatura antes de inserir
o digest. Repetição idêntica retorna `ja_registrado`; nonce com outro
plano, assinatura divergente, estado alterado, lock conflitante ou
sessão comum não introduzem um recibo. O recibo é **inexecutável**;
não cria campo, modelo ou módulo, não modifica guarda fiscal e não
autoriza a adoção do documento de brinde. O laboratório não autentica
a identidade do operador, não atesta o artefato ou esquema físico
integral nem a compatibilidade completa do ERP com segregação.
Validação real exige CI PostgreSQL, incluindo disputa entre logins
independentes e tentativa de gravação por papel comum.


### Pisos cumulativos e alerta de sobreposição

O motor conserva em cada linha o maior piso unitário de campanhas cuja
redução foi efetivamente aplicada, inclusive margem mínima calculada sobre
custo histórico disponível. Uma campanha posterior acumulável não pode
reduzir abaixo desse piso; é recusada integralmente e não consome sua
cota. Campanha recusada não impõe piso às seguintes. A igualdade ao piso
continua válida. A cotação e a reserva utilizam o mesmo motor.
Ao liberar pela ficha, o aviso nativo informa potenciais sobreposições
de campanhas liberadas com período, canal e produto/categoria atuais
em comum. A leitura é limitada à empresa ativa; o aviso é conservador,
não garante que condições e cotas sejam simultaneamente atendidas.
A lógica de prioridade permanece inalterada. A matriz de aceite está em
[`Promocoes_Aceite.md`](Promocoes_Aceite.md).

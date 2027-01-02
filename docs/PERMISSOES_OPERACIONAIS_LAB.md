# Permissões operacionais — recorte de laboratório

O cadastro de grupos de acesso existente é a fonte: a coluna opcional
codigo_operacao dá um identificador estável a um grupo do sistema. Não
cria outra relação usuário/grupo, não atribui grupos automaticamente e
não modifica direitos existentes. A regra de banco impede grupo de
liberação de se tornar padrão para novos usuários.

O catálogo contém 128 liberações propostas em 26 addons técnicos. Ele
não é um recurso habilitado. A disponibilidade deve filtrar instalado
e habilitado na empresa, sem apagar associações ao desinstalar/desligar.
Direitos CRUD e regras de registro continuam independentes das ações.
A UI será baseada no formulário e grupos existentes.

Apenas duas operações têm pontos de validação inicial: retirada de item
e redução de quantidade na camada de ORM de venda no PDV. A policy de
laboratório exige usuário ativo, empresa ativa autorizada, módulo
instalado/habilitado e grupo efetivo ativo. Não usa o fallback permissivo
do legado. O administrador global passa apenas nessa empresa, não em
módulo desativado. Um usuário do portal não é um operador de PDV.
Não concede direitos a atores sem identificação. Herança percorre apenas
grupos ativos e é consultada no momento da decisão.

A opção MOODUO_ACESSO_OPERACIONAL_LAB=1 é estritamente para banco
descartável mooduo_test*. NÃO habilitar fora do laboratório, nem dar
merge parcial para disponibilizar como segurança completa. A migração
não cria grupo em produção; a preparação grupos_do_lab exige esse
modo explícito. Os pontos normais mantêm o comportamento legado.

Pendente: prova PostgreSQL integrada, rastreio de exclusão/redução,
controle de mutações por outras superfícies, offline e conciliação,
aprovação de supervisor, limite e liberação explícita de descontos,
proteção de custo/margem e derivados de todos os canais, matriz de ACL
por modelo e regras por registro, tela aprovada e grupos iniciais com
migração e comparação de impacto. O catálogo enumera requisitos, não
direitos funcionais já suportados. Nada deve alterar produção nesta
etapa.

## Rastreio de retirada e redução (segundo recorte)

A camada ORM do laboratório trava a venda antes da linha e relê a
quantidade antes de autorizar; um objeto antigo não pode transformar
uma redução em falso aumento. A mutação e seu registro em
`pos_auditoria_item` são executados no mesmo savepoint, inclusive para um
lote. O histórico preserva os IDs da venda, item, produto, empresa e
operador, valores antes/depois e horário do banco. A exclusão de item
não elimina o histórico. RLS limita as empresas e gatilhos impedem
UPDATE, DELETE e TRUNCATE de rotina. Não é prova contra administradores
com capacidade de remover gatilhos ou modificar o banco.

O motivo opcional pode ser recebido pelo serviço/ORM (3–255 caracteres);
nenhum motivo humano é inventado quando não foi fornecido. A coleta
obrigatória pelo checkout, autorização de supervisor, testes concorrentes
com duas conexões independentes, sincronização/offline, descarte e
operações SQL externas continuam pendentes. Não há interface de
consulta, e a tabela não integra o catálogo de modelos/exports.
Nenhuma alteração na política legada na ausência do opt-in.

## Descarte explícito e retenção (terceiro recorte)

No laboratório, venda com itens só pode ser descartada pelo direito
`pdv.descartar`. A venda/itens permanecem registrados e o snapshot
`pos_auditoria_descarte` guarda estado, número de linhas e subtotal,
operador, empresa, motivo se informado e horário. O estado descartado
não pode voltar a rascunho nem receber novos itens. A inclusão usa a
mesma trava da venda que o descarte e a alteração de quantidade.
A retomada automática exige que o rascunho continue vazio sob essa
trava, inclusive se o operador puder descartar vendas manualmente.
O teste adicional usa duas conexões independentes com leitura antiga
para tentar reduzir sem direito. Não processa cobrança nem documento fiscal.
A disputa com finalização e o bloqueio de todas as entradas offline/SQL
ainda precisam de prova separada. Nada disso ativa a política em produção.

## Estado atual do laboratório (26/12)

Cinco operações do recorte PDV estão conectadas: retirar item, reduzir
quantidade, descartar venda, conceder desconto manual e autorizar
componente acima do limite da empresa. O desconto é comparado antes e
depois com a trava do cupom, inclusive efeitos indiretos de preço,
quantidade, remoção e desconto fixo. Há trilha append-only, reversão
atômica, teste de dois clientes PG e autorização cumulativa com a regra
nativa de supervisor e teto individual. A autorização de outro operador
sobre a sessão, justificativa obrigatória, desconto automático,
sincronização/offline, preço sem desconto e fechamento completo não estão
validados. A suíte integrada deste recorte no SHA 42b7359 passou; isso
não ativa nenhum direito em produção.

## Mapa de custo, margem e dados derivados

A seguir, inventário de superfícies encontrado no código do SHA
42b7359. **É uma etapa de planejamento e teste puro, não uma garantia de
sigilo nem uma lista exaustiva de desvios.** Não adicionar ver/alterar
custo e margem às operações conectadas até provar entrada/saída,
regra de registro, caminhos indiretos e continuidade contábil.

| Superfície | Fonte concreta / dados | Tratamento e prova pendente |
| --- | --- | --- |
| Produto | `mooduo_catalogo/campos.py`: valor_compra, custo_medio_compra, valor_compra_anterior, CUSTO_DEPENDS, custo_varejo/atacado, margens; `models.py` price_margin | Projeção autorizada por campo; bloquear alteração explícita sem direito. Preço de venda comum; formação de preço automática preservada. |
| ORM | `orm/model.py`: _select lê t.*, _records, read, __getattr__, _wrap, _order_sql, sum_of, search_count, create_batch/write, _run_vals_hooks | Não basta filtrar read(): projeção de saída, filtro/ordem/grupo/contagem/soma, alterações explícitas antes de hooks; nunca alterar snapshot usado por cálculo interno. |
| XML/Studio | `orm/safe_api.py` SafeRecords._safe_get/_mapped, domínio; `mooduo_studio/models.py` campos personalizados e related | Avaliar origem/dependências transitivas. Campo calculado, relacionado, campo não revisado e expressão sem prova não podem ser expostos como seguros. |
| Telas | `web/records.py` list_page, _form_ctx, form_create/form_save, extras_produto, api_relacao, etc.; `web/renderer.py` ; `views/catalogo_views.xml` | Filtrar campos do XML e dados enviados até HTML/JSON, searchview, Kanban mobile, painel, relações e sugestões. Não somente esconder em CSS: metadados, requests e respostas também. |
| Consulta relacional | `web/records.py` consulta com parâmetro preco (verifica existência, não sensibilidade), extras_produto, busca relacional | Lista positiva de preços de venda e autorização na API de relação, sem valor de custo em HTML/JSON, sem filtros inferenciais. |
| Exportação/importação | `web/io_dados.py` arvore, indice, campos_importaveis, baixar_exportacao, _paths, _precarregar, _celula, importar_linhas | Conferir cada segmento de caminho relacional, modelos antigos, CSV/XLSX e importação; negar campos proibidos no servidor antes de ler/gravar. |
| Relatórios comerciais | `web/relatorios_listas.py` _compra_produtos_precos, _cat_precos e valorização saldo × custo | Separar preço de venda e dados econômicos; seleção antiga, PDF em aba nova e URL direta sem vazamento. |
| Painéis | `web/painel_comercial_executivo.py` _cmv, cards margem, gráficos produto/categoria e filtro com_cmv; `web/painel_modulos.py` | Não emitir texto, total, série, tooltip ou drilldown do CMV ou da margem sem direitos necessários. |
| MCP | `mooduo_mcp/catalogo.py` CAMPOS/ler inclui valor_compra; _validar, propor, o_resultado, obter/decidir; consultas.py / registro.py | Checar ator da conexão atual e revisor separadamente, autorização em schema/execução, histórico/preview da proposta, revalidação de aprovação após revogação. Não gravar ou retornar custo indevido. |
| Compras/entrada | `mooduo_fatura/models.py` compra.item.preco_unitario e totais; `mooduo_entrada/models.py` entrada.item.valor_unitario, valor_total, custo_unitario, margem, frete, créditos, impostos/calculo/adicionais JSON; `entrada_web.py` e importacao.py | Alias econômico: bloquear acessos de vendedor a compras/entrada e relatórios, validar perfis que realmente precisam dos documentos, sem comprometer importação fiscal. Não assumir que direito comercial substitui ACL fiscal/contábil. |
| Estoque/CMV | `mooduo_entrada/models.py` estoque.movimento.custo_unitario; `mooduo_financeiro/custo.py` custo_medio + fallback produto; `mooduo_fatura/estoque.py`, `mooduo_financeiro/lancamentos_auto.py` | Manter cálculo/lançamento legítimo em contexto interno estreito e verificar igualdade de valores, saldo e impostos. Separar valor de mercadoria de quantidade. |
| Financeiro | `mooduo_financeiro/dre.py` _movimento/montar, linhas CMV e lucro; relatorios.py, razão/contas, `mooduo_fatura/models.py` documentos de entrada e compra | ACL de contabilidade independente, agregados e razão podem revelar custo; não destruir documento nem impedir contabilização legítima. |
| Sync/PDV offline | core.produto tem _sync_publish=True; outbox/sync, caches de dispositivo, exportação local e restauração | Inventariar payload/armazenamento e atores em serviço. Política online não protege dado local já entregue. Não ativar até testar revogação offline e minimização. |

Contrato inerte em `orm/politica_custo.py`: classificação positiva apenas
dos campos do produto já revisados, desconhecido/customizado não
autorizado, não propagar objetos aninhados, projeção não muta snapshot
interno, operações de filtro/ordem/agrupamento/soma/exportação com a mesma
autorização da leitura. Os campos de custo calculados não são editáveis.
Editar custo não concede leitura. Margem e preço juntos permitem recuperar
o custo; por isso margem requer os dois direitos de leitura, e sua edição
também exige alteração de custo. O direito de preço e os limites
operacionais serão tratados em etapa própria. Nenhuma rota usa esse
contrato ainda; não é substituto de ACL e autoridade real do ator.

Próximos ensaios: dados sintéticos com custo conhecido (não zero) e dois
CNPJs, perfil vendedor, gestor com leitura de custo, gestor de margem,
operador com escrita de custo sem leitura; checar formulário/listagem,
consulta direta de preço, domínios e agregação, exportação relacional,
MCP, proposta e revogação de permissão, estoque e fechamento contábil.
Provar que HTML/JSON/XLSX/PDF não contêm valor nem mecanismo de inferência
e que cálculo interno continua produzindo exatamente o resultado anterior.
Nenhuma alteração de layout ou publicação neste recorte.

### Primeiro recorte de integração: seletor

Em modo lab, as rotas de seleção de produto e busca relacional usam
apenas campos de busca revisados (nome, SKU, GTIN). Faceta explícita
fora da lista é negada; domínios de origem são confrontados com uma
lista positiva e nós não revisados são bloqueados. No seletor de grade,
o parâmetro `preco` recebe somente preços de venda nativos ou
`valor_compra`, este último sujeito à liberação específica do
laboratório e à empresa de origem do registro. A seleção de produto
compartilhado continua podendo oferecer preço de venda, não custo
de outra empresa ou de origem global. Não retorna custo/margem,
campos arbitrários ou campos customizados por esse parâmetro.
O mecanismo de criação/consulta dos grupos parciais está separado de
`CONECTADAS_NO_LAB`, sem declarar esta operação funcional globalmente.
A autorização e revogação são verificadas na sessão corrente, com ACL
do modelo e RLS normais. A interface existente e o legado fora do
opt-in permanecem intactos. O teste de integração usa dois CNPJs
sintéticos e verifica dados compartilhados, rejeição, revogação e que
o custo persistido não sofre alteração. A execução PostgreSQL/HTTP
depende do CI. Não confundir este recorte com proteção completa:
list/form, exportação, filtros avançados, relatórios, MCP, custo
indireto e demais entradas ainda estão pendentes.

### Segunda fronteira de consultas: ORM tipado e API JSON

No opt-in lab de `core.produto`, a consulta de domínio, contagem,
ordenação e soma confronta campos com a classificação positiva, antes
de combinar as regras nativas. Campos desconhecidos/customizados
e Raw do chamador não são aceitos; regras internas de registro
continuam independentes. Uma consulta de custo ou margem autorizada
é adicionalmente restringida à empresa de origem ativa; produto
compartilhado não interfere no total/ordenação econômica. `read()`
projeta uma cópia de saída, reconsulta a origem persistida e revogação
do direito, sem modificar `_records` usados por cálculos internos.
A API JSON `/api/produtos` já usa esse método. O diagnóstico bruto
`/api/outbox` fica indisponível no lab até revisão dos payloads de
sincronização; o transporte de sync não foi alterado. Os direitos
parciais de custo e margem são explícitos e não fazem parte das cinco
operações globalmente conectadas. Margem exige ambos. Teste integrado
verifica duas empresas, contagem/ordem/soma, revogação no recordset
existente, dados de cálculo preservados e consulta HTTP. Sem integração
de atributos/descriptors, `_records` em templates, escrita explícita,
agrupamento SQL especial, exportação, relatórios, MCP e demais canais.
Não considerar essa fronteira suficiente para habilitar em produção.

### Terceira fronteira: entrada explícita no ORM do produto

O laboratório verifica cada campo enviado a `create_batch` e `write`
antes dos hooks. O direito parcial de alterar custo não concede leitura;
alterar margem exige também as duas leituras. A entrada não pode criar
produtos globais nem mudar sua origem; a edição trava a seleção na
empresa ativa e relê os registros antes da formação de preço. O lote
usa savepoint, inclusive se algum registro ou hook falhar. O custo
introduzido por hook também exige alteração autorizada, mas o cálculo
nativo pode recalcular margem após mudança legítima de preço/custo.
A API de criação em lote preserva a projeção de saída. Ensaios PG/HTTP
com dois CNPJs, revogação, lote e cálculo precisam passar no CI desta
revisão. Não cobre SQL privado, sincronização, grades externas, ações
automáticas, toda a formação de preço nem operações de custo em outros
modelos. Não é direito globalmente disponível, nem autorização de
publicação. Não altera a interface ou o modo legado.

### Quarta fronteira: Lista, Kanban e busca de produtos

No laboratório, as arquiteturas resolvidas de lista/cartões são podadas
por permissão, sem alteração do XML persistido. O template recebe
objetos de apresentação com a projeção de `read()` e o saldo de estoque,
não o snapshot privado. Uma coluna econômica não recebe informação da
origem compartilhada; soma econômica e agrupamento econômico indisponíveis
até existir cálculo de agregação completo e escopado. A busca remove
campos e filtros indisponíveis dos metadados, rejeita parâmetros forjados,
e filtros econômicos válidos continuam passando pela regra ORM de origem.
Favoritos de produtos ficam indisponíveis no lab, sem excluir registros
salvos, até revisão de consultas/nome compartilhados. Não oferecer menu
de exportação, relatórios, painel ou ações de Studio enquanto essas
superfícies não foram verificadas; seus endpoints independentes ainda
precisam de proteção. Formulário, atributos relacionados, imagem, extensões
customizadas e fluxos indiretos permanecem pendentes. Testes integrados
PG/HTTP são necessários para validar renderização, duas origens,
revogação e filtros. Não constitui aprovação de alteração visual nem
autorização para ambiente de produção.

### Quinta fronteira: ficha e formulário incorporado do produto

A ficha, o novo registro e a janela incorporada recebem a mesma
arquitetura nativa recortada por leitura, alteração e origem ativa. O
template não recebe o recordset privado nem os valores não revisados;
o custo visível sem alteração é somente leitura, e alterar custo sem
ler continua possível na API/ORM, não se oferece edição cega pela ficha.
O POST revalida a arquitetura e recusa campos ausentes/proibidos, em
vez de ignorá-los ou comparar o valor oculto. Só entradas explícitas,
incluindo marcador de presença do checkbox, são processadas; demais
campos persistidos não são apagados. O retorno de erro não reflete
campos não autorizados; a ficha usa private/no-store. Logs brutos,
devtools, chatter, imagem, grades, relações exceto identificação da
empresa e widgets/ações externos ficam fora do recorte, não são
anunciados como protegidos. A imagem de produto na rota direta
também não é entregue no lab até revisão. Endpoints de relatórios,
exportação, automações, MCP e outros modelos ainda precisam de prova.
A política parcial não deve ser habilitada em produção.

### Sexta fronteira: exportação de produtos

CSV/XLSX, seleção de IDs, busca e modelos salvos usam a mesma lista
positiva de campos escalares de produto e as permissões atuais. Caminhos
customizados, relações e subcampos não revisados não são oferecidos nem
aceitos em POST. Em outros cadastros, os subcampos de uma relação direta
com produto não estão disponíveis no laboratório (o nome nativo do
produto na relação permanece). Isso não cobre os custos próprios de
outros modelos. Se houver coluna econômica, a busca limita a origem à
empresa ativa; uma seleção explícita incompatível é recusada inteira.
O exportador usa projeção `read()`, nunca o snapshot de cálculo de
produto. Modelo salvo com campo atualmente proibido não é mostrado nem
sobrescrito por nome; permanece armazenado para posterior revisão e
liberação. O menu nativo de exportação recebe os metadados permitidos,
a importação de produto fica indisponível também na rota direta até
revisão de escrita e erros. Não constitui revisão dos relatórios,
Studio, MCP, custos de compras/estoque ou contabilidade, nem liberação
para produção.

### Sétima fronteira: código e expressões do Studio

No laboratório, o sandbox permite apenas campos escalares públicos já
revisados do produto, inclusive quando o recordset aparece via relação
de outro modelo. Atributo, índice, mapped, iteração, conversão em texto,
busca, contagem e ordem não recebem o snapshot econômico. A leitura
econômica do Studio fica indisponível mesmo para quem tem os grupos de
leitura direta: um cálculo, log ou ação pode guardar uma informação
derivada em outro campo sem preservar sua origem ou classificação.
Leitura e alteração nativas de custo continuam independentes. Ações
declarativas também validam os campos antes de comparação ou escrita;
pré-domínios, domínios de execução, condições de disparo, cron e campos
temporais de regras de produto passam pela lista positiva. Reenvio do
produto pelo Studio fica bloqueado até revisão de sincronização.
Dependências relacionadas explícitas de novo campo são verificadas antes
do DDL, e autocompletar do editor não oferece campos indisponíveis.
Ainda não se revisou a origem de valores customizados já persistidos
em outros modelos, histórico de execução/logs, cálculos externos,
relatórios, API MCP ou custos próprios de compras/estoque. Nada disso
constitui liberação global de permissões nem mudança em produção.

### Catálogo MCP (recorte)

- O token continua vinculado ao usuário real e à empresa; a busca por SKU/nome
  é da origem ativa. A leitura usa a projeção autorizada de `read()`, omitindo
  campos não revisados e custo sem autorização atual (não retorna zero).
- Propostas de produto só declaram e aceitam campos comuns já revisados.
  Custo e observação interna não são aceitos, mesmo por um operador com
  leitura/alteração direta, pois a prévia persiste dados antes/depois.
  Verifica-se também a conexão atual antes da criação.
- Prévia histórica com campos econômicos/não revisados fica indisponível
  inclusive na decisão direta; não se apaga a proposta antiga. O importador
  CSV MCP e a revisão de lote correspondente ficam suspensos no laboratório.
  A publicação de loja, fotos, ferramentas de outros modelos e outros
  relatórios não estão certificados por esse recorte.
- O ensaio HTTP de PostgreSQL usa dois CNPJs fictícios, token real do teste,
  revogação dos grupos, histórico anterior ao opt-in e aprovação de alteração
  de nome. Não usa credenciais de produção nem executa publicação.

### MCP genérico: projeções de leitura revisadas (recorte adicional)

- A resposta de busca/leitura de `core.produto` registrada por metadados usa
  a projeção econômica atual de `read()`, em vez de ler atributos internos
  diretamente. Só campos marcados e presentes na projeção são serializados.
  A revogação de custo/margem vale mesmo se a ferramenta continuar registrada.
- A mesma fronteira é aplicada aos modelos com projeção de leitura já
  definida em `custo_estoque_lab`, `custo_compras_lab` e `custo_entrada_lab`.
  Somente campos registrados e retornados pela projeção; se a releitura
  não devolver a identidade original, nem o ID será exposto. A consulta
  fixa de documentos continua bloqueada conforme as regras anteriores.
- Testes sintéticos cobrem leitura, busca, origem ativa, concessão,
  revogação e projeção vazia; a fixture integrada adicional usa movimento
  de estoque, item de compra e item de entrada de duas empresas fictícias.
  Não é prova de todos os modelos financeiros/fiscais, relações ou CRUD
  genérico. Escrita dos contratos e os canais ainda não projetados precisam
  de revisão. Nenhuma permissão é ativada fora do laboratório.
- A sincronização com a validação de saldo da main mantém o livro restrito
  a serviços de origem no laboratório. O caminho privado de registro usa a
  mesma validação de saldo e trava da main; não amplia o fluxo offline.

### MCP genérico: escrita de documentos não revisada

- Somente no laboratório, os modelos documentais cobertos por
  `custo_entrada_lab.MODELOS` (entrada, DF-e, financeiro, bancos, cobrança,
  escrituração, emissão fiscal e frete), além de pedido e item de compra,
  não oferecem criação/edição por metadados MCP. Compras admitem preço,
  desconto, origem e quantidade em CRUD genérico, e o gancho de item pode
  carregar o custo cadastrado; a revisão de comandos de negócio segue
  pendente. A projeção de leitura permanece, sem conceder autorização.
- O catálogo filtrado por ambiente não altera os contratos compartilhados.
  Registro/ativação recusam as operações; ferramentas já registradas
  ficam indisponíveis inclusive com token antigo, preservando seus dados
  e permitindo desativação. A recusa ocorre antes da busca ou mutação no
  executor e não interfere nas ações nativas do ERP.
- Não se certifica escrita de produto, estoque, outros modelos
  nem vínculos genéricos; é uma barreira temporária, não uma liberação de
  permissões. O comportamento fora do laboratório permanece o nativo.

### Relatórios nativos e painel comercial (recorte)

- Lista/registro de produtos com tabela de custo, inventário valorizado e
  relatório de compra por produto com custo cadastral exigem leitura de custo
  antes da consulta e, novamente, origem persistida de cada produto antes do
  cálculo nativo. Um conjunto misto não é convertido em um total incompleto
  nem custo zero: a solicitação é recusada. Estoque mínimo sem valor continua
  disponível. O cadastro resumido com localização/relações não revisadas fica
  indisponível somente no laboratório.
- A ficha de impressão do produto utiliza a arquitetura e a projeção por
  registro da ficha protegida. HTML, PDF, acessos diretos e POSTs usam a
  mesma autorização; seleção inválida, duplicada ou incompatível com o
  recorte atual é recusada. Respostas dos relatórios e painéis não ficam
  armazenadas no cache do navegador. Os menus nativos omitem as opções
  indisponíveis; não há alteração de layout.
- CMV/margem do painel executivo exigem as duas leituras cumulativas,
  inclusive no drill-down direto. A amostra só agrega produtos da origem
  ativa no laboratório; não inclui linhas compartilhadas de outra origem.
  A evolução de custo unitário das compras exige leitura de custo e a
  origem ativa; não retorna série nem simula zero quando indisponível.
- Não certifica preços de compra transacionais, demais totais de compras,
  faturas/linhas contábeis, estoque bruto, entrada XML, relatórios dinâmicos,
  histórico Studio ou os demais módulos. Não alterar o cálculo original
  de CMV/estoque nem ativar política parcial em produção.
- Ensaio PostgreSQL/HTTP usa companhia de QA, estoque sintético sem
  contabilização, produto de outro CNPJ compartilhado, HTML/PDF e
  revogação. Outra prova usa grupos reais e fontes de CMV simuladas para
  testar a exclusão da origem alheia; não substitui uma homologação
  financeira de documentos reais.

### Livro de estoque — fronteira parcial
- `estoque.valorizacao` é um grupo separado e **ainda não é uma liberação global**: nesta etapa, ler/filtrar/ordenar/somar custo registrado de movimentos e imprimir inventário valorizado exige também `catalogo.ver_custo`. O CRUD e as regras de empresa continuam independentes.
- O custo transacional é da empresa do movimento (não do cadastro compartilhado do produto). A consulta econômica restringe a empresa ativa; read reconsulta a ACL e omite o custo nas demais origens, sem substituir por zero. Consulta comum e cálculos internos permanecem intactos.
- Exportação do livro e acesso econômico via Studio ficam indisponíveis no lab até revisão de proveniência; movimentos existentes são preservados. O inventário continua usando seu cálculo cadastral nativo, não é um demonstrativo de custo médio contábil.
- Não abrange entrada manual com preço, XML, compras/faturas, lançamentos contábeis, sincronização, histórico e demais saídas relacionadas. Nenhuma ativação em produção. Testes PostgreSQL e HTTP com duas empresas fictícias e concessão/revogação independentes, sem serviço de geração de documentos ou pagamentos.


### Custo explícito na compra manual
Este recorte acrescentou a proposta independente `estoque.informar_custo` (127 operações à época).
No lab, o serviço de entrada manual e o POST exigem o direito atual do ator
na empresa ativa; o campo é exibido apenas quando permitido. Não concede
leitura de custo, valorização ou alteração de custo cadastral. Não apaga nem
zera custo médio nos lançamentos sem preço informado. O motivo nativo de
compra e a validação do produto permanecem obrigatórios. A API genérica,
escrita direta no ORM/livro, importações, compras e entrada XML ainda não
estão cobertas por esta etapa; não habilitar em produção.

### Escrita direta do livro (recorte de laboratório)

- O ORM público de `estoque.movimento` não permite criar lotes/movimentos
  diretamente nem regravar movimentos persistidos em modo lab, inclusive
  com a liberação de preço manual. O tipo/origem é dado, não autorização.
- Os serviços nativos de NF-e de entrada, fatura, PDV, OS e estoque manual
  registram pelo método Python privado do livro, mantendo o ORM, ACL/RLS,
  ganchos e a transação nativa. O lote não aceita empresa distinta da ativa.
  Não há autorização nova dos documentos desses serviços, ainda por auditar.
- O saldo inicial por importação fica indisponível no lab (incluindo chamada
  direta do serviço), pois o cotejo histórico e a entrada de custo precisam
  de revisão própria. Com a política desligada conserva-se o fluxo legado.
- Não é proteção contra código Python privilegiado, SQL direto ou dono do
  banco; não certifica sincronização nem autorização da entrada/fatura/PDV.

### Relatórios de totais de compra (recorte)

Em laboratório, relatórios nativos de compras por pedido, fornecedor e
produto exigem `catalogo.ver_custo`. A seleção é validada sem fallback
para todo o cadastro, e pedidos/itens devem pertencer à empresa ativa.
Uma grade parcialmente inacessível ou acima de 5 mil linhas é negada,
não tratada como total menor. A impressão baseada em XML personalizável
e a ficha genérica de compra ficam indisponíveis no lab inclusive para
leitores de custo, enquanto dependências relacionadas não forem auditadas.
O botão de impressão XML é ocultado nesse recorte; relatórios nativos
validados permanecem no menu conforme o grupo. Sem alteração de
autorização de list/form/exportação, painel de compras, escrita de preço,
faturas financeiras, entradas e outros canais (ainda pendentes).

### Consulta tipada e read() de compras (recorte)

Pedido/item têm projeção própria com campos comuns revisados; custo
unitário, desconto e totais só são devolvidos com `catalogo.ver_custo`
na empresa de origem ativa. Leitura reconsulta o registro persistido e
as permissões atuais; a busca/ordenação/soma econômica recebe escopo
de empresa. Totais usam cálculo nativo depois de conferir a grade completa.
Não altera atributos internos, snapshots do serviço ou contabilização.
Exportação direta e relação de compra ficam temporariamente indisponíveis;
Studio expõe somente identidade (sem valores/ref/descrições e sem caminhos
relacionados econômicos). Texto livre de origem não é uma classificação de
segredo e não foi analisado. Não abrange list/form/painel, ações genéricas
de compra, escrita, itens de entrada, faturas ou log histórico.

### Lista e Kanban de pedidos de compra

No laboratório, a lista/Kanban nativos mantêm os campos operacionais conhecidos
(identidade, fornecedor, data, situação e referência), projetados antes do
agrupamento e renderização. Campos econômicos e desconhecidos de extensões XML,
somas, pesquisa/agrupamento econômicos não são oferecidos neste recorte, mesmo
se há direito de custo em outros contextos. Relatórios nativos previamente
revisados continuam sujeitos à autorização; exportação permanece negada.
Painel de compras e links de seus recortes são temporariamente indisponíveis
no modo lab até revisão dos agregados. Legado intacto. A ficha, ações por
registro e os demais canais não são cobertos por esta etapa. A flag de
laboratório não autoriza implantação nas empresas existentes.

## Ficha de compras operacional

A ficha nativa no laboratório apresenta cabeçalho e grade de produto,
descrição e quantidade por projeção de campos comuns e nova consulta
ACL/RLS na empresa ativa. Não utiliza o snapshot bruto da grade. Se
a empresa ou o conjunto de itens estiver fora do recorte, recusa a
consulta. Mesmo com o grupo de custo, esta ficha permanece somente
leitura sem valores, histórico, ações e links relacionados até revisão
dessas dependências. O GET de criação, modal e POST genérico de criação,
alteração e arquivamento são recusados, sem mudar o comportamento fora
do laboratório. A lista não oferece Novo neste recorte. Relatórios
nativos anteriormente revisados mantêm sua autorização independente.
Não cobre ações específicas de fluxo, Studio, faturas/entradas, APIs
diretas nem demais documentos. Testes HTTP sintéticos verificam os
dois perfis, grade, recusa e ausência de alteração no pedido.


## Painel de compras (recorte de consulta próprio)

Em laboratório, exige grupo de ver custo atual e acesso nativo ao módulo
e modelo. Recorte de até 300 pedidos e 10 mil itens na empresa ativa, somente período e
situação; leitura de todos os pedidos e itens pela projeção econômica
já revisada, sem autorizações internas ou truncamento. Não usa o
builder executivo que cruza vendas, estoque, caixa, fiscal e faturas.
Exibe contagens, totais dos pedidos (não recebimentos/caixa), situação
e evolução de pedidos no componente nativo do painel. Sem metas, filtros
de produtos ou responsáveis, nem links para filtros econômicos na Lista.
O seletor nativo do painel só aparece com ver custo; a ficha de compra continua restrita. Acesso a custo não
libera gravação. Sem alterações fora do modo de laboratório.
Testes reais PostgreSQL e HTTP verificam isolamento de duas empresas,
recusa antes e após revogação e não divulgação de valores sem acesso.

### Painel comercial cruzado (vendas)

Em laboratório, o painel executivo de vendas e compras ainda contém consultas
internas de itens, compras, estoque, faturas e CMV. O acesso ao builder e ao
seu domínio comercial fica recusado mesmo com os dois grupos econômicos,
inclusive links antigos de recorte `dp=1` nas listas (antes do cálculo e das
facetas). O seletor de painel de vendas não é exibido nesse modo. A lista
operacional de vendas continua disponível; o painel isolado de compras
autorizado na etapa anterior não usa o builder executivo. Não se trata de
auditoria completa de vendas, nem de bloqueio no ERP fora do laboratório.

### Documentos de entrada de mercadorias (NF-e)

Inventário: as telas próprias acessam snapshots brutos da nota, item,
parcelas e conferência; apresentam totais do XML, créditos, custos
rateados, margens e preço sugerido. Abrir nota rascunho já pode atualizar
CFOP, depósito e cálculo; confirmar/estornar pode gerar movimentos,
faturas e parcelas. Não basta esconder as colunas de custo.

Até a revisão dessas dependências, o roteador específico de entrada
recusa os handlers no servidor em modo lab, inclusive modais e ações
registradas dinamicamente, antes de chamar o serviço ou consultar a
nota. As tabelas de CFOP seguem o roteador de cadastros já existente.
A busca/seleção relacional e criação rápida não podem usar aqueles
cinco modelos como atalhos; seleção também recusa subcampo relacionado
a eles e busca recusa modelo de origem não revisado. Exportação direta
e relações explícitas a esses modelos são recusadas; Studio permite
somente identidade/label seguro (ID), não mutações nem reenvio, e
impressão XML direta desses modelos é recusada. Nem os grupos de custo
e margem autorizam esta fronteira temporária. O serviço interno
de cálculo/importação não foi alterado, e a política legada fica intacta.

Ainda não há projeção de dados de entrada para reabrir as telas,
controle próprio de ações, proteção de todo atributo/consulta ORM,
relatórios genéricos de outros modelos, documentos DFe/XML recebidos,
faturas, notificações, anexos, sincronização ou relações transitivas
de campos customizados. Não é bloqueio completo das saídas econômicas
e não pode ser ativado em produção. O teste HTTP integrado percorre
todas as rotas próprias, inclusive POSTs sem dados operacionais,
com e sem grupos, exige 403/no-store e recusa os atalhos sem executar
ações de mercadoria. O teste de ORM/Studio usa apenas base fictícia.

### Entrada: leitura tipada e projeção (laboratório)

A leitura `read()` dos cinco modelos de entrada reconsulta ACL/RLS e entrega
somente campos nativos enumerados. Consulta comum conserva as empresas
permitidas; valores escalares de compra/custo do item exigem Ver custo e se
limitam à empresa ativa e a notas acessíveis dessa empresa (máximo 5 mil
notas no recorte econômico). Margens exigem também Ver margem. XML, totais e JSON
fiscais, valores de parcelas financeiras, campos personalizados e preços
sugeridos continuam excluídos, inclusive com ambos os grupos. Filtros,
ordenação e soma seguem a mesma fronteira, com exceção explícita de vínculos
estruturais usados como filtros internos (não serializados). Não há alteração
do snapshot íntegro usado pelas rotinas de importação/calculadora. Rotas web,
exportação e Studio continuam fechados conforme recorte anterior. Não cobre
atributos ORM brutos, SQL, efeitos de escrita, documentos DF-e, faturas ou
saídas derivadas de outros módulos; não é autorização para produção.

### Consulta de entradas (laboratório)

A lista nativa GET /entrada passa a consultar apenas notas da empresa ativa, usando read() projetado e uma lista explícita de campos de identificação. Busca, filtros e agrupamento recebem somente essa projeção. Valores permanecem restritos inclusive para quem tem direito de custo: os totais JSON ainda não foram revisados. Não há ação de entrada, seleção ou acesso à ficha nessa consulta. Detalhe, modais, POST, XML, relações e exportação continuam negados, sem chamar os serviços de cálculo. A resposta da lista não pode ser armazenada em cache. O comportamento legado não muda. Não constitui liberação operacional completa de Entrada.


### DF-e recebidos: fronteira HTTP (laboratório)

A lista de notas recebidas soma valores e permite filtros e agrupamentos por campos econômicos; a ficha interpreta o XML bruto e apresenta os valores. As rotas PDF e XML podem divulgar o documento integral, a geração do PDF pode gravar cache e buscar/manifestar têm efeitos externos fiscais. Enquanto a projeção e os direitos próprios não forem revisados, o roteador /dfe recusa todos esses caminhos antes dos handlers, inclusive com os dois grupos econômicos. A fronteira é exclusiva do modo lab; o comportamento legado, a distribuição fiscal interna e os documentos persistidos não mudam. O teste integrado percorre as rotas reais com IDs fictícios e intercepta serviços externos para provar que não são acionados. Ainda faltam consultas ORM, relações, Studio, API/MCP, exportações, sincronização, outras saídas derivadas e autorização granular de operações; não liberar o lab em produção.

### DF-e: projeção e consultas (laboratório)

Os três modelos de distribuição fiscal passam pela mesma fronteira de saída da entrada. A leitura reconsulta ACL/RLS e empresa ativa; identifica documentos e etapas por campos nativos enumerados, sem XML, PDF, valor, checksum, detalhe/mensagem/conteúdo bruto de erro, motivo textual da consulta ou extensões Studio. Filtros, ordem e soma não aceitam campos fora da lista, mesmo para ambos os grupos econômicos. Relações, seleção, exportação direta e relações explícitas, relatório e Studio recebem a recusa compartilhada; uma referência UUID legada de entrada.nota a dfe.documento é reconhecida. O Studio só permite identidade e nome de exibição seguro (UUID). Rotas fiscais dedicadas continuam bloqueadas no lab antes de efeitos. Nenhuma alteração de XML original, rotina de distribuição ou política legada. Atributos brutos do ORM, relações transitivas, anexos/sync e demais saídas derivadas exigem revisão independente.

### Rotas próprias de fatura e relatórios do Financeiro (laboratório)

DRE, balanço, caixa, balancete e razão usam fontes contábeis que incluem compras, custos e margem; a impressão PDF apresenta os mesmos dados. O painel de contas abertas agrega saldo de fornecedores, os modais de baixa/boleto expõem valores, códigos e arquivos e as ações de fatura podem modificar estoque, fiscal, parcelas e lançamentos. O roteador de relatórios e os caminhos /financeiro/ próprios de fatura são recusados antes de handlers em modo lab, inclusive PDF, modal, lançamento, emissão, cancelamento, estorno, pagamento, boleto e comissão. Atalhos específicos de compras para confirmar, faturas e carrinho também recusados antes de consulta ou efeitos. Nenhuma alteração nas rotas comuns de vendas, nas rotas contábeis legadas, nas funções de cálculo ou nas integrações. Não cobre o CRUD genérico de fin.movimento/linhas/parcelas, conciliação, devolução, impressão genérica, fiscal, APIs, Studio, sync, carrinhos nem outros conectores; todos requerem revisão independente. Teste HTTP percorre somente dados/IDs fictícios e intercepta os serviços mutáveis; não executar pagamento, transmissão fiscal ou contabilidade real. Não ativar em produção.

### Projeção financeira e cadastros genéricos (somente laboratório)
Fatura de cliente, de fornecedor, devoluções e lançamentos mistos compartilham
`fin.movimento` e `fin.movimento_linha`. Não inferimos que o operador possa
ler preços de aquisição, custos, comissões, débitos, créditos ou valores
de vendas a partir dos grupos de custo e margem. A autorização financeira
por tipo e origem ainda exige revisão dos efeitos contábeis.

Neste recorte `fin.movimento`, `fin.movimento_linha`, `fin.parcela`,
`fin.parcela_boleto` e `fin.parcela_baixa` têm uma projeção escalar
de identidade/estado/tipo/datas, sem nome livre, valor, saldo, referências
fiscais, relações ou PDF. Buscas, contagens e agregações exigem campos
tipados permitidos, empresa ativa e pai acessível pela ACL/RLS nativa;
não expõem valores nem com ambos os grupos econômicos. A baixa exige
parcela e pagamento acessíveis. Limite conservador de 5.000 pais.
Os registros internos permanecem íntegros, mas a política ainda pode
impedir operações do laboratório que consultem dimensões não revisadas.

Os cadastros genéricos e seus atalhos próprios de importação/exportação
são recusados antes de renderização ou alteração; seletores, relações,
exportação por caminho, Studio e impressão seguem a fronteira
conservadora. A projeção não é prova de segurança global: atributos
ORM brutos, relações transitivas, sincronização, anexos, demais modelos
financeiros e integrações ainda exigem revisão. Não habilitar em produção.

### Conciliação bancária e devolução de faturas (recorte de laboratório)

Os sete modelos bancários (conta, conexão, cobrança Pix, evento bancário,
extrato, linha de extrato e conciliação) compartilham a fronteira econômica de
saída restrita. A leitura genérica nativa entrega apenas metadados escalares
explicitamente enumerados na empresa ativa; vínculos estruturais exigem
ACL/RLS do pai ativo, com lista limitada e recusa quando o recorte transborda.
Não serializa valores, saldos, descrições livres, identificadores de operação,
contas, referências de cofre, credenciais, payloads ou arquivos. Vínculos
opcionais nulos são aceitos; relações externas, Studio, listas/formulários
genéricos, importação, exportação e relatórios continuam recusados nesse lab.
As rotas próprias de extratos/conciliação e devolução de compra/venda são
negadas antes de consultas ou efeitos, mesmo com ambos os grupos econômicos.
Não altera o comportamento normal, nem os serviços internos de pagamento,
devolução, contabilidade e estoque. Não presume proteção de webhooks reais,
adapters de pagamento, anexos, sincronização, SQL interno ou caminhos
transitivos; a política ainda não está pronta para uso operacional.
O catálogo de bancos não consulta contas/conexões brutas para montar o resumo
de integração durante o laboratório, mantendo o cadastro sem a projeção
ainda não revisada.

### Visões fixas do MCP — fronteira de documentos

As consultas fixas do MCP projetam atributos do registro ORM diretamente, sem
passar por `read()`. No modo de laboratório, as visões de documentos de compra,
entrada, DF-e recebido e movimentos financeiros já em revisão deixam de ser
anunciadas e chamadas, mesmo para uma conexão antiga com autorização de
módulo e grupos de custo/margem. A execução direta também recusa antes de
consultar o modelo. Consultas de vendas e outras visões não abrangidas mantêm
seu contrato e ACL anterior. A configuração de ferramentas, chaves e grants
existentes não é apagada. Fora do laboratório, comportamento inalterado.

A etapa não revisa as projeções restantes, os SQL administrativos, modelos de
contas/diários/analíticas, dados fiscais emitidos, integração de cobrança ou
sincronização; não é liberação para produção.

### Projeção da cobrança InfinitePay (laboratório)

A visão MCP de cobranças expunha referência, estado e valor em centavos
via atributos brutos, sem a fronteira financeira já aplicada aos títulos.
Inclui-se `infinitepay.cobranca` na mesma fronteira, com metadados de estado
e datas, empresa ativa e ACL/RLS dos vínculos ao título e à eventual baixa.
A projeção, filtros, ordenação e somas não revelam valor, referência, link,
detalhes livres nem vínculos serializados, mesmo com ambos os grupos de
custo e margem. As saídas genéricas e a visão MCP permanecem fechadas
durante a revisão. A interface administrativa nativa, configurações,
webhooks, retorno público e serviços de cobrança não foram modificados;
estes canais e demais integrações ainda precisam de revisão específica.
Nenhuma chamada real de provedor, pagamento ou envio de e-mail.

### Escrituração (recorte conservador)
No banco descartável, geração, registros e contabilista integram o recorte
restrito de documentos. A leitura projetada permite apenas metadados
enumerados, na empresa ativa, e a linha exige acesso à geração pai.
TXT, relatório, hashes, dados do contabilista e conteúdo da linha não
são campos de consulta/ordem/soma ou saídas genéricas revisadas.
O roteador SPED bloqueia consulta direta, download e geração antes do
serviço, inclusive com os dois direitos econômicos; os cadastros
genéricos e seletores reutilizam a fronteira existente. Não representa
autorização fiscal completa: rotinas internas, demais canais fiscais,
atributos brutos do ORM e configuração contábil exigem revisão separada.
A política legada e o ambiente de produção permanecem intocados.

### Rotas próprias dos documentos fiscais emitidos

O modo isolado recusa lista, ficha, DANFE/XML, transmissão pendente,
conferência/emissão de fatura, NFS-e e importação/vínculo pelo Portal
Nacional antes do respectivo handler, mesmo com ambos os direitos
econômicos. A política legada não muda. Não envolve emissão, consulta
externa, certificados, alteração de fila ou contabilidade reais.
O teste HTTP cobre os roteadores próprios, com testemunhas contra chamadas
dos serviços e identificadores fictícios. Não cobre ainda a projeção dos
quatro modelos fiscal.emitido/evento/tentativa/fila_nfce nem o PDV,
relatórios genéricos, operações internas e outros canais; não ativar
em produção e não confundir com autorização fiscal operacional completa.

### Projeção de emitidos, eventos, tentativas e contingência

No banco descartável, as quatro entidades entram na fronteira de documentos
restritos e retornam metadados escalares enumerados na empresa ativa. Chaves,
XML, protocolo, motivo, origem, mensagens livres e justificativas não são
campos expostos nem filtros/ordenação/somas autorizados, mesmo com direitos
de custo e margem. O vínculo da fila exige ACL/RLS da nota principal e da
eventual nota normal. Eventos e tentativas só são consultáveis com pai
inequivocamente identificado por empresa, tipo e chave exata (restrição
UNIQUE da emissão); aliases de NFS-e, tentativas órfãs e tipos divergentes
não são liberados neste recorte. O catálogo MCP e os canais genéricos
reutilizam a fronteira restritiva, sem novo grant funcional.
A etapa não libera operações ou assegura atributos brutos, vínculos transitivos,
PDV, serviços internos nem canais ainda não revisados. Política legada intacta;
não ativar em produção, não emitir nem consultar SEFAZ/ADN reais.

### Cupom do PDV e emissão manual (laboratório)

O GET do cupom não é somente leitura: pode emitir com emitir=1 e também
acionar fila de contingência, além de extrair XML, chave e QR por atributos
brutos. Em laboratório, a rota do cupom e as duas rotas de emissão manual
recebem a mesma dependência de revisão fiscal antes do handler; a função
que extrai os dados fiscais exige a fronteira antes de ler qualquer venda.
Não se altera o legado, o terminal, a venda, meios de pagamento, o fluxo de
recuperação offline nem serviços de emissão automática; estes canais ainda
exigem revisão e o modo experimental não pode ser ativado em produção.
Testes HTTP sintéticos incluem terminal autorizado, ambos grants, query
emitir/imprimir e testemunhas contra emissão, leitura e fila.


## Fronteira de operações próprias de frete

No laboratório, as 14 rotas próprias de frete e três de logística
(estimativa/compra de pedágio e cotação) recusam a requisição antes do
handler. Incluem GETs que criam ficha de CT-e, formulários que exibem
chave, emissão/cancelamento/encerramento, CIOT e sugestões. Os
botões de viagem/ficha não consultam XML nem geram links com chave
durante este recorte; os demais botões de fatura/carrinho permanecem.
A coleta de posições com token e roteirização sem cotação não mudam.
A política está restrita ao laboratório, sem efeitos no legado,
nem alteração das rotinas internas. Não constitui cobertura de
CRUD, modelos de frete, rastreador, relações, Studio, MCP ou API
genérica; cada canal exige análise própria antes de ativação.


## Metadados de viagem, ficha CT-e, documentos e vale-pedágio

Cinco modelos em revisão no laboratório: somente metadados escalares
enumerados na empresa ativa. Chaves fiscais, valores, textos livres,
dados pessoais, identificadores dos documentos e comprovantes ficam
fora da projeção mesmo com os dois grupos de custo/margem. Os filhos
exigem pai com ACL/RLS; vínculos opcionais com fiscal.emitido, fatura e
carrinho aceitam somente NULL ou registro autorizado na empresa ativa.
Vínculos usados internamente para filtros não são serializados. O
filtro veículo + estado do rastreio permanece, com teste de consulta
sintética em A/B; não alteramos coleta de posições, cadastros de
frota/condutores e roteirização. Vias genéricas, relações, Studio e
exportação reutilizam a fronteira conservadora de documentos.
O recorte não prova cobertura de tabelas de tarifa, posições, anexos,
atributos ORM brutos, sync ou todas as integrações, nem deve ser
ativado em produção. Nenhum serviço externo foi chamado.


## Tabelas de tarifa comercial de frete

Dois modelos adicionais de laboratório: frete.tabela e frete.tabela_linha.
Somente vigência/ativo e UF de destino (além dos identificadores de
registro/empresa) entram na projeção. Nome livre, contratante, observações,
relações e valores fixo/kg/km/mínimo não são serializados nem filtráveis
por caminhos públicos de UI/Studio/exports. O vínculo técnico tabela_id
permanece no domínio usado pelo serviço de cálculo. A linha exige ACL/RLS
da tabela; o contratante opcional aceita NULL, parceiro da empresa ativa
ou parceiro explicitamente compartilhado e legível. Um vínculo legado
exclusivo de outra empresa fica fora. A consulta de parceiros mantém
limite conservador de 5000 e ACL/RLS nativas. Serviço interno de cálculo
continua usando atributos completos; rota de cotação já bloqueada no lab.
Não constitui autorização de comercialização nem cobertura do ORM bruto,
rastreio, sync e outras integrações. Praças e tarifas públicas de pedágio
permanecem fora deste recorte. Sem alterações no legado ou produção.


## Configuração contábil e rótulos relacionais

Inventário de risco: fin.analitica tem nome composto por sequência ET e
nome do cliente, vínculo opcional venda_id e uma cadeia de referências em
venda/item e faturamento/linha. A sequência usa a leitura íntegra do
nome (incluindo fallback de 5000 registros); não a substituir por
projeção sem validar a emissão e a numeração. fin.diario tem código,
nome e vínculos conta padrão/conta bancária; lookup por código é usado
em PDV, fatura, conciliação e pagamento online. fin.conta e
fin.grupo_conta são compartilháveis (NULL legítimo), com regras por
prefixo e cálculo de grupo. fin.regra_contabil define conta débito/crédito
por regime, inclui justificativa livre; resolução por código/regime e
cache são usados em lançamentos. Não aplicar filtro company_id obrigatório
aos cadastros compartilháveis ou alterar a rotina contábil sem prova.
Esses cinco cadastros continuam pendentes de regras operacionais próprias.

Há uma saída transversal adicional dos modelos já restritos: o
renderizador usa diretamente display_name e _records para opções de
relações, campos de escolha a partir de tabela e grids de filhos. Em
laboratório somente, não consultar nem reaproveitar esses rótulos,
cores, opções ou linhas de modelos financeiros/documentais em revisão,
inclusive cache preenchido anteriormente. O rótulo relacional informa
"(em revisão)". Cadastros fora da fronteira, modo legado, serviços
internos e o layout normal mantêm o comportamento. Não equivale
a remover registros nem cobrir toda serialização de objetos, anexos
ou sync. Validar com o CI completo antes de próximo recorte.


## Conta analítica e sequência interna

No laboratório, fin.analitica pertence à fronteira documental: somente
metadados de identidade/ativo da empresa ativa, sem nome que inclui o
cliente e sem venda_id. A venda opcional deve ser nula ou legível na
empresa ativa. Rótulos, grids e seletores usam a proteção já implementada.
O contador interno ET tem uma consulta escalar própria exclusivamente no
laboratório, observando RLS e empresa explícita (como _livre da sequência
nativa), para não reutilizar números de contas que o operador não lê.
Extrai só o maior prefixo ET com seis dígitos, não nomes nem IDs. O fallback
normal de produção permanece inalterado. Teste sintético A/B inclui vínculo
legado cruzado, revogação de ACL da venda e preservação do contador; não
confirma venda nem gera fatura real. Isso não libera acesso à configuração
contábil e não prova a sequência em concorrência ou todo fluxo de venda.


### Ordem das verificações de escrita do ORM (28/12)

A configuração contábil exige revisão distinta da leitura de custo.
O grupo `Financeiro / Contabilidade` em `acesso_padrao.py` é
criado com herança do administrador do aplicativo, mas a função
`_contabilidade` não cria ACL por modelo. Menus/visões ocultos não
substituem a ACL do servidor. Modelos sem ACL cadastrada continuam abertos
no comportamento nativo. `financeiro.configurar_contas` permanece apenas
no catálogo, não é uma liberação conectada.

- `fin.diario`: uso interno e criação sob demanda em caixa/PDV,
  faturamento e banco; bloquear toda escrita por um direito humano novo
  quebraria operações legítimas. Separar a criação derivada de diário da
  alteração interativa, sem liberar escrita arbitrária.
- `fin.conta` e `fin.grupo_conta`: cadastros compartilháveis (NULL é
  intencional); a reclassificação e semente padrão executam efeitos internos.
  A permissão da empresa ativa não pode, por si só, modificar um plano
  compartilhado nem outra empresa permitida na sessão.
- `fin.regra_contabil`: a semente idempotente usa `acesso.sistema()`;
  consulta por código/regime participa da contabilização. Testar primeiro
  alteração interativa com ACL/RLS, empresa ativa, referências válidas e
  revogação, sem interferir na semente nem expor dados financeiros.

Achado transversal: `_write_vals` roda hooks de valores e `_do_write`
roda hooks (com autoridade de sistema) e comandos de linhas antes de
`_regra_final` conferir a ACL do modelo. O recorte lab antecipa a mesma
ACL nativa antes desses efeitos (escrita ou arquivamento); mantém a
checagem final e o comportamento normal fora do lab. Nenhum direito é
concedido, nenhum menu/layout é alterado. Isto não resolve a validação
prévia de regras de registro/escopo da linha, concorrência ou todas as
mutações por SQL/serviços e não conecta `financeiro.configurar_contas`.


### Pré-validação de regras de registro: configuração contábil (28/12)

Somente em laboratório, para `fin.grupo_conta`, `fin.conta`,
`fin.diario` e `fin.regra_contabil`, `_write_vals` e `_do_write`
envolvem cada mutação em transação/savepoint e verificam os IDs pela
mesma regra de mutação do ORM e RLS, com bloqueio ordenado da linha
(`SELECT ... FOR UPDATE`) antes dos efeitos. A recusa de qualquer ID
nega o lote inteiro; a checagem final continua valendo. Se um efeito
SQL tornar a linha inelegível antes do UPDATE, o savepoint reverte
o efeito. Não muda ACL, compartilhamento, regra de negócio, leitura
ou semeadura, e não é proteção universal para dependências externas,
revogação concorrente de ACL em cache ou efeitos fora da transação.
Não conecta o direito `financeiro.configurar_contas`.


### Direito humano específico: ajustar contas de uma regra existente (28/12)

Novo identificador de laboratório (128 operações propostas no catálogo)
`financeiro.ajustar_regra_contabil`,
grupo nativo não padrão e sem atribuição automática, preparado apenas
por helper de laboratório. Não está em `CONECTADAS_NO_LAB` e não torna
o direito mais amplo `financeiro.configurar_contas` disponível no formulário.
Só altera débito, crédito e justificativa de regras existentes da empresa
ativa; bloqueia criação humana, arquivamento, alteração de regime, empresa,
código, situação técnica ou ativação. Requer a ACL nativa e o direito real
por grupo ativo/módulo habilitado. Contas selecionadas precisam estar
legíveis, não obsoletas/não arquivadas e pertencer à empresa ativa ou ser
globais compartilhadas. O recorte usa preflight e bloqueios da etapa anterior;
não altera os cadastros de conta/diário nem contabiliza documentos.

`semear_empresa` mantém a criação idempotente e a situação técnica do catálogo
com contexto privado vinculado ao ambiente, fora do caminho humano; uso genérico
de `acesso.sistema()` por um ator não concede este direito. Sessões internas
sem usuário continuam com o comportamento nativo. Especificação parcial,
sem ativação em produção, UI ou cobertura de SQL direto, sincronização e
revogação concorrente de ACL em cache. Validar os testes integrados antes de
oferecer a opção no portal.


### Importação e rejeições (28/12)

O importador genérico usa `rec.write`/`create` com o ambiente do usuário e
savepoint por linha. O teste PostgreSQL exercita ausência/concessão e
revogação da ACL, atualização de uma regra existente, tentativa de outra
empresa, criação e edição estrutural junto com justificativa. Valida que
linhas rejeitadas não persistem alterações. As mensagens da regra usam o
prefixo nativo de permissão reconhecido por `friendly_error` tanto no form
quanto no relatório de importação; evitam sugerir troca indevida de empresa
quando falta a liberação, sem revelar a existência de conta inacessível.
Não modifica o formulário nem libera a operação no catálogo de UI; falta
validar a rota HTTP e o seletor no navegador.

### Seletor de conta da regra contábil (28/12)

No seletor nativo de débito/crédito da ficha de regra contábil, somente no
lab, o domínio da conta é o mesmo da validação de gravação (empresa ativa
ou compartilhada, não obsoleta/não arquivada), com ACL de leitura da regra
e ACL/RLS da conta. A busca geral de contas não recebe esse recorte. Uma
requisição adulterada ainda é recusada pelo ORM; nenhuma liberação nova.

No recorte de compras do MCP genérico, uma referência many2one não nula
da projeção de pedido/item só é devolvida quando o alvo é localizável
com ACL/RLS e o mesmo filtro de empresa da leitura MCP. Um vínculo
ausente, inacessível ou de outra empresa é omitido, não convertido em
um novo valor. O comportamento regular e os métodos de negócio não
mudam; UUIDs sem metadado relacional e os demais modelos ainda exigem
revisão própria. Testes sintéticos exercitam read/search, revogação e
referência histórica entre empresas.

O mesmo recorte de projeção MCP agora inclui apenas o livro de estoque
e os cinco modelos de entrada: os campos Many2one expostos (produto,
ponto, nota, conferência etc.) precisam de leitura válida na empresa
ativa. As FKs simples não garantem esse isolamento por si sós. Teste
com vínculos sintéticos em duas empresas e modelos ainda acessíveis ao
ator, sem alterar lançamentos ou permissões nativas. UUID de origem,
estorno, chaves e outros identificadores sem metadado Many2one
continuam em revisão; a fronteira financeira/fiscal não foi ampliada.

### Controle de caixa: conferência e registro remoto (01/01)

Recorte exclusivamente de laboratório, sem autorização de movimentações
monetárias. Em PostgreSQL sintético, na visão A+B com A ativa, o fundo
de A foi apresentado na forma dinheiro de B (ordenação pelo nome).
Uma solicitação remota com a forma de B foi recusada pelo ORM, mas
deixou um registro de fechamento remoto se o chamador capturasse a
exceção e confirmasse a transação externa. Com 20 mil movimentos
compensados mais um movimento anterior de R$1, a consulta limitada
também permitia fechar como saldo zero.

A conferência seleciona dinheiro na empresa do turno, inclusive na
consulta multiempresa; a prévia operacional e o fechamento recusam
histórico que exceda o limite de 20 mil movimentos, sem inferir saldo
zero. Antes de gravar, verificam a forma existente e sua empresa,
mantendo formas históricas inativas já presentes no turno, sem aceitar
novas formas inativas ou crediário. O registro de fechamento remoto e
as gravações nativas agora compartilham o savepoint; uma recusa não
deixa histórico de sucesso nem conferência parcial. Legado permanece
inalterado. Relatórios consolidados mantêm o comportamento de leitura;
seu próprio limite histórico ainda exige revisão. Nenhuma permissão
financeira nova, mudança de interface ou ativação.

Inspeção de caminhos: o receptor de eventos persiste o envelope e
estado agregado em tabelas próprias, não grava diretamente estas três
tabelas operacionais. A importação genérica e o executor MCP genérico
chamam create/write do ORM; o envio offline passa pela finalização de
venda e cria movimento via ORM. Isto é evidência de código, não teste
exaustivo de todas as autorizações, efeitos anteriores à recusa ou
recuperação offline. Validar entradas reais em laboratório, inclusive
rollback do fluxo de venda, antes de liberar qualquer caminho.

### Vendas do PDV: recusa antes dos efeitos (01/01)

Em PostgreSQL sintético, um operador comum enviou venda offline válida
com produto, estoque, sessão e pagamento. HTTP recusou a inclusão na
venda suspensa e reverteu a transação; porém, a chamada direta ao
serviço, se o chamador capturasse a recusa, persistia a venda suspensa
sem itens. A finalização direta de um rascunho chegava à proteção de
movimento de caixa depois de gravar consumidor, pagamento e consumir
numeração; esses efeitos também persistiam se a exceção fosse capturada.
Não se trata de evidência de incidente em produção.

Enquanto a fronteira contábil monetária do laboratório não for validada,
a finalização recusa antes desses efeitos; a recepção offline recusa
antes de criar a venda, mantendo o UUID e a mensagem clara para revisão.
O navegador conserva a venda local com estado de erro, não a marca como
enviada nem insiste automaticamente. Reenvio de venda já paga e numerada
continua idempotente, e registro parcial não é tratado como sucesso.
A venda em andamento não é descartada, nem é solicitada emissão fiscal.
Modo legado inalterado; não foram concedidos direitos de caixa/financeiro.

### Importação e ferramentas MCP de registros de caixa (01/01)

Os três modelos de registro operacional do caixa não estão no catálogo
de rotas de importação nativas. A chamada HTTP ao caminho de importação
genérico retorna 404; isto não é uma rota de importação disponível.
Mesmo se o serviço genérico receber uma planilha mapeada com valores e
referências válidos, a fronteira ORM recusa criação e edição, e o
savepoint por linha preserva os registros. A mensagem genérica do
importador não identifica essa causa com precisão.

O painel MCP, por outro lado, anunciava criação e edição dos três
modelos. Uma configuração administrativa podia registrar, habilitar e
conceder edição por OAuth embora a escrita no ORM estivesse bloqueada
no laboratório. A partir deste recorte, as operações genéricas de
criação/edição desses três modelos não são ofertadas nem podem ser
registradas ou ativadas em modo lab; concessões anteriores deixam de
expor/executar essas ferramentas enquanto o modo estiver ativo. Mantêm-se
a leitura autorizada, os escopos e a verificação de versão do token,
assim como a política legada. Não se concede escrita a operador comum:
o OAuth ampliado continua reservado ao administrador. Não se altera
a configuração persistida de ferramentas anteriormente registradas.
Nenhuma integração real, escrita de caixa ou ativação em produção.

### Recebimento e fechamento de comandas (01/01)

Em PostgreSQL isolado, um usuário comum com os papéis Caixa do
Restaurante e Usuário do PDV, com turno de comandas aberto e conta de
R$ 40 válida, conseguiu registrar dinheiro como pago e confirmar um Pix
pendente por um simulador. As duas alterações foram confirmadas na
transação, mas sem os movimentos correspondentes de caixa: o gancho
`caixa._gancho` registrou a recusa ORM e a absorveu. Também fechou uma
comanda já paga e alcançou a rotina de faturamento (substituída por uma
sonda local; não houve emissão fiscal). Isso não comprova incidente
no ERP real.

A operação nativa em modo LAB agora recusa novo pagamento, geração de
cobrança Pix e confirmação de Pix pendente antes de gravar ou consultar
o provedor. A repetição da chave de pagamento já registrado continua
idempotente. A comanda quitada com valores também não fecha nem dispara
o faturamento neste laboratório. A mensagem pede conciliação com o
responsável, sem afirmar que o cliente não pagou. O webhook autenticado
de Pix devolve 503 para a recusa explícita de revisão, sem confirmar
processamento ou nova cobrança. O estado pendente é preservado.

O bloqueio preventivo do fluxo nativo não depende de um caixa visível
ou aberto nesse instante (ele pode abrir antes da confirmação).
Não altera o fluxo legado, não libera direitos contábeis e não deve
ser ativado em ambiente real. Escrita genérica de `rest.pagamento`,
pagamentos externos iFood/DMuch, estornos e demais fluxos de
faturamento/reconciliação ainda exigem validação própria; este recorte
não prova que todos os canais de restaurante estão protegidos.

### Pagamento da comanda: gravação direta, marketplace e cancelamento (01/01)

Em PostgreSQL descartável, operador comum com grupos Caixa e PDV Usuário
gravou lote direto com dois pagamentos fictícios (dinheiro e online) como
recebidos. O dinheiro não entrou no caixa protegido, porém ambas as linhas
foram confirmadas. O mesmo perfil alterou um Pix pendente para recebido,
mudou valor e marcou um pagamento recebido como cancelado; a alteração
foi confirmada. O Gerente nativo apagou uma linha de pagamento recebido.
A ação de cancelar Pix pendente também mudava o estado local sem prova
do gateway; no evento sintético de cancelamento de marketplace misto,
pagamento local já recebido era marcado cancelado junto com o online.
São provas **do laboratório**, não de falhas ocorridas em instalações reais.

A fronteira exata de escrita de `rest.pagamento` agora recusa CRUD
direto, inclusive lote, mudança de tipo/valor/estado e exclusão. Exceção
interna de uma chamada, vinculada a ambiente, ids e payload, preserva
criação de recibo online dos importadores iFood e Delivery Much e
conciliação de cancelamento exclusivamente do recibo original online,
com empresa ativa, comanda, referência e valor conferidos. Não há
permissão adicional, alteração de RLS, registro de caixa nem prova de
estorno financeiro externo. Em comanda mista, recusa conciliação local
antes de mudar estados; evento iFood não confirmado ao provedor; recusa
Delivery Much não chama a API enquanto pagamento local exigir revisão.
Pix pendente permanece pendente; mensagem não incentiva recobrança.
Importações nativas usam savepoint em LAB para evitar situação órfã
quando a ACL do pedido rejeita a operação após criar itens/pagamento.
Ações de legado seguem sem mudança fora do banco de teste.

O painel MCP de administração também anunciava criação/edição deste
modelo protegido em LAB. A mesma verificação central das ferramentas
genéricas recusa metadados/escrita para este cadastro, sem tirar
leitura nem alterar conexão/token persistido. Testes exercitam token
antigo, cadastro e reativação. A prova não abrange todo o ERP,
pagamentos reais, restauração de monetização local, nem emissão fiscal
ou contabilização do marketplace. A política parcial continua
proibida fora de banco de teste; faltam fronteiras finitas e atômicas
de escrituração antes da ativação.

### Grade de pagamentos da comanda (01/01)

O teste integrado reproduziu um efeito parcial: a recusa do filho
`rest.pagamento` no lote de criação de duas comandas deixava as duas
comandas sem pagamentos gravadas e a sequência avançada em duas
unidades quando o chamador capturava a exceção e confirmava a transação.
O recorte LAB rejeita comandos não vazios em `pagamento_ids` antes dos
ganchos e das gravações do pai, e confere novamente após os ganchos.
Criações e alterações do pai têm savepoint em LAB, preservando
abertura nativa, edição não financeira, lista vazia e a integração
online validada. Testes exercitam lote, grade, vinculação, chamada
direta do ORM e um gancho que introduz comandos posteriormente.
Não há ACL nova nem mudança de comportamento do legado.

### Estado, vínculos e encerramento da comanda (01/01)

Provas PostgreSQL com o Caixa/PDV comum mostraram que a escrita direta
podia fechar comanda não paga, cancelar Pix pendente e vincular pedido ou
fatura alheios da mesma empresa, inclusive confirmando a transação.
Em LAB, a criação só admite estado aberto e nenhum vínculo/encerramento;
a alteração direta de situação, data/motivo de encerramento e vínculos
é recusada antes dos ganchos e novamente antes dos efeitos. Uma autorização
interna de uso único, ligada ao ambiente, ID, payload exato e às quatro
etapas do ORM, permite somente encerrar pelo fluxo nativo validado.
A ACL de escrita, a regra de registro, a empresa ativa e a trava do pai
e das linhas precedem os efeitos; os savepoints também desfazem itens
alterados se um gancho adulterar a transição. Cancelamento sem recebimento,
junção de comandas sem recebimento na origem e cancelamento de marketplace
já conciliado podem encerrar; Pix pendente não é cancelado implicitamente.
O fechamento em valor zero exige itens entregues sem valor e nenhum
pagamento ativo; fica explícita a revisão fiscal, sem emissão de nota.
O faturamento novo e a emissão NFC-e de comanda permanecem bloqueados
em LAB: não se comprovou a criação e o vínculo contábil atômicos.
Leitura idempotente de fatura existente conserva validação de empresa,
tipo, situação e vínculo. Nenhuma transmissão ou efeito em dados reais.
A cobertura não prova toda a concorrência dos filhos, nem protege todos
os campos da comanda, nem audita todos os metadados genéricos MCP.
As transições de itens e mudança de empresa exigem revisão adicional.
O legado fora do LAB segue sem alteração de política.

Não liberar a política LAB.

### Abertura de caixa com fundo positivo: prova restrita (01/01)

A tentativa inicial de abertura por um operador de PDV sem ACL financeira
confirmou dois bloqueios do laboratório: o gancho contábil absorvia a
recusa de busca em referência econômica/numeração histórica; após
a contabilização, a publicação diferida da fatura voltava a pedir ACL
financeira no fim da transação. Nenhum desses bloqueios justificava
liberar leitura/escrita do livro ao operador.

O recorte valida somente abertura positiva por usuário interno ativo
do PDV na empresa ativa, com vínculo empresarial, ACL de leitura/criação,
regra de registro e caixa ativo. Inicialmente, lojas com computador
vinculado aguardavam prova do token na mesma transação (veja abaixo).
Exige regra automática explícita `pdv_suprimento`, duas contas de caixa
distintas e elegíveis da empresa/plano compartilhado, um diário geral
e sequência contábil existentes e ativa. Trava o caixa e configuração
necessária; não cria contas ou regras sob demanda.

A autorização interna vincula a referência a um UUID de sessão
gerado pelo servidor. O gancho nativo pode ler exclusivamente essa
referência, dentro do efeito automático original; o operador continua
sem acesso à busca de referências. O serviço exige sessão e movimento
de abertura com ator e valor coerentes, único lançamento postado
com duas partidas equilibradas, diário, contas, empresa, data e sem
vínculo de venda, compra, parcela, pagamento ou nota. Finaliza
somente o evento transacional de outbox deste lançamento no mesmo
savepoint, sem enviar ao relay. Se falhar qualquer prova, reverte
sessão, movimento, partidas, sequência e outbox, inclusive em chamador
que captura exceção; restaura o conjunto Python de publicação diferida.
Duas aberturas concorrentes não criam dois lançamentos.

Não concede grupo financeiro ao operador, nem muda os demais filtros
econômicos; fora do LAB, comportamento legado permanece. Não é
restauração completa do fluxo monetário: fechamento positivo, venda,
suprimento, sangria, transferência, recebimento e restaurante com
pagamento permanecem em revisão. Sem ativação, publicação ou dados reais.

A prova contábil e as consultas específicas pertencem ao serviço
`mooduo_pos_base.abertura_contabil_lab`. O ORM contém apenas a trava
e a referência de autorização de uso interno, sem depender do addon
opcional do PDV; os testes de manifesto preservam essa separação.


### Abertura positiva com computador vinculado (LAB)

As rotas nativas de abertura passam exclusivamente o cookie do computador
ao serviço interno. Sob os mesmos locks do caixa e da contabilização,
a prova exige terminal ativo, em estado ativo, da empresa ativa e hash
correspondente ao token, com leitura nativa autorizada e vinculação única.
O lock do terminal impede alteração de identidade/estado durante a prova;
o do caixa impede mudança do vínculo. Não se confia na guarda HTTP anterior
nem em ID fornecido pelo cliente, nem se aceita a desativação da opção de
controle como dispensa de token. Caixa avulso em loja com outro terminal
vinculado permanece bloqueado no LAB. Nenhum novo direito ou fluxo fora do
LAB. Testes cobrem as duas rotas nativas, estados inválidos, chamada direta
sem prova, terminal de outra empresa, abertura concorrente, conta e lançamento
exatos e ausência de efeitos nas recusas. Não comprova concorrência de todas
as alterações administrativas do vínculo ou de outros fluxos monetários.

### Origem e destino dos itens de comanda (LAB)

A FK simples do item permitia inserir linha na comanda de outra empresa
quando o operador possuía ambas no contexto. Prova local com duas
empresas e grupos nativos reproduziu a ausência de recusa antes da
correção. O recorte exige empresa ativa tanto na comanda quanto no item.
Não é permitido mudar a empresa por edição do cabeçalho ou da linha.
Criação, edição, grade, lote e exclusão de itens exigem pai aberto,
visível pela ACL e regra de leitura nativas. Na mudança de vínculo,
valida origem e destino, trava pais em ordem estável, trava as linhas
segundo a regra de mutação e confirma a origem relida. A validação se
repete após ganchos de valores e pré-escrita, e antes de inserir linhas
preparadas; os savepoints impedem persistência parcial.

Não concede escrita no cabeçalho aos operadores da cozinha, nem
altera o legado. A nova prova de escopo não certifica as transições de
estado, remoção de itens de comanda aberta, mudança de preços ou
junção/divisão com recebimentos; esses recortes ainda precisam de
autorização de ação nativa e invariantes de pagamento sob lock.
Não habilitar LAB nem emitir documento ou cobrança.

### Estado inicial e retorno indevido de itens de comanda (LAB)

Itens novos devem nascer em `novo`, sem horário de envio ou motivo de
cancelamento. O guarda existente de criação confere esses valores antes e
depois de ganchos e nas linhas preparadas. A origem real do estado é relida
junto ao vínculo do item sob as travas existentes: não volta para `novo`,
não reativa item cancelado e não devolve item entregue à cozinha. Não há
restrição nova ao cancelamento nativo de item entregue pelo marketplace;
as regras específicas de cancelamento e dos avanços ainda exigem prova
separada. Teste sintético de operador comum reproduziu criação com estado
forjado antes do guarda e verifica grade, lote, escrita direta, ganchos,
rollback e andamento nativo. Sem novas ACLs ou alteração fora do LAB.

### Envio de item à cozinha (LAB)

Operador comum conseguiu gravar `estado=enviado` sem passar pela ação
nativa. O recorte agora exige a autorização descartável do envio, vinculada
ao ambiente, item, payload exato e quatro fases da escrita. A ação nativa
determina o horário no servidor, confirma a origem `novo` sem envio
anterior e mantém as travas/ACLs nativas de pai e linha. Alterar ou limpar
`enviado_em` por escrita genérica, inclusive em ganchos, é recusado.
O envio de vários itens é atômico no LAB; o aviso KDS só sai no commit.
Não concede novos direitos, não modifica o comportamento fora do LAB
e não certifica os demais avanços de estado, cancelamentos, exclusões
ou campos econômicos. Não ativar em produção.

### Preparo da cozinha e retorno de item pronto (LAB)

Foi reproduzida a escrita direta de estado de preparo por um operador de
cozinha, embora seu grupo não tenha escrita na comanda pai. Iniciar, marcar
pronto e voltar ao preparo passam agora pela transição nativa fechada,
validando o estado real, horário de envio, ACL do item e leitura do pai
aberto sob trava, com autorização vinculada à escrita exata nas quatro
fases. Não amplia a ACL de cozinha nem autoriza entrega, cancelamento,
alterações econômicas ou exclusões; esses fluxos exigem análise separada.

### Entrega de itens pelo KDS e marketplaces (LAB)

A escrita direta de `entregue` antes do preparo foi reproduzida com o grupo
Cozinha. O mesmo guarda de andamento passa a exigir a ação nativa de
entregar, com item em `pronto`, horário de envio e ACLs vigentes. A entrega
externa mantém uma autorização distinta e limitada ao item vinculado ao
pedido iFood ou Delivery Much da empresa ativa, relido sob trava depois da
transição nativa para despachado/concluído, inclusive quando o marketplace
confirma a entrega sem estados intermediários locais. Não altera o fluxo
fora do LAB; a entrega de item não concede autorização de pagamento,
faturamento, cancelamento ou fechamento. A autenticidade de eventos e a
mutação do pedido de marketplace em si ainda exigem auditoria própria;
os testes externos usam somente provedores simulados.

### Cancelamento e motivo dos itens (LAB)

O grupo Cozinha conseguia cancelar item por escrita direta, sem passar pela
ação nativa; a edição direta do motivo também era possível. Estado cancelado
e motivo passam pelo mesmo guarda exato nas quatro fases. O cancelamento
interno exige escrita da comanda aberta e do item, ambos relidos sob trava,
sem recebimento ativo. Antes do preparo, mantém o cancelamento livre pelo
operador autorizado. Depois do preparo, preserva a regra atual da rota
(administrador e motivo obrigatório), sem confiar no parâmetro de gerente
isoladamente nem conceder acesso ao grupo Gerente. O cancelamento da comanda
reutiliza a ação restrita; o marketplace usa capacidade distinta, vinculada
ao pedido cancelado da empresa e sem pagamentos ativos após conciliação.
O motivo fica imutável por escrita genérica. Fora do LAB, mantém o fluxo
anterior. Testes de eventos externos usam provedores simulados; a
autenticidade dos eventos, direitos do pedido externo, remoção física e
campos econômicos permanecem fora deste recorte.

### Preservação física do histórico da comanda (LAB)

Reproduzida exclusão física de item entregue em comanda aberta por operador
do grupo Gerente com ACL de exclusão; também a chamada direta ao executor
privado para a comanda fora da proteção de cadastro. O restaurante não tem
ação nativa que apague fisicamente esses registros: cancelamento mantém
estado, motivo e total recalculado, e a junção transfere linhas. Bloqueio LAB
no executor físico de comanda e item preserva histórico inclusive contra
exclusão em cascata, grade One2many e lote misto. Não altera o arquivamento
de outros modelos, migrações, políticas fora do LAB ou a ação de cancelar.
Campos econômicos, reparenting dentro da empresa e outros modelos de
pagamento permanecem fora deste recorte.

### Valores registrados no item (LAB)

Um operador Caixa/Garçom com escrita do item conseguia alterar o subtotal
de uma linha lançada por ação nativa, independentemente do preço e do total
da comanda. Os campos de snapshot do lançamento (item do cardápio,
quantidade, preço unitário, subtotal, modificadores e origem) não têm ação
nativa de edição posterior; ficam protegidos contra escrita genérica nas
quatro fases de validação, inclusive grade, lote e hooks. A observação e as
ações legítimas de cozinha, cancelamento, inclusão e transferência mantêm
o fluxo existente. A proteção não valida ainda a formação econômica na
criação da linha, o total da comanda, sua taxa de serviço ou a alteração
direta de seus vínculos. Não habilita novos direitos ou muda o comportamento
fora do LAB.

### Total da comanda após cadastro (LAB)

O operador Caixa/Garçom podia gravar um total arbitrário via ORM,
embora a conta use esse campo como subtotal a cobrar. Bloqueada a escrita
genérica do total nas quatro fases, inclusive lote, executor privado e
hooks. O recálculo nativo usa capacidade restrita à comanda aberta, ACL
de escrita, empresa ativa e sequência de locks nativa; conta todos os
itens ativos, sem limite de 2000, e só grava a soma se todos forem legíveis
pelo operador. Nenhum valor de item oculto é devolvido. Cancelamento com
total zero mantém a capacidade de encerramento existente. Os testes
preservam inclusão e cancelamento nativos, bem como a conta consultada.
Criação com total arbitrário, taxa de serviço, formação econômica inicial
das linhas e transferência entre comandas ainda exigem recortes próprios.
Não altera comportamento fora do LAB; recebimentos seguem bloqueados
pelas proteções anteriores.

### Total inicial da comanda (LAB)

Um Caixa/Garçom com ACL de criação conseguia abrir comanda com total
arbitrário sem nenhuma linha. O serviço normal e os dois importadores
externos criam a comanda sem total informado. Exigido zero no cadastro
(mesmo nas fases de execução privada, após hooks e na linha preparada);
nulo explícito, valores não finitos e quantia diferente de zero são
recusados. A abertura com valor padrão ou zero explícito permanece
válida, inclusive grade vazia. Testes cobrem lote misto e rollback de
sequência, tentativa direta, grade e hooks; inclusão nativa recalcula
normalmente. O recorte não valida ainda composição econômica da grade
ou criação direta das linhas: pode haver divergência se houver itens
criados sem o serviço de recálculo. Taxa, transferências e demais
pagamentos permanecem fora deste recorte. Sem mudança fora do LAB.

### Taxa de serviço da comanda (LAB)

O operador com escrita de comanda conseguia gravar taxa fora da faixa
nativa de 0 a 30%, sem passar pela ação ou pela conferência de pagamentos.
A taxa não nasce pré-fixada: nulo preserva a regra padrão da empresa e
retirada/delivery mantêm o padrão zero. Alteração posterior somente por
capacidade exata da ação existente, com ACL, comanda aberta da empresa
ativa, ACL nativa de leitura de pagamentos (sem ampliar o acesso do
garçom) e travas de pai/itens/pagamentos. A consulta de pagamentos ativos não
usa o limite de 500 nem a visibilidade da lista do operador; não retorna
dados de pagamentos ocultos. Preserva arredondamento PostgreSQL em duas
casas, faixa antes do arredondamento, zero explícito para recusa e mensagem
nativa de conta com pagamento. Bloqueia NaN/infinito e alterações diretas,
em lote ou injetadas por hook. Não muda a taxa padrão da configuração nem
a sua governança (recorte separado), formação inicial de itens,
transferências ou recebimentos. Comportamento fora do LAB preservado.

### Transferência de itens entre comandas (LAB)

A escrita direta de `comanda_id` permitia mover uma linha de uma conta já
paga, sem recalcular o total. O vínculo posterior à criação só muda pela
divisão ou junção nativa, com capacidade descartável para a linha, origem,
destino e payload exatos antes e após os hooks. Ambos os pais devem estar
abertos, acessíveis e na empresa ativa; travas de pais em ordem estável
antecedem as de filhos. Pagamentos ativos em qualquer conta, inclusive
pendentes e ocultos por regra, impedem transferência sem revelar seus dados.
A divisão reverte abertura da mesa de destino, itens e totais se falhar;
a junção preserva linhas canceladas e nega conjuntos de origem incompletos.
Não concede ACL nova nem altera comportamento fora do laboratório. A origem
econômica de novos itens, outras mudanças de mesa e pagamentos permanecem
recortes distintos.

### Inclusão de itens em comanda com pagamento ativo (LAB)

O operador Caixa + Garçom conseguia cadastrar uma linha adicional em uma
comanda já paga, alterando o pedido após o recebimento. O cadastro verifica
os pais travados em todas as fases do ORM e rejeita pagamentos ativos
(inclusive Pix pendente e pagamentos ocultos por regra de leitura);
pagamentos cancelados não bloqueiam. A inclusão nativa mantém a trava
durante a formação da linha e o recálculo, revertendo ambos se ocorrer uma
falha. Acesso, empresa ativa, estado aberto e demais guardas continuam
obrigatórios; nenhum dado de pagamento oculto é devolvido.
A formação econômica inicial de linhas sem pagamento permanece outro
recorte. O comportamento fora do laboratório continua inalterado.

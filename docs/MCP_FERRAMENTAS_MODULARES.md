# Ferramentas MCP por modulo

A lista de manifestos e o registro de ferramentas tem responsabilidades diferentes. Um modulo instalado
nao autoriza acesso aos modelos do ERP por si so. Cada ferramenta define entidade, busca, campos e
operacoes admitidas. O servidor intersecta a geracao na empresa ativa, a permissao da chave, a
instalacao e a ACL/regras de registro do usuario. O filtro de empresa e obrigatorio mesmo para
entidades normalmente compartilhadas.

A rodada inicial acrescenta consultas de Clientes, Faturas (com Vendas e Compras), Estoque (pontos),
Locacao (contratos), Financeiro (plano de contas), Configuracoes (formas de pagamento), E-mail (metadados
de modelos), Frete (tabelas) e Restaurante (categorias). No Servidor, gere o modulo em Somente leitura.
Em Conexoes, emita uma nova chave selecionando os modulos permitidos. A exportacao JSON mostra o
conjunto efetivo desta chave. Chaves existentes e consentimentos OAuth nao ganham modulos novos
automaticamente.

Este e um incremento: Produtos mantem as propostas de criacao/edicao com aprovacao. Nao existem
escrita generica, exclusao, acesso a credenciais ou disparo de eventos por estas consultas.
Novas coberturas precisam de uma definicao revisada por entidade e testes de ACL, empresa e operacao.

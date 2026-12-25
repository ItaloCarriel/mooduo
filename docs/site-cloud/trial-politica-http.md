# Política HTTP inicial do ERP de avaliação — laboratório

A lista explícita é aplicada antes de sessão/roteamento, durante o prazo
verificado. Instalação normal não muda. O provisionador precisa preencher
`MOODUO_CLOUD_TRIAL_MODULES` com a lista exata, CSV sem espaços/duplicatas,
validada contra os dez módulos permitidos. Sem lista válida o ERP de
avaliação não inicia. Não ampliar implicitamente para dependências.

## Escopo da primeira prova, não produção

Inventário revisado na árvore pública 7b490066289343d2ad848ecca93d5384d71a7b3d:
`web/app.py`, `records.py` (aliases CRUD e ações genéricas),
`pdv_web.py`, `pdv_api.py`, `pdv_caixas_web.py`, `restaurante_web.py`,
`servico_web.py`, `petshop_web.py`, `site_web.py`, `site_listas.py`,
`ecommerce_web.py`, `entregas_web.py`, `locacao_web.py`, `ponto_web.py`,
`ponto_cadastros_web.py`, `m3d_web.py`, `br_api.py`, `guarda_modulos.py`,
`clientes_web.py`, `busca_web.py` e rotas fiscais/DF-e/MCP.
Também lidos `mooduo_pos_retail/servico.py`, `mooduo_pos_base/identidade.py`
e `pdv_terminal.py` para a abertura e rascunho do PDV. Não se inferiu
autorização de um prefixo de aplicativo inteiro.

- Comum: login/TOTP/logout e convite, home, conta própria/tema, busca de
  menus, catálogo/contatos em leitura, busca local de cidades. Relações
  limitadas a nomes de produto/parceiro, sem campos/modelos arbitrários.
- PDV varejo: lista, caixa e rascunho local (abrir, incluir, editar quantidade,
  desconto, cliente, suspender/retomar/descartar). A captura do dispositivo do
  caixa é local; continua necessária prova de container sem mount do host.
  Finalização, pagamentos, fiscal, sangria, suprimentos, hardware
  configurável, terminal offline e serviços de impressão ficam bloqueados.
- Restaurante, serviços, pet shop, website, e-commerce, entregas, locação,
  ponto e 3D: apenas as telas e leituras especificamente enumeradas no
  código, incluindo a prévia nativa onde aplicável. Não prometer os fluxos
  completos: criação/edição dos dados básicos, operações e interfaces de
  módulos dependentes ainda exigem revisão e teste real. No ponto não captar
  foto/biometria; no 3D não publicar/importar/exportar; no site não publicar,
  configurar domínio, enviar contato ou receber checkout.
- Negado por padrão: outros métodos, rotas desconhecidas, modelos/ações
  genéricos, Studio/técnico, usuários/empresas, fiscal/DF-e/certificados,
  pagamentos/integradores, SMTP, sincronização, MCP/OAuth, webhooks,
  marketplace, transportadoras, publicação e importação/exportação.
  A lista não confia na autorização via cabeçalho de cliente. Caminhos
  não canônicos e requests de service worker também não passam. Respostas
  HTML/API do trial ganham no-store (sem mudar o modo normal).

Owner atualmente pode ser admin no provisionamento; a guarda de caminhos
não substitui perfil mínimo e ACL/ORM por empresa. A guarda nativa de
módulos por empresa tem casos que falham abertas e não protege toda API;
por isso a lista externa exige seleção explícita inclusive para as APIs.
O contexto de empresa, dados de ensaio e métodos permitidos ainda precisam
ser validados no ERP real com PostgreSQL, usuário autenticado, TOTP e
teste de todas as ações/filtragens das telas aprovadas. É preciso validar
também invocação de dados relacionados, rotas dinâmicas registradas por
dependências, callbacks, egress do host/gateway/IPv6, expiração de requisições
já em execução, revogação física da rota e entrega de convite. Não ativar
público nem declarar funcionalidade completa por testes da guarda apenas.

Os testes HTTP exercitam a guarda real em aplicação sintética que aceita
deliberadamente todos os métodos: uma rota negada não chega ao handler.
Não fazem login real nem chamam uma ação de negócio ou um serviço externo.
A seleção de cada módulo, entradas inválidas, bloqueio de POST inseguro,
rota desconhecida, encodings de separador e no-store são diferenciados.

# Apps: instalar e desinstalar módulos (como no Odoo)

## Como funciona para quem usa

1. Em **Apps** (`/modulos`) a pessoa pesquisa pelo nome ("banho e tosa", "restaurante", "frete").
2. Clica em **Instalar** (só administrador). O sistema instala o módulo **e o que ele precisa**, na ordem certa, e abre o aplicativo.
3. Quem não instala não carrega nada do módulo: sem tabelas, telas, menus, configurações, rotas, avisos automáticos nem grupos de acesso.
4. **Desinstalar** tira do ar o módulo e os que dependem dele. Os **dados ficam guardados**: instalar de novo traz tudo de volta.
   A base do sistema (núcleo, configurações, catálogo, clientes, financeiro, faturas, Studio) não se desinstala.

## Como funciona por dentro

| Peça | O que faz |
|---|---|
| `on_demand: true` no `mooduo_module.yaml` | o módulo só instala quando alguém clica em Instalar. Sem a marca, instala com o sistema (a base) |
| `mooduo/modules/installer.py` | `a_instalar` (o que o clique traz), `instalar_modulo` (migrações + estado + modelos), `a_desinstalar`, `desinstalar_modulo`; as migrações já aplicadas ficam registradas, então reinstalar não refaz nem apaga nada |
| `ROTAS_SOB_DEMANDA` em `web/app.py` | lista os roteadores de cada módulo. Só são **importados e ligados** se o módulo está instalado; na instalação entram na hora, sem reiniciar |
| Guarda das rotas | rota de módulo não instalado responde 404, mesmo que o roteador já tenha sido carregado antes de desinstalar |
| Visões e configurações | já eram lidas só dos módulos instalados |
| Agendador | só chama o envio de mensagens e o iFood se o módulo está instalado |
| Grupos de acesso | cada módulo instalado ganha seu par Usuário/Administrador na hora |

Hoje são sob demanda: **Serviços** (e, por consequência, o pet shop e a clínica que vierem em cima dele), **Restaurante** e **Frete**.
Um módulo novo entra nesse esquema com uma linha no manifesto e a lista de roteadores em `ROTAS_SOB_DEMANDA`.

## Testes e bancos de demonstração

Nos testes (`MOODUO_INSTALL_ALL=1`, definido no `conftest.py`) os módulos sob demanda já vêm instalados, para a suíte cobrir tudo.
Num banco novo de verdade só a base é instalada. Bancos que já existem continuam como estão: o que estava instalado fica instalado.

## Limite conhecido

Desinstalar não descarrega o código Python que já estava na memória do processo (o módulo some para o usuário e as rotas dão 404,
mas o código só sai da memória na próxima reinicialização). Instalar não precisa reiniciar.

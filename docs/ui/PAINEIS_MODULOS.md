# Painéis dos módulos

Produtos, Vendas, Compras e Locação abrem na Lista por padrão no computador, respeitando a última escolha entre Lista e Kanban. No celular, o Kanban continua sendo o padrão, com a Lista disponível no seletor. O Painel (ícone de gráfico) é uma terceira opção do mesmo grupo, nunca vira a tela inicial e permite voltar à Lista ou ao Kanban.

## Como adicionar um módulo

1. Registre modelo, app, URLs de painel/lista e campos de data, situação e responsável em `mooduo/web/painel_modulos.py`. Use um campo realmente existente; em Produtos o filtro relacional é a categoria, em Locação é o cliente.
2. Crie o módulo de dados `painel_<modulo>_dados.py` com `dados(env, model, recorte, link)`. Use ORM/regras já existentes ao calcular indicadores. Devolva `cards` e `graficos` com links produzidos pelo helper; valores sem significado não devem aparecer como reais. Ex.: valor de pedido calculado não é faturamento recebido.
3. Mantenha a entrada do app na Lista e os endereços de ficha e relatórios. O cadastro de rotas do painel habilita a terceira opção no seletor nativo, sem adicionar seção ao menu.
4. Reuse `templates/painel_modulos.html` e `static/painel_modulos.css`. A base suporta cards, barras, linha e distribuição.
5. Teste um clique em cada série/estado e compare a lista retornada com a contagem; cubra período/data, acesso sem permissão e multiempresa. As dimensões suportadas ficam no filtro do servidor; não use IDs de autorização vindos do navegador.

## Recorte e indicadores

A lista aplica os parâmetros do painel junto às regras nativas de pesquisa e acesso, e mantém uma indicação removível desse recorte. O clique em uma barra/ponto não amplia os filtros já selecionados. No período padrão, Produtos mostra todo o catálogo e Vendas, Compras e Locação mostram o mês atual. O indicador de valores nominais não representa recebimento.

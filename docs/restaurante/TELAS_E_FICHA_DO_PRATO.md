# Telas por papel e ficha do prato

## O que a pesquisa mostrou (como os sistemas de restaurante fazem)

| Sistema | O que fazem | O que adotamos |
|---|---|---|
| Toast | "Recipe View" na tela da cozinha: foto da receita, ingredientes, passos de preparo e instruções de montagem ligados ao item do cardápio | Botão **Receita** (tecla R) em cada pedido da cozinha, com foto da montagem, pré-preparo, modo de preparo e montagem |
| Square | Segurar o prato no PDV mostra descrição, calorias, preferências alimentares e alérgenos; disponibilidade por horário e por canal | Descrição, calorias, porção, tempo, **alérgenos** e dieta na ficha; horário de venda já existia |
| Ficha técnica (Saipos, Nox, WiFire, Sisfood) | Ingredientes, rendimento, tempo e modo de preparo dividido em **pré-preparo (mise en place), preparo e montagem** | Três campos de preparo e tempo de preparo; só a cozinha vê |
| Lightspeed / Deliverect | Foto do produto e etiquetas de alérgenos e álcool; foto em poucos pratos para destacar, não em todos | Foto opcional (principal, 2, 3) e aviso de álcool com +18 |
| Painéis de PDV em geral | Telas separadas por função, com poucos toques, alvos grandes e atalhos | Painel de entrada e telas de garçom, cozinha, caixa, gerente e cliente |

Fontes: central de ajuda da Toast (Recipe View on KDS), central de ajuda da Square (Create and update menus), guias de ficha técnica da
Saipos, Nox, WiFire e Sisfood, e o guia de menu da Lightspeed.

## Ficha do prato (cadastro em Restaurante › Cadastros › Itens do cardápio)

- **Descrição** (aba): descrição e ingredientes para o cliente; porção, calorias e tempo de preparo.
- **Preparo (cozinha)**: pré-preparo, modo de preparo e montagem. **O cliente nunca vê.**
- **Alérgenos e dieta**: contém glúten, lactose, ovo, amendoim, castanhas, soja, peixe, frutos do mar; vegetariano, vegano, sem glúten, sem lactose,
  picante e álcool (+18).
- **Fotos do prato** (botão no cadastro): foto principal, foto 2, foto 3 (aparecem no cardápio do cliente, no terminal e no lançar itens) e
  **foto da montagem** (só a cozinha). No celular, "Tirar foto" abre a câmera; a foto é endireitada (EXIF), reduzida a 1280 px e regravada em JPEG,
  e a principal ganha miniatura de 360 px. Uma foto de 1,2 MB virou 141 KB nos testes.
- As fotos ficam em tabela própria: a consulta do cardápio, do terminal e da cozinha **nunca carrega imagem**. No terminal, as fotos que já foram
  vistas ficam guardadas no aparelho e abrem sem rede.

## Telas por papel

| Papel | Tela | Para quê |
|---|---|---|
| Todos | **Painel** (`/restaurante/painel`) | Entrada com um bloco por tela, com avisos do que pede atenção e a lista das mesas chamando. Uma letra abre cada tela |
| Garçom | **Terminal** e **Mapa do salão** | Lançar pedidos (também sem internet); o mapa mostra mesa chamando ou pedindo a conta, com "Atendido" |
| Cozinha | **Tela da cozinha** | Pedidos por estação, alérgenos em vermelho, receita com foto, atraso por cor |
| Caixa | **Caixa** (`/restaurante/caixa`) | A receber agora, recebido hoje por forma, comandas abertas com o que falta, conferência e fechamento |
| Gerente | **Gerente** (`/restaurante/gerente`) | Vendas, ticket médio, taxa de serviço, pratos que mais vendem, horário de pico, por tipo de pedido, recebimentos, cancelamentos e motivos, alertas |
| Cliente | **Cardápio do QR** | Fotos, busca, filtros de dieta e alérgenos, detalhe do prato, chamar o garçom e pedir a conta |

A tela do gerente é de quem **administra a empresa**: o sistema ainda não tem papéis próprios do restaurante.

## Qualquer aparelho

- Celular: blocos em 1 ou 2 colunas, alvos de toque de 44 a 56 px, campos de 16 px (sem zoom), área segura do entalhe.
- Tablet: grades mais largas e botões maiores.
- Celular deitado: barras fixas deixam de cobrir a tela.
- TV da cozinha e monitores grandes (1600 px e 2400 px): letras e botões maiores.
- Painel instalável (manifesto web) em celular e tablet; o terminal funciona sem rede.
- Teclado em todas as telas: `?` mostra os atalhos.

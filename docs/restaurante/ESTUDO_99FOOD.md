# Estudo: integração da 99Food para restaurantes

Data do estudo: 08/12/2026. Portal: https://developer-food.99app.com (o endereço `developer-food.99` não existe).

## O que foi lido
- Portal público: guia de integração (processo, testes/sandbox, referência da API, antes de codar, antes de ir ao ar), FAQ (autorização, lojas, pedidos, cardápios) e YAML do OpenAPI para download.
- O portal diz que o cardápio com múltiplos níveis só existe via integração, e que as seções restritas são liberadas só a parceiros autorizados (contato direto com a 99Food).
- Cadastro de parceiro: razão social, CNPJ, tipo de serviço (Food ou Grocery). Aprovação comercial.
- O portal cita integradores certificados (ex.: Consumer e TF Software já integram com a 99Food).
- Relato isolado (Reddit): webhook às vezes atrasa ou falha sem log claro. Não verificado.

**Não verificado** (seção restrita): autenticação, entrega de eventos (webhook ou polling), confirmação, cardápio, lojas e sandbox.

## Mapa no Mooduo
- `mooduo/addons/mooduo_pos_restaurant/ifood.py`: polling a cada 30 s, cliente HTTP com `eventos`, `pedido`, `acao`; cria comanda de delivery ou retirada; idempotência por `rest.ifood_evento` e restrição única `(company_id, ifood_id)`.
- `mooduo/addons/mooduo_pos_restaurant/dmuch.py`: segundo adaptador com a mesma interface, usando a coluna `canal` (migração 0007).
- Pontos que tocam o canal: `settings.yaml`, `painel.py` (`delivery_por_canal`), `acesso_padrao.py`, `mooduo_module.yaml`.
- O código do iFood e da Delivery Much não foi exercitado contra a API real.

## Plano
1. Acesso: cadastro de parceiro, sandbox, YAML e documentação restrita.
2. Adaptador `food99.py` com a mesma interface de `dmuch.py`, sem alterar o `ifood.py`.
3. Vínculo do cardápio: definir a chave do item (equivalente ao `codigo_ifood`) quando a documentação chegar.
4. Testes com HTTP simulado, como os de iFood e Delivery Much.

## Já preparado (sem contrato de API)
- Migração `0015_99food_canal.sql`: novo valor `food99` no canal de `rest_ifood_pedido`.
- Campo `canal` com a opção 99Food em `models.py`.
- Seção "99Food, credenciais" em `settings.yaml` (client id, secret, código da loja). Sem chave de ativação: o adaptador entra depois.
- Painel de delivery com a chave "99Food".

## Riscos
- Acesso sem prazo; sem sandbox não há homologação.
- Webhook ou polling: se webhook, exigir reconciliação por polling.
- Multiempresa: tokens e credenciais por empresa; idempotência por empresa.
- Financeiro: taxas, comissão e repasse da 99Food não estudados.
- Sincronização: confirmar se os pedidos de delivery passam pelo outbox antes de implementar.
- Integrações de delivery existentes (iFood, Delivery Much) também não testadas em produção.

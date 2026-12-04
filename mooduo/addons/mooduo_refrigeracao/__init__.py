"""Refrigeração: loja de peças e assistência técnica de geladeira, freezer, ar-condicionado e câmara fria.

Ramo fino, sem tabelas nem colunas próprias (como o salão e a barbearia). Reaproveita o que a Mooduo já tem:

* a OS, a agenda, o orçamento de peças e mão de obra, a baixa de estoque e o recebimento são os do módulo de Serviços;
  o equipamento do cliente é um ativo do Serviços com o tipo "Equipamento de refrigeração" (tipo, capacidade, gás,
  tensão, local e garantia nos atributos); a solução aplicada é da OS do Serviços;
* a carga de gás é a quantidade do item de gás na OS (baixa o estoque e entra na nota), não um campo;
* os clientes e técnicos são o cadastro de parceiro; as peças são os produtos do Catálogo, na linha "Refrigeração" com
  uma sublinha por grupo (compressores, gases, tubos, capacitores…); o estoque é o mesmo do balcão.

O preço de atacado para o técnico e o bloqueio do limite de crédito são evoluções horizontais (etapas 2 e 3 do plano),
nos módulos donos do dado, desligadas por padrão.
"""

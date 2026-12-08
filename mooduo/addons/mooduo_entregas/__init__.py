"""Entregas: app que reúne as entregas ao cliente e os recebimentos do fornecedor (Fase 1).

Não tem tabelas próprias: o carrinho é o do pedido (``ped.carrinho`` e ``ped.carrinho_item``, em ``mooduo_fatura``), um por
pedido confirmado, e as regras de registrar, concluir, cancelar e reabrir são as de ``mooduo_fatura.servico``. O carrinho
não move estoque; quem baixa o estoque continua sendo a fatura.

Com o app instalado e ligado para a empresa, a lista de carrinhos (``/carrinhos``) passa a abrir dentro dele e as entradas
Entregas e Recebimentos saem dos menus de Vendas e Compras. Os grupos Usuário e Administrador nascem pelo
``mooduo_settings.acesso_padrao`` na instalação (quem já usa o sistema entra no Usuário).
"""

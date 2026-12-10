-- Registros de negócio com chatter nativo, usando os mesmos fios e permissões.
INSERT INTO msg_modelo (modelo, rotulo) VALUES
    ('core.parceiro', 'Contato'),
    ('core.produto', 'Produto'),
    ('venda.pedido', 'Pedido de venda'),
    ('compra.pedido', 'Pedido de compra'),
    ('fin.movimento', 'Fatura ou lançamento'),
    ('loc.contrato', 'Contrato de locação')
ON CONFLICT (modelo) DO NOTHING;

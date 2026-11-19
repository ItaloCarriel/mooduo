-- O carrinho some junto com o pedido; o item não trava a exclusão do produto.
ALTER TABLE ped_carrinho DROP CONSTRAINT IF EXISTS ped_carrinho_venda_id_fkey;
ALTER TABLE ped_carrinho ADD CONSTRAINT ped_carrinho_venda_id_fkey FOREIGN KEY (venda_id) REFERENCES venda_pedido(id) ON DELETE CASCADE;
ALTER TABLE ped_carrinho DROP CONSTRAINT IF EXISTS ped_carrinho_compra_id_fkey;
ALTER TABLE ped_carrinho ADD CONSTRAINT ped_carrinho_compra_id_fkey FOREIGN KEY (compra_id) REFERENCES compra_pedido(id) ON DELETE CASCADE;
ALTER TABLE ped_carrinho_item DROP CONSTRAINT IF EXISTS ped_carrinho_item_produto_id_fkey;
ALTER TABLE ped_carrinho_item ADD CONSTRAINT ped_carrinho_item_produto_id_fkey FOREIGN KEY (produto_id) REFERENCES core_produto(id) ON DELETE SET NULL;

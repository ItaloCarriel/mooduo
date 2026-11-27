-- Aviso da venda offline sincronizada (ex.: preço mudou no cadastro entre a venda e o envio).
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS aviso_sincronizacao text;

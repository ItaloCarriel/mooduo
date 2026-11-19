-- Responsável da entrada: um comprador do cadastro de parceiros.
ALTER TABLE entrada_nota ADD COLUMN responsavel_id uuid REFERENCES core_parceiro(id);

-- Cada caixa pode exigir saldo, sem mudar a configuração dos demais terminais.
ALTER TABLE fin_caixa ADD COLUMN validar_estoque boolean NOT NULL DEFAULT false;

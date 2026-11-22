-- Toda empresa e todo usuário têm o próprio cadastro em Parceiros (a empresa como pessoa jurídica, o usuário como funcionário).
-- A ligação fica na empresa e no usuário; um parceiro não serve a dois.

ALTER TABLE core_company ADD COLUMN parceiro_id uuid REFERENCES core_parceiro(id) ON DELETE SET NULL;
ALTER TABLE core_user    ADD COLUMN parceiro_id uuid REFERENCES core_parceiro(id) ON DELETE SET NULL;

CREATE UNIQUE INDEX core_company_parceiro ON core_company (parceiro_id) WHERE parceiro_id IS NOT NULL;
CREATE UNIQUE INDEX core_user_parceiro    ON core_user    (parceiro_id) WHERE parceiro_id IS NOT NULL;

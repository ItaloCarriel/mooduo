-- NFS-e Nacional: a chave de acesso (50 posições) só existe depois da autorização; o registro nasce com o Id da DPS
ALTER TABLE fiscal_emitido ADD COLUMN IF NOT EXISTS chave_acesso text;

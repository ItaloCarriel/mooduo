-- CPF/CNPJ na nota do PDV varejo (CPF-1): o que o caixa decidiu sobre o documento do consumidor.
--   informado : CPF/CNPJ válido digitado (ou do cliente escolhido) vai na nota;
--   sem_cpf   : o operador tocou em "Sem CPF" (só vale abaixo do limite de identificação);
--   pendente  : venda feita offline sem documento (o caixa não pôde perguntar); aparece na conciliação.
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS cpf_situacao text CHECK (cpf_situacao IN ('informado', 'sem_cpf', 'pendente'));
CREATE INDEX IF NOT EXISTS pos_venda_cpf_pendente ON pos_venda (company_id, paga_em) WHERE cpf_situacao = 'pendente';

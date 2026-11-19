-- Conta de recebimento e conta de pagamento da pessoa.
-- A abertura automática não está aqui: a regra de automação grava estes campos
-- quando o cliente é criado.

ALTER TABLE core_parceiro
  ADD COLUMN conta_recebimento_id uuid REFERENCES fin_conta (id),
  ADD COLUMN conta_pagamento_id uuid REFERENCES fin_conta (id);

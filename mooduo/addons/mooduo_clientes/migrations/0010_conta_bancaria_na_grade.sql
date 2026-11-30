-- Conta bancária da pessoa: uma só lista (a grade "Contas bancárias", clientes_conta_bancaria).
-- Os campos soltos de core_parceiro (banco, agencia, conta, digitos, documento_favorecido, favorecido_proprio) saem da
-- ficha. Aqui o que estava neles vira uma linha da grade, sem repetir a que já existe com o mesmo banco, agência,
-- conta e dígitos. Aditiva e idempotente: rodar de novo não cria nada. As colunas antigas ficam (depreciadas), sem apagar.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

INSERT INTO clientes_conta_bancaria (id, pessoa_id, banco, agencia, conta, digitos, documento_favorecido, favorecido_proprio)
SELECT gen_random_uuid(), p.id,
       coalesce(nullif(btrim(p.banco), ''), 'Banco não informado'),
       nullif(btrim(p.agencia), ''), nullif(btrim(p.conta), ''), nullif(btrim(p.digitos), ''),
       nullif(btrim(p.documento_favorecido), ''), coalesce(p.favorecido_proprio, false)
  FROM core_parceiro p
 WHERE (nullif(btrim(p.banco), '') IS NOT NULL OR nullif(btrim(p.agencia), '') IS NOT NULL
        OR nullif(btrim(p.conta), '') IS NOT NULL OR nullif(btrim(p.digitos), '') IS NOT NULL
        OR nullif(btrim(p.documento_favorecido), '') IS NOT NULL)
   AND NOT EXISTS (
       SELECT 1 FROM clientes_conta_bancaria c
        WHERE c.pessoa_id = p.id
          AND lower(btrim(c.banco)) = lower(coalesce(nullif(btrim(p.banco), ''), 'Banco não informado'))
          AND coalesce(btrim(c.agencia), '') = coalesce(btrim(p.agencia), '')
          AND coalesce(btrim(c.conta), '') = coalesce(btrim(p.conta), '')
          AND coalesce(btrim(c.digitos), '') = coalesce(btrim(p.digitos), ''));

COMMENT ON COLUMN core_parceiro.banco IS 'DEPRECADO: use clientes_conta_bancaria (grade Contas bancárias). Mantido só para conferência.';
COMMENT ON COLUMN core_parceiro.agencia IS 'DEPRECADO: use clientes_conta_bancaria.agencia.';
COMMENT ON COLUMN core_parceiro.conta IS 'DEPRECADO: use clientes_conta_bancaria.conta.';
COMMENT ON COLUMN core_parceiro.digitos IS 'DEPRECADO: use clientes_conta_bancaria.digitos.';
COMMENT ON COLUMN core_parceiro.documento_favorecido IS 'DEPRECADO: use clientes_conta_bancaria.documento_favorecido.';
COMMENT ON COLUMN core_parceiro.favorecido_proprio IS 'DEPRECADO: use clientes_conta_bancaria.favorecido_proprio.';

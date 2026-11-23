-- Tipos de ativo padrão (veículo, aparelho, pet) e seus atributos valem para todas as empresas.
-- Sem empresa = padrão do sistema. Cada empresa tinha o seu: une num só, o que tem mais atributos.
ALTER TABLE svc_ativo_tipo ALTER COLUMN company_id DROP NOT NULL;
ALTER TABLE svc_ativo_tipo ADD COLUMN IF NOT EXISTS shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED;
ALTER TABLE svc_ativo_atributo ALTER COLUMN company_id DROP NOT NULL;
ALTER TABLE svc_ativo_atributo ADD COLUMN IF NOT EXISTS shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED;

DO $$
DECLARE
  cod text;
  canon uuid;
  dup uuid;
BEGIN
  FOR cod IN SELECT codigo FROM svc_ativo_tipo WHERE codigo IN ('veiculo', 'aparelho', 'pet')
             GROUP BY codigo HAVING count(*) > 1 LOOP
    SELECT t.id INTO canon FROM svc_ativo_tipo t
     WHERE t.codigo = cod
     ORDER BY (SELECT count(*) FROM svc_ativo_atributo a WHERE a.tipo_id = t.id) DESC, t.id
     LIMIT 1;
    FOR dup IN SELECT id FROM svc_ativo_tipo WHERE codigo = cod AND id <> canon LOOP
      UPDATE svc_ativo SET tipo_id = canon WHERE tipo_id = dup;
      UPDATE svc_tipo SET tipo_ativo_id = canon WHERE tipo_ativo_id = dup;
      DELETE FROM svc_ativo_atributo WHERE tipo_id = dup;
      DELETE FROM svc_ativo_tipo WHERE id = dup;
    END LOOP;
  END LOOP;
END $$;

UPDATE svc_ativo_tipo SET company_id = NULL WHERE codigo IN ('veiculo', 'aparelho', 'pet');
UPDATE svc_ativo_atributo SET company_id = NULL
 WHERE tipo_id IN (SELECT id FROM svc_ativo_tipo WHERE company_id IS NULL);

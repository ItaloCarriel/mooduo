-- Evidência eletrônica separada da confirmação operacional e das cláusulas legadas.
CREATE TABLE loc_assinatura_cliente (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id uuid NOT NULL REFERENCES core_company(id),
  contrato_id uuid NOT NULL REFERENCES loc_contrato(id),
  emissor_id uuid NOT NULL REFERENCES core_user(id),
  token_hash text NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
  texto text NOT NULL CHECK (length(texto) > 0),
  texto_hash text NOT NULL CHECK (texto_hash ~ '^[0-9a-f]{64}$'),
  emitido_em timestamptz NOT NULL DEFAULT clock_timestamp(),
  expira_em timestamptz NOT NULL,
  revogado_em timestamptz,
  assinado_em timestamptz,
  nome text,
  cpf_final text,
  aceite text,
  prova_hash text,
  CHECK (expira_em > emitido_em),
  CHECK (assinado_em IS NULL OR (revogado_em IS NULL AND assinado_em >= emitido_em AND assinado_em < expira_em)),
  CHECK (
    (assinado_em IS NULL AND nome IS NULL AND cpf_final IS NULL AND aceite IS NULL AND prova_hash IS NULL)
    OR (assinado_em IS NOT NULL AND nome IS NOT NULL AND cpf_final IS NOT NULL
        AND cpf_final ~ '^[0-9]{4}$' AND aceite IS NOT NULL
        AND prova_hash IS NOT NULL AND prova_hash ~ '^[0-9a-f]{64}$')
  )
);
CREATE INDEX loc_assinatura_contrato ON loc_assinatura_cliente (company_id, contrato_id, emitido_em DESC);
CREATE UNIQUE INDEX loc_assinatura_uma_prova ON loc_assinatura_cliente (company_id, contrato_id)
  WHERE assinado_em IS NOT NULL;

ALTER TABLE loc_assinatura_cliente ENABLE ROW LEVEL SECURITY;
ALTER TABLE loc_assinatura_cliente FORCE ROW LEVEL SECURITY;
CREATE POLICY loc_assinatura_cliente_company ON loc_assinatura_cliente
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

CREATE FUNCTION loc_assinatura_preservar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'O histórico de assinatura não pode ser apagado.';
  END IF;
  IF OLD.revogado_em IS NOT NULL OR OLD.assinado_em IS NOT NULL
     OR (NEW.id, NEW.company_id, NEW.contrato_id, NEW.emissor_id, NEW.token_hash,
         NEW.texto, NEW.texto_hash, NEW.emitido_em, NEW.expira_em)
        IS DISTINCT FROM
        (OLD.id, OLD.company_id, OLD.contrato_id, OLD.emissor_id, OLD.token_hash,
         OLD.texto, OLD.texto_hash, OLD.emitido_em, OLD.expira_em) THEN
    RAISE EXCEPTION 'O histórico de assinatura não pode ser alterado.';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER loc_assinatura_preservar BEFORE UPDATE OR DELETE ON loc_assinatura_cliente
  FOR EACH ROW EXECUTE FUNCTION loc_assinatura_preservar();

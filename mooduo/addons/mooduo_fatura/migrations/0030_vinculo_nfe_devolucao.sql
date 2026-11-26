-- Vínculo fatura ↔ documento fiscal, tributos completos na linha da devolução, frete e infCpl.
-- 0030: a WIP do Claude em mooduo_fatura vai até 0028; a 0029 é da Fase 3 (devolução nos módulos).

ALTER TABLE fin_movimento
  ADD COLUMN IF NOT EXISTS entrada_nota_id uuid,
  ADD COLUMN IF NOT EXISTS emitido_id uuid,
  ADD COLUMN IF NOT EXISTS informacao_complementar text,
  ADD COLUMN IF NOT EXISTS frete_modalidade text NOT NULL DEFAULT '9',
  ADD COLUMN IF NOT EXISTS transportadora_id uuid REFERENCES core_parceiro(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS frete_veiculo_id uuid,
  ADD COLUMN IF NOT EXISTS frete_placa text,
  ADD COLUMN IF NOT EXISTS frete_uf text,
  ADD COLUMN IF NOT EXISTS frete_rntc text,
  ADD COLUMN IF NOT EXISTS vol_quantidade integer,
  ADD COLUMN IF NOT EXISTS vol_especie text,
  ADD COLUMN IF NOT EXISTS vol_marca text,
  ADD COLUMN IF NOT EXISTS vol_numeracao text,
  ADD COLUMN IF NOT EXISTS peso_liquido numeric(16,3),
  ADD COLUMN IF NOT EXISTS peso_bruto numeric(16,3);

ALTER TABLE fin_movimento DROP CONSTRAINT IF EXISTS fin_movimento_frete_modalidade_ck;
ALTER TABLE fin_movimento
  ADD CONSTRAINT fin_movimento_frete_modalidade_ck
    CHECK (frete_modalidade IN ('0','1','2','3','4','9'));

-- emitido_id não leva FK rígida: fiscal_emitido pode não existir neste nó / nesta ordem de migração
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'entrada_nota') THEN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fin_movimento_entrada_nota_fk') THEN
      ALTER TABLE fin_movimento
        ADD CONSTRAINT fin_movimento_entrada_nota_fk
        FOREIGN KEY (entrada_nota_id) REFERENCES entrada_nota(id) ON DELETE SET NULL;
    END IF;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'fiscal_emitido') THEN
    IF NOT EXISTS (
      SELECT 1 FROM pg_constraint WHERE conname = 'fin_movimento_emitido_fk'
    ) THEN
      ALTER TABLE fin_movimento
        ADD CONSTRAINT fin_movimento_emitido_fk
        FOREIGN KEY (emitido_id) REFERENCES fiscal_emitido(id) ON DELETE SET NULL;
    END IF;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'frete_veiculo') THEN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fin_movimento_frete_veiculo_fk') THEN
      ALTER TABLE fin_movimento
        ADD CONSTRAINT fin_movimento_frete_veiculo_fk
        FOREIGN KEY (frete_veiculo_id) REFERENCES frete_veiculo(id) ON DELETE SET NULL;
    END IF;
  END IF;
END$$;

CREATE INDEX IF NOT EXISTS fin_movimento_entrada_nota ON fin_movimento (entrada_nota_id) WHERE entrada_nota_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS fin_movimento_emitido ON fin_movimento (emitido_id) WHERE emitido_id IS NOT NULL;

-- preenche o vínculo que já existia do outro lado
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'entrada_nota') THEN
    UPDATE fin_movimento m
       SET entrada_nota_id = n.id
      FROM entrada_nota n
     WHERE n.movimento_id = m.id AND m.entrada_nota_id IS NULL;
  END IF;
END$$;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'fiscal_emitido') THEN
    UPDATE fin_movimento m
       SET emitido_id = e.id
      FROM fiscal_emitido e
     WHERE e.origem_modelo = 'fin.movimento' AND e.origem_id::text = m.id::text
       AND e.situacao = 'autorizada' AND e.documento IN ('nfe','nfce')
       AND m.emitido_id IS NULL;
  END IF;
END$$;

ALTER TABLE fin_movimento_linha
  ADD COLUMN IF NOT EXISTS entrada_item_id uuid,
  ADD COLUMN IF NOT EXISTS icms_st_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS icms_st_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS icms_reducao_base numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS ipi_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS ipi_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS pis_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS pis_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS cofins_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS cofins_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS cst_pis text,
  ADD COLUMN IF NOT EXISTS cst_cofins text,
  ADD COLUMN IF NOT EXISTS cst_ipi text,
  ADD COLUMN IF NOT EXISTS origem_chave text,
  ADD COLUMN IF NOT EXISTS origem_serie text,
  ADD COLUMN IF NOT EXISTS origem_numero text,
  ADD COLUMN IF NOT EXISTS origem_emissao date,
  ADD COLUMN IF NOT EXISTS origem_modelo text;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'entrada_item') THEN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fin_movimento_linha_entrada_item_fk') THEN
      ALTER TABLE fin_movimento_linha
        ADD CONSTRAINT fin_movimento_linha_entrada_item_fk
        FOREIGN KEY (entrada_item_id) REFERENCES entrada_item(id) ON DELETE SET NULL;
    END IF;
  END IF;
END$$;

-- Plano contábil, Etapa 4 (E3): imobilizado, depreciação e intangível fora do Realizável a longo prazo.
-- Só grupos e tipos das linhas compartilhadas (company_id nulo). Nenhum código de conta muda.
--   1. grupo 1.2.01 (RLP) passa ao intervalo 1.2.01.00 a 1.2.01.002;
--   2. grupo novo 1.2.1.004 "(-) DEPRECIAÇÃO ACUMULADA", filho de 1.2 (id determinístico: igual em todo nó);
--   3. pais e grupos iguais aos que models.reclassificar calcularia (1.2.01.003 a .006 → 1.2;
--      contas 1.2.1.004.* → grupo 1.2.1.004);
--   4. contas 1.2.1.004.* de asset_non_current a asset_fixed;
--   5. fin_conta_versao (histórico de código, nome e tipo com vigência) e a versão inicial de cada conta.
-- As cópias por empresa vão por `python -m mooduo contabil reagrupar --empresa`.
-- Idempotente. Reverso: migrations_reverso/0006_reverso.sql.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE IF NOT EXISTS fin_mig_0006_bkp (
  tabela       text NOT NULL,
  id           uuid NOT NULL,
  coluna       text NOT NULL,
  valor_antigo text,
  valor_novo   text,
  motivo       text,
  usuario_id   uuid,
  migrado_em   timestamptz NOT NULL DEFAULT now()
);

-- 5 (antes dos dados, para o histórico existir mesmo em banco vazio)
CREATE TABLE IF NOT EXISTS fin_conta_versao (
  id          uuid PRIMARY KEY,
  company_id  uuid REFERENCES core_company(id),
  conta_id    uuid NOT NULL REFERENCES fin_conta(id) ON DELETE CASCADE,
  codigo      text NOT NULL,
  nome        text NOT NULL,
  natureza    char(1) CHECK (natureza IN ('D', 'C')),
  tipo        text NOT NULL,
  valido_de   date NOT NULL,
  valido_ate  date,
  motivo      text,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  CHECK (valido_ate IS NULL OR valido_ate >= valido_de)
);
CREATE UNIQUE INDEX IF NOT EXISTS fin_conta_versao_aberta ON fin_conta_versao (conta_id) WHERE valido_ate IS NULL;
CREATE INDEX IF NOT EXISTS fin_conta_versao_company ON fin_conta_versao (company_id);
ALTER TABLE fin_conta_versao ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_conta_versao FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fin_conta_versao_visibilidade ON fin_conta_versao;
CREATE POLICY fin_conta_versao_visibilidade ON fin_conta_versao
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

DO $$
DECLARE
  g_rlp uuid;
  g_anc uuid;
  g_dep uuid := md5('mooduo:fin_grupo_conta:1.2.1.004')::uuid;
  r record;
BEGIN
  SELECT id INTO g_anc FROM fin_grupo_conta
   WHERE company_id IS NULL AND deleted_at IS NULL AND prefixo_inicial = '1.2' ORDER BY local_created_at LIMIT 1;
  IF g_anc IS NULL THEN
    RETURN;                                    -- banco sem o plano padrão: o plano_padrao.aplicar já semeia certo
  END IF;

  -- 1. faixa do RLP
  FOR r IN SELECT id, prefixo_inicial, prefixo_final FROM fin_grupo_conta
            WHERE company_id IS NULL AND deleted_at IS NULL AND prefixo_inicial = '1.2.01'
              AND coalesce(prefixo_final, '1.2.01') = '1.2.01'
  LOOP
    INSERT INTO fin_mig_0006_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo) VALUES
      ('fin_grupo_conta', r.id, 'prefixo_inicial', r.prefixo_inicial, '1.2.01.00', 'Etapa 4 (E3): faixa do RLP'),
      ('fin_grupo_conta', r.id, 'prefixo_final', r.prefixo_final, '1.2.01.002', 'Etapa 4 (E3): faixa do RLP');
    UPDATE fin_grupo_conta SET prefixo_inicial = '1.2.01.00', prefixo_final = '1.2.01.002' WHERE id = r.id;
  END LOOP;
  SELECT id INTO g_rlp FROM fin_grupo_conta
   WHERE company_id IS NULL AND deleted_at IS NULL AND prefixo_inicial = '1.2.01.00' ORDER BY local_created_at LIMIT 1;

  -- 2. grupo da depreciação acumulada
  IF NOT EXISTS (SELECT 1 FROM fin_grupo_conta WHERE company_id IS NULL AND deleted_at IS NULL
                    AND prefixo_inicial = '1.2.1.004') THEN
    INSERT INTO fin_grupo_conta (id, company_id, nome, prefixo_inicial, prefixo_final, grupo_pai_id, hlc, sync_status)
    VALUES (g_dep, NULL, '(-) DEPRECIAÇÃO ACUMULADA', '1.2.1.004', '1.2.1.004', g_anc, 'migracao', 'synced');
    INSERT INTO fin_mig_0006_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo)
    VALUES ('fin_grupo_conta', g_dep, 'criado', NULL, '1.2.1.004', 'Etapa 4 (E3): grupo novo');
  END IF;
  SELECT id INTO g_dep FROM fin_grupo_conta
   WHERE company_id IS NULL AND deleted_at IS NULL AND prefixo_inicial = '1.2.1.004' ORDER BY local_created_at LIMIT 1;

  -- 3. pais dos grupos 1.2.01.003 a .006 e grupo das contas 1.2.1.004.*
  FOR r IN SELECT id, grupo_pai_id FROM fin_grupo_conta
            WHERE company_id IS NULL AND deleted_at IS NULL
              AND prefixo_inicial IN ('1.2.01.003', '1.2.01.004', '1.2.01.005', '1.2.01.006')
              AND grupo_pai_id IS DISTINCT FROM g_anc
  LOOP
    INSERT INTO fin_mig_0006_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo)
    VALUES ('fin_grupo_conta', r.id, 'grupo_pai_id', r.grupo_pai_id::text, g_anc::text, 'Etapa 4 (E3)');
    UPDATE fin_grupo_conta SET grupo_pai_id = g_anc WHERE id = r.id;
  END LOOP;
  FOR r IN SELECT id, grupo_id, tipo FROM fin_conta
            WHERE company_id IS NULL AND codigo LIKE '1.2.1.004.%'
              AND (grupo_id IS DISTINCT FROM g_dep OR tipo = 'asset_non_current')
  LOOP
    IF r.grupo_id IS DISTINCT FROM g_dep THEN
      INSERT INTO fin_mig_0006_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo)
      VALUES ('fin_conta', r.id, 'grupo_id', r.grupo_id::text, g_dep::text, 'Etapa 4 (E3)');
      UPDATE fin_conta SET grupo_id = g_dep WHERE id = r.id;
    END IF;
    -- 4. tipo
    IF r.tipo = 'asset_non_current' THEN
      INSERT INTO fin_mig_0006_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo)
      VALUES ('fin_conta', r.id, 'tipo', r.tipo, 'asset_fixed', 'Etapa 4 (E3): tipo do CSV');
      UPDATE fin_conta SET tipo = 'asset_fixed' WHERE id = r.id;
    END IF;
  END LOOP;
END $$;

-- 5. versão inicial de cada conta: desde o primeiro lançamento ou, sem lançamento, desde a criação.
-- fin_movimento_linha é do mooduo_fatura (instalado depois deste módulo num banco novo): SQL dinâmico.
DO $$
BEGIN
  IF to_regclass('fin_movimento_linha') IS NULL THEN
    INSERT INTO fin_conta_versao (id, company_id, conta_id, codigo, nome, tipo, valido_de, motivo)
    SELECT gen_random_uuid(), c.company_id, c.id, c.codigo, c.nome, c.tipo,
           (coalesce(c.local_created_at, now()) AT TIME ZONE 'America/Manaus')::date, 'versão inicial'
      FROM fin_conta c
     WHERE NOT EXISTS (SELECT 1 FROM fin_conta_versao v WHERE v.conta_id = c.id);
  ELSE
    EXECUTE $q$
      INSERT INTO fin_conta_versao (id, company_id, conta_id, codigo, nome, tipo, valido_de, motivo)
      SELECT gen_random_uuid(), c.company_id, c.id, c.codigo, c.nome, c.tipo,
             coalesce((SELECT min(coalesce(l.data, m.data)) FROM fin_movimento_linha l
                         JOIN fin_movimento m ON m.id = l.movimento_id WHERE l.conta_id = c.id),
                      (coalesce(c.local_created_at, now()) AT TIME ZONE 'America/Manaus')::date),
             'versão inicial'
        FROM fin_conta c
       WHERE NOT EXISTS (SELECT 1 FROM fin_conta_versao v WHERE v.conta_id = c.id)$q$;
  END IF;
END $$;

-- data em que a nova apresentação passou a valer (nota de reclassificação do Balanço)
INSERT INTO fin_mig_0006_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo)
SELECT 'nota', '00000000-0000-0000-0000-000000000000', 'aplicada_em', NULL, (now() AT TIME ZONE 'America/Manaus')::date::text,
       'Etapa 4 (E3): data da nota de reclassificação'
 WHERE NOT EXISTS (SELECT 1 FROM fin_mig_0006_bkp WHERE tabela = 'nota')
   AND EXISTS (SELECT 1 FROM fin_mig_0006_bkp WHERE tabela <> 'nota');   -- banco novo já nasce na apresentação nova

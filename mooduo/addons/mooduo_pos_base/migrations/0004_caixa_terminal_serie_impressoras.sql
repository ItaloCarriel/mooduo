-- PDV: cadastro de caixas. Cada caixa tem número, série própria da NFC-e, o computador (terminal) onde roda e
-- a impressora de cada tipo de impressão. O computador se identifica por um token guardado no navegador;
-- aqui fica só o hash dele.

CREATE TABLE pos_terminal (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  nome          text NOT NULL,
  token_hash    text NOT NULL,
  estado        text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'ativo', 'bloqueado')),
  navegador     text,
  ultimo_ip     text,
  ultimo_acesso timestamptz,
  registrado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, token_hash)
);

ALTER TABLE fin_caixa
  ADD COLUMN numero              integer CHECK (numero BETWEEN 1 AND 999),
  ADD COLUMN serie_nfce          integer CHECK (serie_nfce BETWEEN 1 AND 889),
  ADD COLUMN nfce_numero_inicial integer NOT NULL DEFAULT 1 CHECK (nfce_numero_inicial >= 1),
  ADD COLUMN terminal_id         uuid REFERENCES pos_terminal(id) ON DELETE SET NULL;

-- Caixas que já existem: numeração por empresa. O primeiro mantém a série que a empresa já usava na NFC-e
-- (configuração ou a última nota emitida), para a numeração fiscal não voltar ao início.
DO $$
DECLARE emp record; cx record; usado int[]; serie int; n int;
BEGIN
  FOR emp IN SELECT DISTINCT company_id FROM fin_caixa LOOP
    usado := ARRAY[]::int[];
    n := 0;
    FOR cx IN SELECT id FROM fin_caixa WHERE company_id = emp.company_id ORDER BY local_created_at, codigo, id LOOP
      n := n + 1;
      IF n = 1 THEN
        SELECT COALESCE(
                 (SELECT (value #>> '{}')::int FROM settings_value
                   WHERE company_id = emp.company_id AND key = 'fiscal.serie_nfce'
                     AND (value #>> '{}') ~ '^[0-9]{1,3}$'),
                 (SELECT serie FROM fiscal_emitido
                   WHERE company_id = emp.company_id AND documento = 'nfce' AND serie IS NOT NULL
                   ORDER BY criado_em DESC NULLS LAST LIMIT 1),
                 1) INTO serie;
        IF serie NOT BETWEEN 1 AND 889 THEN serie := 1; END IF;
      ELSE
        serie := n;
        WHILE serie = ANY (usado) LOOP serie := serie + 1; END LOOP;
      END IF;
      usado := usado || serie;
      UPDATE fin_caixa SET numero = n, serie_nfce = serie WHERE id = cx.id;
    END LOOP;
  END LOOP;
END $$;

CREATE UNIQUE INDEX fin_caixa_numero ON fin_caixa (company_id, numero) WHERE numero IS NOT NULL;
CREATE UNIQUE INDEX fin_caixa_serie_nfce ON fin_caixa (company_id, serie_nfce) WHERE serie_nfce IS NOT NULL;
-- um computador opera um caixa só
CREATE UNIQUE INDEX fin_caixa_terminal ON fin_caixa (terminal_id) WHERE terminal_id IS NOT NULL;

CREATE TABLE pos_caixa_impressora (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  caixa_id    uuid NOT NULL REFERENCES fin_caixa(id) ON DELETE CASCADE,
  tipo        text NOT NULL CHECK (tipo IN (
                'nfce', 'comprovante', 'abertura', 'sangria', 'suprimento', 'fechamento', 'cancelamento', 'relatorio')),
  impressora  text,
  papel       text NOT NULL DEFAULT '80mm' CHECK (papel IN ('80mm', '58mm', 'a4')),
  copias      integer NOT NULL DEFAULT 1 CHECK (copias BETWEEN 1 AND 5),
  automatico  boolean NOT NULL DEFAULT true,
  UNIQUE (caixa_id, tipo)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['pos_terminal', 'pos_caixa_impressora'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;

-- mooduo_studio 0.3.0 — Automação como no Odoo: ações do servidor (com "várias ações"), ações programadas e regras de automação.

-- Ação do servidor "Executar várias ações": as filhas rodam em ordem sobre os mesmos registros.
ALTER TABLE studio_action DROP CONSTRAINT IF EXISTS studio_action_kind_check;
ALTER TABLE studio_action ADD CONSTRAINT studio_action_kind_check
  CHECK (kind IN ('atualizar', 'criar', 'codigo', 'enviar', 'varias'));

CREATE TABLE studio_action_child (
  action_id uuid NOT NULL REFERENCES studio_action(id) ON DELETE CASCADE,
  child_id  uuid NOT NULL REFERENCES studio_action(id) ON DELETE RESTRICT,
  sequence  integer NOT NULL DEFAULT 10,
  PRIMARY KEY (action_id, child_id)
);

-- Regras de automação (base.automation): gatilho + filtros + ações do servidor.
CREATE TABLE studio_automation (
  id              uuid PRIMARY KEY,
  module          text NOT NULL REFERENCES studio_module(name),
  name            text NOT NULL,
  model           text NOT NULL,
  trigger         text NOT NULL CHECK (trigger IN ('ao_criar', 'ao_alterar', 'ao_criar_ou_alterar', 'ao_arquivar', 'por_tempo')),
  trigger_fields  jsonb NOT NULL DEFAULT '[]',   -- "Quando mudar": só dispara se algum destes campos mudou
  pre_domain      jsonb NOT NULL DEFAULT '[]',   -- "Antes da atualização": o registro já precisava passar neste filtro
  domain          jsonb NOT NULL DEFAULT '[]',   -- "Aplicar em": o registro (depois da mudança) precisa passar neste filtro
  time_field      text,                          -- por_tempo: campo de data/hora de referência
  delay_number    integer NOT NULL DEFAULT 0,
  delay_unit      text NOT NULL DEFAULT 'dias' CHECK (delay_unit IN ('minutos', 'horas', 'dias', 'semanas', 'meses')),
  delay_direction text NOT NULL DEFAULT 'depois' CHECK (delay_direction IN ('depois', 'antes')),
  last_run        timestamptz NOT NULL DEFAULT now(),
  active          boolean NOT NULL DEFAULT true,
  sequence        integer NOT NULL DEFAULT 10,
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE studio_automation_action (
  automation_id uuid NOT NULL REFERENCES studio_automation(id) ON DELETE CASCADE,
  action_id     uuid NOT NULL REFERENCES studio_action(id) ON DELETE RESTRICT,
  sequence      integer NOT NULL DEFAULT 10,
  PRIMARY KEY (automation_id, action_id)
);

-- Ações programadas (ir.cron): rodam uma ação do servidor de tempos em tempos, em uma empresa.
CREATE TABLE studio_cron (
  id              uuid PRIMARY KEY,
  module          text NOT NULL REFERENCES studio_module(name),
  name            text NOT NULL,
  action_id       uuid NOT NULL REFERENCES studio_action(id) ON DELETE RESTRICT,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  interval_number integer NOT NULL DEFAULT 1 CHECK (interval_number > 0),
  interval_type   text NOT NULL DEFAULT 'horas' CHECK (interval_type IN ('minutos', 'horas', 'dias', 'semanas', 'meses')),
  next_run        timestamptz NOT NULL DEFAULT now(),
  last_run        timestamptz,
  last_status     text CHECK (last_status IN ('ok', 'erro')),
  last_error      text,
  active          boolean NOT NULL DEFAULT true,
  priority        integer NOT NULL DEFAULT 5,
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX studio_cron_due ON studio_cron (next_run) WHERE active;

-- O que era "gatilho" dentro da ação do servidor passa a ser uma regra de automação ligada à ação.
WITH moved AS (
  SELECT id AS action_id, gen_random_uuid() AS auto_id, module, name, model, trigger, trigger_fields, domain
    FROM studio_action WHERE trigger <> 'manual'
), ins AS (
  INSERT INTO studio_automation (id, module, name, model, trigger, trigger_fields, domain)
  SELECT auto_id, module, name, model, trigger, trigger_fields, domain FROM moved RETURNING id
)
INSERT INTO studio_automation_action (automation_id, action_id) SELECT auto_id, action_id FROM moved;

UPDATE studio_action SET trigger = 'manual', trigger_fields = '[]', domain = '[]' WHERE trigger <> 'manual';

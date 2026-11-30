-- Módulos por empresa conforme o ramo de atividade do cadastro (mooduo_core/segmentos.py).
-- A instalação continua por banco (mooduo_module_state); aqui fica o que cada empresa usa.
-- Empresa sem linhas = ainda não configurada: vê tudo que está instalado (como antes).
-- (0014 fica para a branch agente/claude/loja-roupas, que já usa esse número.)

ALTER TABLE core_company ADD COLUMN IF NOT EXISTS atividade text;

CREATE TABLE IF NOT EXISTS core_company_module (
  company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
  module     text NOT NULL,
  ativo      boolean NOT NULL,
  origem     text NOT NULL DEFAULT 'segmento' CHECK (origem IN ('segmento', 'manual', 'em_uso', 'backfill')),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, module)
);

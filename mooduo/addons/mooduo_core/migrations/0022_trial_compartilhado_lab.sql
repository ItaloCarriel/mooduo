-- Fundação inerte de avaliação por usuário/empresa. Não cria usuários,
-- não ativa trial e não instala políticas de acesso ainda.
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS trial_controlado boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS core_trial_grant (
  request_id uuid PRIMARY KEY,
  user_id uuid NOT NULL UNIQUE REFERENCES core_user(id),
  company_id uuid NOT NULL UNIQUE REFERENCES core_company(id),
  modulos text[] NOT NULL CHECK (cardinality(modulos) BETWEEN 1 AND 9),
  estado text NOT NULL CHECK (estado IN ('preparando','ativo','revogado')),
  inicio timestamptz,
  expira timestamptz,
  CHECK ((inicio IS NULL AND expira IS NULL AND estado <> 'ativo')
         OR (inicio IS NOT NULL AND expira IS NOT NULL AND expira = inicio + interval '72 hours'))
);
-- Não registrar no ORM, não oferecer DDL/CRUD no Studio.
-- A escrita do grant e a proteção do papel SQL serão objeto de etapa própria.

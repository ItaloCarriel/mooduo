-- mooduo_core 0.4.0 — erros guardados no banco (Configurações › Técnico › Logs de erro).
-- Global da instalação (sem empresa/RLS): é diagnóstico técnico, só administradores veem.
-- Erros iguais (mesma "impressão digital") somam em ``ocorrencias`` enquanto estão novos.

CREATE TABLE mooduo_log_erro (
  id            bigserial PRIMARY KEY,
  fingerprint   text NOT NULL,
  primeira_vez  timestamptz NOT NULL DEFAULT now(),
  ultima_vez    timestamptz NOT NULL DEFAULT now(),
  ocorrencias   integer NOT NULL DEFAULT 1,
  nivel         text NOT NULL CHECK (nivel IN ('error', 'warning')),
  origem        text NOT NULL CHECK (origem IN ('server', 'client', 'relay', 'cloud')),
  metodo        text,
  caminho       text,
  http_status   integer,
  mensagem      text NOT NULL,
  traceback     text,
  request_id    text,
  user_id       uuid,
  user_login    text,
  company_id    uuid,
  detalhe       jsonb NOT NULL DEFAULT '{}',
  situacao      text NOT NULL DEFAULT 'nova' CHECK (situacao IN ('nova', 'corrigida')),
  corrigida_em  timestamptz,
  corrigida_por text
);
CREATE UNIQUE INDEX mooduo_log_erro_nova_fp ON mooduo_log_erro (fingerprint) WHERE situacao = 'nova';
CREATE INDEX mooduo_log_erro_ultima ON mooduo_log_erro (ultima_vez DESC);

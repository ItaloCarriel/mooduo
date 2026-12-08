-- mooduo_whatsapp 0.1.0 — WhatsApp pela Cloud API oficial da Meta (módulo opcional).
-- A fila continua sendo svc_notificacao (módulo de Serviços); aqui entram o id da mensagem na Meta e o estado de
-- entrega, os modelos aprovados, a janela de 24 h por número e os eventos recebidos pelo webhook.
-- Nada daqui é publicado na sincronização.

ALTER TABLE svc_notificacao
  ADD COLUMN IF NOT EXISTS wa_tipo          text,          -- tipo de aviso para escolher o modelo (vazio: deduzido)
  ADD COLUMN IF NOT EXISTS wa_mensagem_id   text,          -- wamid devolvido pela Meta (teste-… = envio simulado)
  ADD COLUMN IF NOT EXISTS entrega_estado   text,          -- sent | delivered | read | failed (webhook)
  ADD COLUMN IF NOT EXISTS entrega_em       timestamptz,
  ADD COLUMN IF NOT EXISTS entrega_erro     text;
ALTER TABLE svc_notificacao DROP CONSTRAINT IF EXISTS svc_notificacao_entrega_estado_check;
ALTER TABLE svc_notificacao ADD CONSTRAINT svc_notificacao_entrega_estado_check
  CHECK (entrega_estado IS NULL OR entrega_estado IN ('sent', 'delivered', 'read', 'failed'));
CREATE INDEX IF NOT EXISTS svc_notificacao_wa_mensagem ON svc_notificacao (company_id, wa_mensagem_id)
  WHERE wa_mensagem_id IS NOT NULL;

-- Modelos aprovados na Meta, ligados ao tipo de aviso do Mooduo.
CREATE TABLE IF NOT EXISTS wa_modelo (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  tipo         text NOT NULL,                 -- ex.: oficina_pronta, aprovacao, lembrete, confirmacao, padrao, * (todos)
  nome_meta    text NOT NULL,                 -- nome do modelo aprovado na Meta
  idioma       text NOT NULL DEFAULT 'pt_BR',
  parametros   jsonb NOT NULL DEFAULT '["texto"]'::jsonb,  -- ordem das variáveis {{1}}, {{2}}… do corpo
  status_meta  text NOT NULL DEFAULT 'PENDENTE'
               CHECK (status_meta IN ('PENDENTE', 'APPROVED', 'REJECTED', 'PAUSED', 'DISABLED')),
  ativo        boolean NOT NULL DEFAULT true,
  atualizado_em timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS wa_modelo_tipo ON wa_modelo (company_id, tipo);

-- Janela de atendimento de 24 h: última mensagem recebida do cliente, por número.
CREATE TABLE IF NOT EXISTS wa_janela (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  numero             text NOT NULL,
  ultima_entrada_em  timestamptz NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS wa_janela_numero ON wa_janela (company_id, numero);

-- Eventos recebidos pelo webhook da Meta (bruto gravado antes de processar). company_id vazio = número desconhecido
-- ou repetido em mais de uma empresa: fica registrado para conferência, nunca descartado.
CREATE TABLE IF NOT EXISTS wa_evento_entrada (
  id                uuid PRIMARY KEY,
  company_id        uuid REFERENCES core_company(id),
  phone_number_id   text,
  tipo              text NOT NULL,             -- status | mensagem | modelo | outro
  chave             text,                      -- idempotência: wamid:estado, wamid da entrada…
  bruto             jsonb NOT NULL,
  recebido_em       timestamptz NOT NULL DEFAULT now(),
  processado_em     timestamptz,
  resultado         text
);
CREATE UNIQUE INDEX IF NOT EXISTS wa_evento_entrada_chave ON wa_evento_entrada (chave) WHERE chave IS NOT NULL;
CREATE INDEX IF NOT EXISTS wa_evento_entrada_numero ON wa_evento_entrada (phone_number_id, recebido_em DESC);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['wa_modelo', 'wa_janela', 'wa_evento_entrada'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())) '
                   'WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;

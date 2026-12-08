-- mooduo_whatsapp 0002 — revisão do PR #222.
-- B1: o token de acesso da Cloud API sai de settings_value (que a sincronização publica) e passa para wa_credencial,
--     cifrado. A chave antiga da Evolution (servicos.wa_chave) vai, cifrada, para wa_credencial_arquivo.
--     A cópia e a cifra são feitas em Python (mooduo_whatsapp/credenciais.py), com o mesmo Fernet do mooduo_email,
--     porque o SQL não tem essa cifra. As duas tabelas ficam fora da sincronização (nenhum modelo publica).
-- B2: wa_evento_entrada passa a exigir empresa. Eventos sem empresa (número desconhecido ou repetido) vão para
--     wa_evento_quarentena, que só o webhook/roteador acessa, com a marca de sessão mooduo.wa_sistema = '1'.

CREATE TABLE IF NOT EXISTS wa_credencial (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  phone_number_id  text,
  waba_id          text,
  token_enc        text,                       -- token de acesso cifrado (Fernet); nunca vai para a tela
  kid              text,                       -- identificação da chave de cifra usada
  criado_em        timestamptz NOT NULL DEFAULT now(),
  atualizado_em    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS wa_credencial_empresa ON wa_credencial (company_id);

CREATE TABLE IF NOT EXISTS wa_credencial_arquivo (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  origem           text NOT NULL,              -- chave de settings de onde veio (ex.: servicos.wa_chave)
  valor_enc        text NOT NULL,              -- valor antigo cifrado (Fernet)
  kid              text,
  arquivado_em     timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS wa_credencial_arquivo_origem ON wa_credencial_arquivo (company_id, origem);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['wa_credencial', 'wa_credencial_arquivo'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
                   'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;

-- B2: quarentena. Sem acesso pelas empresas: a política só libera quando a sessão marca mooduo.wa_sistema = '1'
-- (SET LOCAL feito só pelo webhook). O papel da aplicação é dono das tabelas e não há papel de sistema separado,
-- então REVOKE não resolveria; FORCE RLS vale também para o dono.
CREATE TABLE IF NOT EXISTS wa_evento_quarentena (
  id                uuid PRIMARY KEY,
  phone_number_id   text,
  tipo              text NOT NULL,
  chave             text,
  motivo            text NOT NULL,             -- número desconhecido | número em mais de uma empresa
  bruto             jsonb NOT NULL,
  recebido_em       timestamptz NOT NULL DEFAULT now(),
  processado_em     timestamptz,
  resultado         text
);
CREATE UNIQUE INDEX IF NOT EXISTS wa_evento_quarentena_chave ON wa_evento_quarentena (chave) WHERE chave IS NOT NULL;
CREATE INDEX IF NOT EXISTS wa_evento_quarentena_numero ON wa_evento_quarentena (phone_number_id, recebido_em DESC);
ALTER TABLE wa_evento_quarentena ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evento_quarentena FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS wa_evento_quarentena_sistema ON wa_evento_quarentena;
CREATE POLICY wa_evento_quarentena_sistema ON wa_evento_quarentena
  USING (current_setting('mooduo.wa_sistema', true) = '1')
  WITH CHECK (current_setting('mooduo.wa_sistema', true) = '1');

-- Move os eventos antigos sem empresa (nada é apagado: só muda de tabela, dentro da mesma migração).
SELECT set_config('mooduo.wa_sistema', '1', true);
INSERT INTO wa_evento_quarentena (id, phone_number_id, tipo, chave, motivo, bruto, recebido_em, processado_em, resultado)
SELECT id, phone_number_id, tipo, chave, coalesce(resultado, 'número desconhecido'), bruto, recebido_em,
       processado_em, resultado
  FROM wa_evento_entrada WHERE company_id IS NULL
ON CONFLICT DO NOTHING;
DELETE FROM wa_evento_entrada WHERE company_id IS NULL;
SELECT set_config('mooduo.wa_sistema', '', true);

ALTER TABLE wa_evento_entrada ALTER COLUMN company_id SET NOT NULL;

-- As políticas da 0001 liberavam linhas com company_id nulo para todas as empresas. Agora só a própria empresa.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['wa_modelo', 'wa_janela', 'wa_evento_entrada'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
                   'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
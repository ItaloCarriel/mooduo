-- Incoming official messages visible in Chat, without inserting contacts into core_user.
CREATE TABLE IF NOT EXISTS wa_chat_conversa (
 id uuid PRIMARY KEY,
 company_id uuid NOT NULL REFERENCES core_company(id),
 phone_number_id text NOT NULL,
 contato text NOT NULL,
 ultima_entrada_em timestamptz,
 UNIQUE (company_id,phone_number_id,contato),
 UNIQUE (company_id,id)
);
CREATE TABLE IF NOT EXISTS wa_chat_item (
 id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 direcao text NOT NULL CHECK (direcao IN ('entrada','rascunho','simulada')),
 chave text NOT NULL,
 corpo text NOT NULL DEFAULT '',
 media_tipo text,
 media_id text,
 media_nome text,
 mensagem_externa_id text,
 autor uuid REFERENCES core_user(id),
 criada_em timestamptz NOT NULL,
 FOREIGN KEY (company_id,conversa_id) REFERENCES wa_chat_conversa(company_id,id),
 UNIQUE (company_id,conversa_id,direcao,chave)
);
CREATE INDEX IF NOT EXISTS wa_chat_item_recente ON wa_chat_item(company_id,conversa_id,criada_em DESC,id DESC);
CREATE INDEX IF NOT EXISTS wa_chat_conversa_recente ON wa_chat_conversa(company_id,ultima_entrada_em DESC,id);
DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['wa_chat_conversa','wa_chat_item'] LOOP
   EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
   EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
   EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_empresa', t);
   EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_empresa', t);
 END LOOP;
END $$;


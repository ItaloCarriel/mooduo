-- Local inbox read state (not a WhatsApp provider receipt). Laboratory migration.
-- The volatile DEFAULT rewrites existing rows once, without reading around FORCE RLS.
-- Existing rows had no local receipt order. Their order is deliberately unspecified;
-- newly inserted items acquire an order under the exact conversation lock.
CREATE SEQUENCE wa_evo_item_ordem_local_seq AS bigint CACHE 1;
ALTER TABLE wa_evo_item ADD COLUMN ordem_local bigint NOT NULL
 DEFAULT nextval('wa_evo_item_ordem_local_seq');
ALTER SEQUENCE wa_evo_item_ordem_local_seq OWNED BY wa_evo_item.ordem_local;
ALTER TABLE wa_evo_item ALTER COLUMN ordem_local DROP DEFAULT;
ALTER TABLE wa_evo_item ADD CHECK (ordem_local > 0);
CREATE UNIQUE INDEX wa_evo_item_ordem_local_unica ON wa_evo_item(ordem_local);
CREATE INDEX wa_evo_item_entrada_ordem ON wa_evo_item(company_id,conta_id,conversa_id,ordem_local)
 WHERE direcao='entrada';
ALTER TABLE wa_evo_item ADD CONSTRAINT wa_evo_item_escopo_leitura
 UNIQUE(company_id,conta_id,conversa_id,id,direcao);

CREATE FUNCTION wa_evo_atribuir_ordem_local() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  -- Lock before allocating; a later transaction for this conversation cannot
  -- allocate and commit a newer order before the earlier transaction completes.
  PERFORM 1 FROM wa_evo_conversa WHERE company_id=NEW.company_id AND conta_id=NEW.conta_id
    AND id=NEW.conversa_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Conversa indisponível'; END IF;
  NEW.ordem_local := nextval('wa_evo_item_ordem_local_seq');
  RETURN NEW;
END $$;
CREATE TRIGGER wa_evo_item_ordem_atribuir BEFORE INSERT ON wa_evo_item
 FOR EACH ROW EXECUTE FUNCTION wa_evo_atribuir_ordem_local();
CREATE FUNCTION wa_evo_preservar_ordem_local() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.company_id,NEW.conta_id,NEW.conversa_id,NEW.id,NEW.direcao,NEW.ordem_local)
     IS DISTINCT FROM (OLD.company_id,OLD.conta_id,OLD.conversa_id,OLD.id,OLD.direcao,OLD.ordem_local)
  THEN RAISE EXCEPTION 'Ordem local e escopo da mensagem são imutáveis'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER wa_evo_item_ordem_preservar BEFORE UPDATE OF company_id,conta_id,conversa_id,id,direcao,ordem_local
 ON wa_evo_item FOR EACH ROW EXECUTE FUNCTION wa_evo_preservar_ordem_local();

CREATE TABLE wa_evo_conversa_usuario (
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 user_id uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
 cursor_local bigint NOT NULL DEFAULT 0 CHECK(cursor_local >= 0),
 favorita boolean NOT NULL DEFAULT false,
 PRIMARY KEY(company_id,conta_id,conversa_id,user_id),
 FOREIGN KEY(company_id,conta_id,conversa_id) REFERENCES wa_evo_conversa(company_id,conta_id,id) ON DELETE CASCADE
);
-- Above the contiguous cursor, remember only individual inbound IDs actually viewed.
-- This covers late arrivals and history pagination without falsely clearing unseen items.
CREATE TABLE wa_evo_entrada_vista (
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 user_id uuid NOT NULL,
 item_id uuid NOT NULL,
 direcao text NOT NULL DEFAULT 'entrada' CHECK(direcao='entrada'),
 PRIMARY KEY(company_id,conta_id,conversa_id,user_id,item_id),
 FOREIGN KEY(company_id,conta_id,conversa_id,user_id)
   REFERENCES wa_evo_conversa_usuario(company_id,conta_id,conversa_id,user_id) ON DELETE CASCADE,
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id,direcao)
   REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id,direcao) ON DELETE CASCADE
);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['wa_evo_conversa_usuario','wa_evo_entrada_vista'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  -- Missing settings deny all. env.user_id is native transaction-local context;
  -- active scope is set only by the local state service after admin/config checks.
  EXECUTE format('CREATE POLICY %I ON %I USING (company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting(''mooduo.evo_estado_empresa'',true) AND user_id::text=current_setting(''mooduo.user_id'',true)) WITH CHECK (company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting(''mooduo.evo_estado_empresa'',true) AND user_id::text=current_setting(''mooduo.user_id'',true))',t||'_escopo_usuario',t);
 END LOOP;
END $$;

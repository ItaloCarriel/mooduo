-- Synthetic observations only. Does not update accepted/sent/read state or the
-- external echo/legacy receipt tables; 0016/0017 vetoes remain fully intact.
CREATE TABLE wa_evo_midia_obs_lab (
 item_id uuid PRIMARY KEY,
 company_id uuid NOT NULL, conta_id uuid NOT NULL, conversa_id uuid NOT NULL,
 tipo text NOT NULL CHECK(tipo IN ('imagem','audio','documento')),
 origem text NOT NULL DEFAULT 'laboratorio' CHECK(origem='laboratorio'),
 ack_id text NOT NULL CHECK(length(ack_id) BETWEEN 1 AND 256 AND ack_id COLLATE "C" !~ '[^A-Za-z0-9_-]'),
 provider_id text NOT NULL CHECK(length(provider_id) BETWEEN 1 AND 128 AND provider_id COLLATE "C" !~ '[^A-Za-z0-9_-]'),
 conta_ref text NOT NULL CHECK(length(conta_ref)=64 AND conta_ref COLLATE "C" !~ '[^0-9a-f]'),
 destino text NOT NULL CHECK(destino COLLATE "C" ~ '^[1-9][0-9]{6,14}$'),
 eco_item_id uuid, nivel smallint CHECK(nivel IN (1,2)),
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id)
    REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id),
 FOREIGN KEY(company_id,conta_id,conversa_id,eco_item_id)
    REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id),
 CHECK(eco_item_id IS NOT NULL OR nivel IS NOT NULL),
 CHECK(eco_item_id IS NULL OR eco_item_id<>item_id)
);
ALTER TABLE wa_evo_midia_obs_lab ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_midia_obs_lab FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_midia_obs_lab_read ON wa_evo_midia_obs_lab FOR SELECT
 USING(company_id=ANY(mooduo_allowed_companies())
       AND company_id::text=current_setting('mooduo.evo_obs_lab_empresa',true));
CREATE POLICY wa_evo_midia_obs_lab_insert ON wa_evo_midia_obs_lab FOR INSERT
 WITH CHECK(company_id=ANY(mooduo_allowed_companies())
       AND company_id::text=current_setting('mooduo.evo_obs_lab_empresa',true)
       AND current_setting('mooduo.user_id',true)='');
CREATE POLICY wa_evo_midia_obs_lab_update ON wa_evo_midia_obs_lab FOR UPDATE
 USING(company_id=ANY(mooduo_allowed_companies())
       AND company_id::text=current_setting('mooduo.evo_obs_lab_empresa',true)
       AND current_setting('mooduo.user_id',true)='')
 WITH CHECK(company_id=ANY(mooduo_allowed_companies())
       AND company_id::text=current_setting('mooduo.evo_obs_lab_empresa',true)
       AND current_setting('mooduo.user_id',true)='');

CREATE FUNCTION wa_evo_midia_obs_lab_prova() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF current_database() NOT LIKE 'mooduo_test%' OR
    current_setting('mooduo.evo_obs_lab',true) IS DISTINCT FROM '1' OR
    current_setting('mooduo.user_id',true) IS DISTINCT FROM ''
 THEN RAISE EXCEPTION 'Observacao restrita ao laboratorio'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM wa_evo_item i
   JOIN wa_evo_saida_anexo a ON a.company_id=i.company_id AND a.conta_id=i.conta_id AND a.conversa_id=i.conversa_id AND a.item_id=i.id
   JOIN wa_evo_conta co ON co.company_id=i.company_id AND co.id=i.conta_id
   JOIN wa_evo_conversa c ON c.company_id=i.company_id AND c.conta_id=i.conta_id AND c.id=i.conversa_id
   WHERE i.company_id=NEW.company_id AND i.conta_id=NEW.conta_id AND i.conversa_id=NEW.conversa_id AND i.id=NEW.item_id
    AND i.direcao='saida' AND i.tipo_saida=NEW.tipo AND a.tipo=NEW.tipo AND i.envio_estado='incerto'
    AND i.midia_token IS NOT NULL AND i.midia_terminal_em IS NOT NULL AND i.midia_ack_id=NEW.ack_id
    AND co.ativo AND co.conta_ref=NEW.conta_ref AND co.provider_id=NEW.provider_id
    AND a.conta_ref=NEW.conta_ref AND a.destino=NEW.destino AND c.contato=NEW.destino AND c.consentido_em IS NOT NULL
 ) THEN RAISE EXCEPTION 'ACK sintetico tipado nao confirmado'; END IF;
 -- An external row with the same ID is not an echo candidate unless the
 -- conversation and stored media type match, even for receipt-only evidence.
 IF EXISTS (
   SELECT 1 FROM wa_evo_item e LEFT JOIN wa_evo_media m
    ON m.company_id=e.company_id AND m.conta_id=e.conta_id AND m.conversa_id=e.conversa_id AND m.item_id=e.id
   WHERE e.company_id=NEW.company_id AND e.conta_id=NEW.conta_id AND e.direcao='saida_externa'
     AND e.id_externo=NEW.ack_id AND (e.conversa_id<>NEW.conversa_id OR m.tipo IS DISTINCT FROM NEW.tipo)
 ) THEN RAISE EXCEPTION 'Eco externo conflitante'; END IF;
 IF NEW.eco_item_id IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM wa_evo_item e JOIN wa_evo_media m
    ON m.company_id=e.company_id AND m.conta_id=e.conta_id AND m.conversa_id=e.conversa_id AND m.item_id=e.id
   WHERE e.company_id=NEW.company_id AND e.conta_id=NEW.conta_id AND e.conversa_id=NEW.conversa_id
     AND e.id=NEW.eco_item_id AND e.direcao='saida_externa' AND e.id_externo=NEW.ack_id AND m.tipo=NEW.tipo
 ) THEN RAISE EXCEPTION 'Eco externo nao confirmado'; END IF;
 IF TG_OP='UPDATE' THEN
  IF ROW(OLD.item_id,OLD.company_id,OLD.conta_id,OLD.conversa_id,OLD.tipo,OLD.origem,OLD.ack_id,OLD.provider_id,OLD.conta_ref,OLD.destino)
     IS DISTINCT FROM
     ROW(NEW.item_id,NEW.company_id,NEW.conta_id,NEW.conversa_id,NEW.tipo,NEW.origem,NEW.ack_id,NEW.provider_id,NEW.conta_ref,NEW.destino)
     OR (OLD.eco_item_id IS NOT NULL AND OLD.eco_item_id IS DISTINCT FROM NEW.eco_item_id)
     OR (OLD.nivel IS NOT NULL AND (NEW.nivel IS NULL OR NEW.nivel<OLD.nivel))
  THEN RAISE EXCEPTION 'Observacao sintetica imutavel ou regressiva'; END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_midia_obs_lab_prova BEFORE INSERT OR UPDATE ON wa_evo_midia_obs_lab
 FOR EACH ROW EXECUTE FUNCTION wa_evo_midia_obs_lab_prova();
CREATE TRIGGER wa_evo_midia_obs_lab_imutavel BEFORE DELETE OR TRUNCATE ON wa_evo_midia_obs_lab
 FOR EACH STATEMENT EXECUTE FUNCTION wa_evo_saida_anexo_imutavel();

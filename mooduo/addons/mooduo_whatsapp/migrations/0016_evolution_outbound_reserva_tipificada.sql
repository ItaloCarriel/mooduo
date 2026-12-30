-- Reservation foundation only, no transport or route. 0015 reserved for inbound recovery.
-- Existing rows remain text to the outbound dispatcher, including legacy inbound media.
ALTER TABLE wa_evo_item ADD COLUMN tipo_saida text NOT NULL DEFAULT 'texto';
ALTER TABLE wa_evo_item ADD CONSTRAINT wa_evo_item_tipo_saida_check
 CHECK (tipo_saida IN ('texto','imagem','audio','documento')
   AND (tipo_saida='texto' OR (
     direcao='saida'
     AND ((tipo_saida='imagem' AND corpo='Imagem') OR
          (tipo_saida='audio' AND corpo='Áudio') OR
          (tipo_saida='documento' AND corpo='Documento'))
     -- Database veto for ALL binaries, including legacy claim and rollback.
     AND disparada_em IS NULL AND dispatch_token IS NULL AND dispatch_terminado_em IS NULL
     AND id_externo IS NULL AND envio_estado IN ('incerto','nao_enviado')
   )) IS TRUE);
CREATE FUNCTION wa_evo_tipo_saida_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.tipo_saida IS DISTINCT FROM NEW.tipo_saida OR
    (OLD.tipo_saida<>'texto' AND
     ROW(OLD.company_id,OLD.conta_id,OLD.conversa_id,OLD.id,OLD.direcao,OLD.chave,OLD.corpo,OLD.autor)
       IS DISTINCT FROM
     ROW(NEW.company_id,NEW.conta_id,NEW.conversa_id,NEW.id,NEW.direcao,NEW.chave,NEW.corpo,NEW.autor)) THEN
  RAISE EXCEPTION 'Tipo de reserva imutavel';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_tipo_saida_imutavel BEFORE UPDATE OF tipo_saida,company_id,conta_id,conversa_id,id,direcao,chave,corpo,autor ON wa_evo_item
 FOR EACH ROW EXECUTE FUNCTION wa_evo_tipo_saida_imutavel();

CREATE TABLE wa_evo_saida_anexo (
 item_id uuid PRIMARY KEY,
 company_id uuid NOT NULL, conta_id uuid NOT NULL, conversa_id uuid NOT NULL,
 tipo text NOT NULL CHECK(tipo IN ('imagem','audio','documento')),
 origem text NOT NULL, mime text NOT NULL, nome text NOT NULL,
 dados bytea NOT NULL CHECK(octet_length(dados) BETWEEN 1 AND 4194304),
 sha256 text NOT NULL CHECK(sha256=encode(pg_catalog.sha256(dados),'hex')),
 destino text NOT NULL CHECK(destino COLLATE "C" ~ '^[1-9][0-9]{6,14}$'),
 conta_ref text NOT NULL CHECK(length(conta_ref)=64 AND conta_ref COLLATE "C" !~ '[^0-9a-f]'),
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id)
 REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id),
 CHECK ((tipo='imagem' AND origem IN ('arquivo','camera') AND mime='image/jpeg' AND nome='imagem.jpg')
     OR (tipo='audio' AND origem IN ('arquivo','microfone') AND mime='audio/ogg' AND nome='audio.ogg')
     OR (tipo='documento' AND origem='arquivo' AND mime='text/plain' AND nome='documento.txt'))
);
CREATE INDEX wa_evo_saida_anexo_conta ON wa_evo_saida_anexo(company_id,conta_id);
ALTER TABLE wa_evo_saida_anexo ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_saida_anexo FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_saida_anexo_empresa ON wa_evo_saida_anexo
 USING(company_id=ANY(mooduo_allowed_companies())
        AND company_id::text=current_setting('mooduo.evo_saida_empresa',true))
 WITH CHECK(company_id=ANY(mooduo_allowed_companies())
        AND company_id::text=current_setting('mooduo.evo_saida_empresa',true));

-- Binding is validated against the same account and conversation. No API may
-- attach bytes to a text item or substitute the contact/account identity.
CREATE FUNCTION wa_evo_saida_anexo_verificar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (
  SELECT 1 FROM wa_evo_item i
   JOIN wa_evo_conta a ON a.company_id=i.company_id AND a.id=i.conta_id
   JOIN wa_evo_conversa c ON c.company_id=i.company_id AND c.conta_id=i.conta_id AND c.id=i.conversa_id
  WHERE i.company_id=NEW.company_id AND i.conta_id=NEW.conta_id
    AND i.conversa_id=NEW.conversa_id AND i.id=NEW.item_id
    AND i.direcao='saida' AND i.tipo_saida=NEW.tipo AND i.envio_estado='incerto'
    AND a.ativo AND a.conta_ref=NEW.conta_ref AND c.contato=NEW.destino
 ) THEN RAISE EXCEPTION 'Vinculo do anexo nao confirmado'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_saida_anexo_vinculo BEFORE INSERT ON wa_evo_saida_anexo
 FOR EACH ROW EXECUTE FUNCTION wa_evo_saida_anexo_verificar();

-- The item and attachment must commit atomically. It is impossible to
-- create a typed placeholder alone, including with direct SQL.
CREATE FUNCTION wa_evo_saida_anexo_exigir() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM wa_evo_saida_anexo x
   WHERE x.company_id=NEW.company_id AND x.conta_id=NEW.conta_id
     AND x.conversa_id=NEW.conversa_id AND x.item_id=NEW.id AND x.tipo=NEW.tipo_saida)
 THEN RAISE EXCEPTION 'Reserva tipada exige anexo'; END IF;
 RETURN NEW;
END; $$;
CREATE CONSTRAINT TRIGGER wa_evo_saida_anexo_obrigatorio AFTER INSERT ON wa_evo_item
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
 WHEN (NEW.tipo_saida<>'texto') EXECUTE FUNCTION wa_evo_saida_anexo_exigir();
CREATE FUNCTION wa_evo_saida_anexo_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Reserva de anexo imutavel'; END; $$;
CREATE TRIGGER wa_evo_saida_anexo_imutavel BEFORE UPDATE OR DELETE OR TRUNCATE ON wa_evo_saida_anexo
 FOR EACH STATEMENT EXECUTE FUNCTION wa_evo_saida_anexo_imutavel();

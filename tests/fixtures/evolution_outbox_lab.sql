-- Test database only. Never under the ERP migration loader.
DO $$ BEGIN
 IF current_database() NOT LIKE 'mooduo_test%' THEN
  RAISE EXCEPTION 'Laboratorio apenas em banco sintetico';
 END IF;
END $$;
CREATE SCHEMA wa_evo_outbox_lab;
CREATE TABLE wa_evo_outbox_lab.conta (
 company_id uuid NOT NULL, id uuid NOT NULL, conta_ref text NOT NULL CHECK(conta_ref ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY(company_id,id)
);
CREATE TABLE wa_evo_outbox_lab.conversa (
 company_id uuid NOT NULL, conta_id uuid NOT NULL,id uuid NOT NULL,
 destino text NOT NULL CHECK(destino ~ '^[1-9][0-9]{6,14}$'),
 consentido boolean NOT NULL DEFAULT false,
 PRIMARY KEY(company_id,conta_id,id), UNIQUE(company_id,conta_id,id,destino),
 FOREIGN KEY(company_id,conta_id) REFERENCES wa_evo_outbox_lab.conta(company_id,id)
);
CREATE TABLE wa_evo_outbox_lab.item (
 company_id uuid NOT NULL, conta_id uuid NOT NULL, conversa_id uuid NOT NULL, id uuid PRIMARY KEY,
 destino text NOT NULL, autor uuid NOT NULL, nonce uuid NOT NULL,
 tipo text NOT NULL CHECK(tipo IN ('texto','imagem','audio','documento')),
 corpo text, origem text, mime text, nome text, dados bytea, sha256 text,
 estado text NOT NULL DEFAULT 'incerto' CHECK(estado IN ('incerto','aceito','nao_enviado')),
 token uuid, disparada_em timestamptz, terminal_em timestamptz, id_externo text,
 FOREIGN KEY(company_id,conta_id,conversa_id,destino)
   REFERENCES wa_evo_outbox_lab.conversa(company_id,conta_id,id,destino),
 UNIQUE(company_id,conta_id,nonce), UNIQUE(company_id,conta_id,id_externo),
 CHECK (((tipo='texto' AND corpo IS NOT NULL AND length(corpo) BETWEEN 1 AND 4096
   AND origem IS NULL AND mime IS NULL AND nome IS NULL AND dados IS NULL AND sha256 IS NULL)
   OR (tipo <> 'texto' AND corpo IS NULL AND origem IS NOT NULL AND mime IS NOT NULL AND nome IS NOT NULL
   AND dados IS NOT NULL AND sha256 IS NOT NULL AND octet_length(dados) BETWEEN 1 AND 4194304
   AND sha256=encode(pg_catalog.sha256(dados),'hex')
   AND ((tipo='imagem' AND origem IN ('arquivo','camera') AND mime='image/jpeg' AND nome='imagem.jpg')
     OR (tipo='audio' AND origem IN ('arquivo','microfone') AND mime='audio/ogg' AND nome='audio.ogg')
     OR (tipo='documento' AND origem='arquivo' AND mime='text/plain' AND nome='documento.txt')))) IS TRUE),
 CHECK ((token IS NULL) = (disparada_em IS NULL)),
 CHECK (terminal_em IS NULL OR token IS NOT NULL),
 CHECK ((estado='aceito') = (id_externo IS NOT NULL)),
 CHECK (estado<>'aceito' OR (token IS NOT NULL AND terminal_em IS NOT NULL)),
 CHECK (estado<>'nao_enviado' OR (token IS NULL AND terminal_em IS NULL)),
 -- PostgreSQL ARE repetition bounds stop at 255; preserve 256 via length.
 CHECK(id_externo IS NULL OR (length(id_externo) BETWEEN 1 AND 256 AND id_externo ~ '^[A-Za-z0-9_-]+$'))
);
CREATE INDEX pendentes ON wa_evo_outbox_lab.item(company_id,conta_id,conversa_id) WHERE estado='incerto';
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['conta','conversa','item'] LOOP
  EXECUTE format('ALTER TABLE wa_evo_outbox_lab.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wa_evo_outbox_lab.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY escopo_empresa ON wa_evo_outbox_lab.%I
   USING (company_id=ANY(public.mooduo_allowed_companies()) AND company_id::text=current_setting(''mooduo.outbox_lab_empresa'',true))
   WITH CHECK (company_id=ANY(public.mooduo_allowed_companies()) AND company_id::text=current_setting(''mooduo.outbox_lab_empresa'',true))',t);
 END LOOP;
END $$;

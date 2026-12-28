-- Receive-only image/audio bytes, never external URLs, filenames or media keys.
ALTER TABLE wa_evo_item ADD CONSTRAINT wa_evo_item_empresa_conta_conversa_id UNIQUE (company_id,conta_id,conversa_id,id);
CREATE TABLE wa_evo_media (
 item_id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 tipo text NOT NULL CHECK (tipo IN ('imagem','audio')),
 estado text NOT NULL CHECK (estado IN ('disponivel','indisponivel','rejeitada')),
 mime text,
 dados bytea,
 FOREIGN KEY (company_id,conta_id,conversa_id,item_id)
  REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id) ON DELETE CASCADE,
 CHECK ((estado='disponivel' AND dados IS NOT NULL AND mime IS NOT NULL
         AND octet_length(dados) BETWEEN 1 AND 4194304
         AND ((tipo='imagem' AND mime IN ('image/jpeg','image/png','image/webp'))
           OR (tipo='audio' AND mime IN ('audio/ogg','audio/mpeg','audio/mp4','audio/webm'))))
        OR (estado<>'disponivel' AND dados IS NULL AND mime IS NULL))
);
CREATE INDEX wa_evo_media_conta ON wa_evo_media(company_id,conta_id);
ALTER TABLE wa_evo_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_media FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_media_empresa ON wa_evo_media
 USING (company_id = ANY(mooduo_allowed_companies()))
 WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

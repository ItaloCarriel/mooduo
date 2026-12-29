-- Receipt evidence only; never changes the outgoing attempt ledger.
-- No read time: Evolution's Baileys event omits that timestamp.
CREATE TABLE wa_evo_recibo (
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 -- PostgreSQL ARE bounds a repetition quantifier to 255. Check the length
 -- separately and reject any character outside the parser's exact alphabet.
 id_externo text NOT NULL CHECK (length(id_externo) BETWEEN 1 AND 256
                                AND id_externo COLLATE "C" !~ '[^A-Za-z0-9_-]'),
 nivel smallint NOT NULL CHECK (nivel IN (1,2)),
 PRIMARY KEY(company_id,conta_id,conversa_id,id_externo),
 FOREIGN KEY(company_id,conta_id,conversa_id)
  REFERENCES wa_evo_conversa(company_id,conta_id,id) ON DELETE CASCADE
);
ALTER TABLE wa_evo_recibo ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_recibo FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_recibo_empresa ON wa_evo_recibo
 USING (company_id = ANY(mooduo_allowed_companies()))
 WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

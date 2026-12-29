-- Names observed only on new authenticated individual inbound events.
ALTER TABLE wa_evo_conversa ADD COLUMN nome_whatsapp text,
 ADD COLUMN nome_whatsapp_em timestamptz,
 ADD CONSTRAINT wa_evo_conversa_nome_whatsapp_check CHECK
 ((nome_whatsapp IS NULL AND nome_whatsapp_em IS NULL)
  OR (nome_whatsapp IS NOT NULL AND char_length(nome_whatsapp) BETWEEN 1 AND 80
      AND nome_whatsapp_em IS NOT NULL));

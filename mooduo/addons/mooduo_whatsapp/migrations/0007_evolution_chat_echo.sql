-- Persist authenticated fromMe text events independently from Mooduo manual reservations.
-- Old rows and all company/account RLS/FKs remain unchanged.
ALTER TABLE wa_evo_item DROP CONSTRAINT wa_evo_item_direcao_check;
ALTER TABLE wa_evo_item ADD CONSTRAINT wa_evo_item_direcao_check
 CHECK (direcao IN ('entrada','saida','saida_externa'));
ALTER TABLE wa_evo_item ADD CONSTRAINT wa_evo_item_saida_externa_integridade
 CHECK (direcao <> 'saida_externa' OR (
  autor IS NULL AND envio_estado IS NULL AND disparada_em IS NULL
  AND id_externo IS NOT NULL AND id_externo=chave
 ));

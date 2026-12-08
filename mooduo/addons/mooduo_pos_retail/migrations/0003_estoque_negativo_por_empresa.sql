-- mooduo_pos_retail 0.1.0 — "Venda de produto sem estoque" (pdv.estoque_negativo: permitir, avisar ou bloquear)
-- substitui a opção ligar/desligar "Bloquear venda sem estoque" (pdv.bloquear_sem_estoque).
-- Quem tinha a opção ligada passa a "bloquear" (nada muda no caixa); quem tinha desligada ou nunca mexeu fica
-- no padrão "permitir", igual ao que já era. Os valores antigos que sobram saem de uso (arquivados, não apagados).
UPDATE settings_value
   SET key = 'pdv.estoque_negativo', value = '"bloquear"'::jsonb,
       version = version + 1, sync_status = 'pending', local_updated_at = now()
 WHERE key = 'pdv.bloquear_sem_estoque' AND deleted_at IS NULL AND value = 'true'::jsonb
   AND NOT EXISTS (SELECT 1 FROM settings_value n
                    WHERE n.key = 'pdv.estoque_negativo' AND n.company_id IS NOT DISTINCT FROM settings_value.company_id);

UPDATE settings_value
   SET deleted_at = now(), version = version + 1, sync_status = 'pending', local_updated_at = now()
 WHERE key = 'pdv.bloquear_sem_estoque' AND deleted_at IS NULL;
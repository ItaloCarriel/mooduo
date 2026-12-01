-- mooduo_service — colunas de sincronização nos modelos de agenda e comanda (tipos, situações, cadeiras, agenda, OS).
-- Só as empresas de salão e barbearia publicam eventos (mooduo_service/sincronizacao.py); para as demais as colunas
-- existem mas ficam sem uso. Idempotente: pode rodar de novo sem erro. Tabela que não existir é ignorada.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['svc_tipo', 'svc_situacao', 'svc_recurso', 'svc_agendamento', 'svc_ordem']
  LOOP
    CONTINUE WHEN to_regclass(t) IS NULL;
    EXECUTE format(
      'ALTER TABLE %I
         ADD COLUMN IF NOT EXISTS origin_node_id   uuid,
         ADD COLUMN IF NOT EXISTS version          bigint NOT NULL DEFAULT 1,
         ADD COLUMN IF NOT EXISTS cloud_version    bigint,
         ADD COLUMN IF NOT EXISTS hlc              text NOT NULL DEFAULT '''',
         ADD COLUMN IF NOT EXISTS sync_status      sync_status NOT NULL DEFAULT ''pending'',
         ADD COLUMN IF NOT EXISTS local_created_at timestamptz NOT NULL DEFAULT now(),
         ADD COLUMN IF NOT EXISTS local_updated_at timestamptz NOT NULL DEFAULT now(),
         ADD COLUMN IF NOT EXISTS cloud_synced_at  timestamptz', t);
  END LOOP;
END $$;

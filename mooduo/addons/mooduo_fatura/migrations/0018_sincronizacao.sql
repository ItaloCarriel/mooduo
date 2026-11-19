-- Financeiro na nuvem: colunas de sincronização nos registros que publicam (linhas e parcelas viajam dentro da fatura).
-- hlc vazio marca o registro antigo: na subida ele é reenviado uma vez (ver sincronizacao.garantir).
ALTER TABLE fin_banco
  ADD COLUMN origin_node_id uuid,
  ADD COLUMN version bigint NOT NULL DEFAULT 1,
  ADD COLUMN cloud_version bigint,
  ADD COLUMN hlc text NOT NULL DEFAULT '',
  ADD COLUMN sync_status sync_status NOT NULL DEFAULT 'pending',
  ADD COLUMN local_created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN local_updated_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN cloud_synced_at timestamptz;
ALTER TABLE fin_conta_bancaria
  ADD COLUMN origin_node_id uuid,
  ADD COLUMN version bigint NOT NULL DEFAULT 1,
  ADD COLUMN cloud_version bigint,
  ADD COLUMN hlc text NOT NULL DEFAULT '',
  ADD COLUMN sync_status sync_status NOT NULL DEFAULT 'pending',
  ADD COLUMN local_created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN local_updated_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN cloud_synced_at timestamptz;
ALTER TABLE fin_diario
  ADD COLUMN origin_node_id uuid,
  ADD COLUMN version bigint NOT NULL DEFAULT 1,
  ADD COLUMN cloud_version bigint,
  ADD COLUMN hlc text NOT NULL DEFAULT '',
  ADD COLUMN sync_status sync_status NOT NULL DEFAULT 'pending',
  ADD COLUMN local_created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN local_updated_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN cloud_synced_at timestamptz;
ALTER TABLE fin_movimento
  ADD COLUMN origin_node_id uuid,
  ADD COLUMN version bigint NOT NULL DEFAULT 1,
  ADD COLUMN cloud_version bigint,
  ADD COLUMN hlc text NOT NULL DEFAULT '',
  ADD COLUMN sync_status sync_status NOT NULL DEFAULT 'pending',
  ADD COLUMN local_created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN local_updated_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN cloud_synced_at timestamptz;
ALTER TABLE fin_parcela_boleto
  ADD COLUMN origin_node_id uuid,
  ADD COLUMN version bigint NOT NULL DEFAULT 1,
  ADD COLUMN cloud_version bigint,
  ADD COLUMN hlc text NOT NULL DEFAULT '',
  ADD COLUMN sync_status sync_status NOT NULL DEFAULT 'pending',
  ADD COLUMN local_created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN local_updated_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN cloud_synced_at timestamptz;

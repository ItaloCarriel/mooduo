-- Fila de transmissão das NFC-e emitidas em contingência offline (tpEmis 9). Plano PDV, etapa E6; parecer do Fiscal 4.3.
-- Número 0010: 0007 é do PR #163 (NFS-e municipal) e 0008/0009 estão reservados à etapa 6a do plano contábil.
-- Estado local do nó: nada daqui é publicado na outbox. O XML assinado continua em fiscal_emitido (não é copiado).
CREATE TABLE IF NOT EXISTS fiscal_fila_nfce (
  id                     uuid PRIMARY KEY,
  company_id             uuid NOT NULL REFERENCES core_company(id),
  emitido_id             uuid NOT NULL REFERENCES fiscal_emitido(id),
  chave                  text NOT NULL,
  serie                  integer,
  numero                 bigint,
  dh_emi                 timestamptz NOT NULL,          -- impressão do DANFE = emissão (AS 19/16 cl. 11 §3º); o prazo conta daqui
  dh_cont                timestamptz,                   -- entrada em contingência (o mesmo valor para a mesma queda)
  estado                 text NOT NULL DEFAULT 'contingencia'
                         CHECK (estado IN ('contingencia','transmitindo','autorizada','rejeitada','denegada','duplicada','ocorrencia')),
  tentativas             integer NOT NULL DEFAULT 0,
  ultimo_cstat           integer,
  ultimo_erro            text,
  proxima_tentativa_em   timestamptz,
  transmitindo_desde     timestamptz,
  recibo                 text,
  autorizada_em          timestamptz,
  alertado_em            timestamptz,                   -- primeira vez que a nota passou de 12 h sem autorização
  cancelar_justificativa text,
  cancelar_pedido_em     timestamptz,
  cancelar_pedido_por    uuid REFERENCES core_user(id),
  cancelamento_estado    text CHECK (cancelamento_estado IN ('pendente','feito','conciliacao')),
  criado_em              timestamptz NOT NULL DEFAULT now(),
  atualizado_em          timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, chave)
);
CREATE INDEX IF NOT EXISTS fiscal_fila_nfce_pendente ON fiscal_fila_nfce (company_id, estado, serie, numero);

ALTER TABLE fiscal_fila_nfce ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_fila_nfce FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fiscal_fila_nfce_company ON fiscal_fila_nfce;
CREATE POLICY fiscal_fila_nfce_company ON fiscal_fila_nfce USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

-- NFC-e que já estão em contingência entram na fila com a data de emissão do próprio XML (não a da gravação).
-- As contingências "canceladas" só localmente antes desta versão NÃO são reabertas aqui: isso é decisão do Fiscal.
-- As tabelas têm RLS por empresa: a leitura abaixo libera todas as empresas só dentro desta transação.
DO $$
DECLARE antes text := current_setting('mooduo.allowed_company_ids', true);
BEGIN
  PERFORM set_config('mooduo.allowed_company_ids',
                     coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);
  INSERT INTO fiscal_fila_nfce (id, company_id, emitido_id, chave, serie, numero, dh_emi, dh_cont, estado)
  SELECT gen_random_uuid(), e.company_id, e.id, e.chave, e.serie, e.numero,
         coalesce(substring(e.xml_assinado from '<dhEmi>([^<]+)</dhEmi>')::timestamptz, e.criado_em),
         substring(e.xml_assinado from '<dhCont>([^<]+)</dhCont>')::timestamptz,
         'contingencia'
    FROM fiscal_emitido e
   WHERE e.documento = 'nfce' AND e.situacao = 'contingencia'
  ON CONFLICT (company_id, chave) DO NOTHING;
  PERFORM set_config('mooduo.allowed_company_ids', coalesce(antes, ''), true);
END $$;

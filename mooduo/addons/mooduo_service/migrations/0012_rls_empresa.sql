-- mooduo_service — RLS nas tabelas de ordens de serviço, ativos, agenda e cadastros
-- RLS por empresa (segunda barreira atrás da regra de registro do ORM, decisão D4 da arquitetura).
-- Idempotente: pode rodar de novo sem erro. Tabela que não existir é ignorada.
-- Política igual à das tabelas transacionais do PDV e da fatura: só as empresas permitidas na transação
-- (mooduo_allowed_companies(), gravadas pelo ORM com set_config(..., true)).
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'svc_situacao',
    'svc_transicao',
    'svc_equipamento',
    'svc_veiculo_fabricante',
    'svc_veiculo_marca',
    'svc_veiculo_modelo',
    'svc_veiculo',
    'svc_veiculo_km',
    'svc_ativo',
    'svc_tipo',
    'svc_aprovacao',
    'svc_evento',
    'svc_recurso',
    'svc_agendamento',
    'svc_ordem_tecnico',
    'svc_apontamento',
    'svc_anexo',
    'svc_papel',
    'svc_notificacao',
    'svc_checklist',
    'svc_ordem',
    'svc_item',
    'svc_ordem_check'
  ]
  LOOP
    CONTINUE WHEN to_regclass(t) IS NULL;
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;

-- Cadastros padrão (_company_shareable): sem empresa valem para todas; com empresa, só para ela ou para quem
-- recebeu o compartilhamento — o mesmo que a regra do ORM e a política de core_produto.
DO $$
DECLARE t text; m text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'svc_ativo_tipo',
    'svc_ativo_atributo'
  ]
  LOOP
    CONTINUE WHEN to_regclass(t) IS NULL;
    m := 'svc.' || substr(t, 5);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_visibilidade', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (
         company_id IS NULL
         OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c
                     WHERE c.model = %L AND c.record_id = %I.id AND c.company_id = ANY (mooduo_allowed_companies())))
       WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))',
      t || '_visibilidade', t, m, t);
  END LOOP;
END $$;

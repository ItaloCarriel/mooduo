-- mooduo_mensagens 0004 (etapa M5 do plano de mensagens): planos de atividades (mail.activity.plan do Odoo).
-- Um plano é uma lista de passos (tipo, prazo, responsável); iniciado à mão ou sozinho quando o campo-gatilho do registro
-- entra num valor (ex.: a situação da O.S.). RLS FORCE por empresa.
CREATE TABLE msg_plano (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL,
  modelo      text NOT NULL REFERENCES msg_modelo(modelo),
  -- gatilho: o plano começa sozinho quando o campo do registro passa a ter este valor (ex.: situacao_id da O.S.)
  gatilho_campo  text,
  gatilho_valor  uuid,
  ativo       boolean NOT NULL DEFAULT true
);
CREATE INDEX msg_plano_gatilho ON msg_plano (company_id, modelo, gatilho_campo, gatilho_valor) WHERE ativo;

CREATE TABLE msg_plano_passo (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  plano_id           uuid NOT NULL REFERENCES msg_plano(id) ON DELETE CASCADE,
  sequencia          integer NOT NULL DEFAULT 10,
  tipo_id            uuid NOT NULL REFERENCES msg_atividade_tipo(id),
  resumo             text,
  nota               text,
  prazo_qtd          integer NOT NULL DEFAULT 0,
  prazo_unidade      text NOT NULL DEFAULT 'dias' CHECK (prazo_unidade IN ('dias', 'dias_uteis', 'semanas', 'meses')),
  prazo_a_partir     text NOT NULL DEFAULT 'inicio_plano' CHECK (prazo_a_partir IN ('inicio_plano', 'conclusao_anterior')),
  responsavel_tipo   text NOT NULL DEFAULT 'ao_iniciar' CHECK (responsavel_tipo IN ('ao_iniciar', 'fixo', 'campo')),
  responsavel_id     uuid REFERENCES core_user(id),
  responsavel_campo  text,
  ativo              boolean NOT NULL DEFAULT true,          -- passo trocado depois de usado: fica para o histórico
  CHECK (responsavel_tipo <> 'fixo' OR responsavel_id IS NOT NULL),
  CHECK (responsavel_tipo <> 'campo' OR responsavel_campo IS NOT NULL)
);
CREATE INDEX msg_plano_passo_plano ON msg_plano_passo (plano_id, sequencia);

CREATE TABLE msg_plano_execucao (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  plano_id      uuid NOT NULL REFERENCES msg_plano(id),
  fio_id        uuid NOT NULL REFERENCES msg_fio(id),
  iniciado_por  uuid REFERENCES core_user(id),
  iniciado_em   timestamptz NOT NULL DEFAULT now(),
  gatilho       text NOT NULL DEFAULT 'manual' CHECK (gatilho IN ('manual', 'situacao', 'automacao')),
  responsavel_ao_iniciar uuid REFERENCES core_user(id)
);
CREATE INDEX msg_plano_execucao_fio ON msg_plano_execucao (fio_id, plano_id);

ALTER TABLE msg_atividade ADD CONSTRAINT msg_atividade_plano_execucao_fk FOREIGN KEY (plano_execucao_id) REFERENCES msg_plano_execucao(id);
ALTER TABLE msg_atividade ADD CONSTRAINT msg_atividade_plano_passo_fk FOREIGN KEY (plano_passo_id) REFERENCES msg_plano_passo(id);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['msg_plano', 'msg_plano_passo', 'msg_plano_execucao']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;

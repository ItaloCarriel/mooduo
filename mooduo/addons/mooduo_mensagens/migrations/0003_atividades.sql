-- mooduo_mensagens 0003 (etapa M4 do plano de mensagens): atividades com tipo, prazo e responsável (mail.activity e
-- mail.activity.type do Odoo), tarefa pessoal (sem registro) e o relatório de atividades. RLS FORCE por empresa; os tipos
-- padrão do sistema (sem empresa) valem para todas e ficam só leitura.
CREATE TABLE msg_atividade_tipo (
  id                     uuid PRIMARY KEY,
  company_id             uuid REFERENCES core_company(id),  -- nulo: tipo padrão do sistema
  codigo                 text,
  nome                   text NOT NULL,
  icone                  text,
  resumo_padrao          text,
  nota_padrao            text,
  prazo_qtd              integer NOT NULL DEFAULT 0,
  prazo_unidade          text NOT NULL DEFAULT 'dias' CHECK (prazo_unidade IN ('dias', 'dias_uteis', 'semanas', 'meses')),
  prazo_a_partir         text NOT NULL DEFAULT 'conclusao' CHECK (prazo_a_partir IN ('conclusao', 'prazo_anterior')),
  encadeamento           text NOT NULL DEFAULT 'sugerir' CHECK (encadeamento IN ('sugerir', 'disparar')),
  proximo_tipo_id        uuid REFERENCES msg_atividade_tipo(id),
  sugeridos              uuid[] NOT NULL DEFAULT '{}',
  categoria              text NOT NULL DEFAULT 'padrao' CHECK (categoria IN ('padrao', 'anexar_documento', 'ligacao', 'agenda')),
  modelo                 text,                              -- nulo: todos os modelos
  responsavel_padrao_id  uuid REFERENCES core_user(id),
  sequencia              integer NOT NULL DEFAULT 10,
  ativo                  boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX msg_atividade_tipo_codigo ON msg_atividade_tipo (coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), codigo)
  WHERE codigo IS NOT NULL;
INSERT INTO msg_atividade_tipo (id, company_id, codigo, nome, icone, prazo_qtd, categoria, sequencia) VALUES
  (gen_random_uuid(), NULL, 'a_fazer', 'A fazer', 'check', 0, 'padrao', 10),
  (gen_random_uuid(), NULL, 'ligar', 'Ligar para o cliente', 'phone', 0, 'ligacao', 20),
  (gen_random_uuid(), NULL, 'email', 'Enviar e-mail', 'mail', 0, 'padrao', 30),
  (gen_random_uuid(), NULL, 'reuniao', 'Reunião', 'calendar', 0, 'agenda', 40),
  (gen_random_uuid(), NULL, 'documento', 'Pedir documento', 'file', 2, 'anexar_documento', 50),
  (gen_random_uuid(), NULL, 'visita', 'Visita ao cliente', 'map', 0, 'agenda', 60),
  (gen_random_uuid(), NULL, 'retorno', 'Retornar ao cliente', 'phone', 3, 'ligacao', 70);

CREATE TABLE msg_atividade (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  fio_id             uuid REFERENCES msg_fio(id),           -- nulo: tarefa pessoal (to-do)
  tipo_id            uuid NOT NULL REFERENCES msg_atividade_tipo(id),
  resumo             text,
  nota               text,
  prazo              date NOT NULL,
  responsavel_id     uuid NOT NULL REFERENCES core_user(id),
  criado_por         uuid REFERENCES core_user(id),
  criado_em          timestamptz NOT NULL DEFAULT now(),
  automatica         boolean NOT NULL DEFAULT false,
  plano_execucao_id  uuid,                                  -- FK na 0004 (planos)
  plano_passo_id     uuid,                                  -- FK na 0004 (planos)
  anterior_id        uuid REFERENCES msg_atividade(id),
  ativo              boolean NOT NULL DEFAULT true,
  concluida_em       timestamptz,
  concluida_por      uuid REFERENCES core_user(id),
  retorno            text,
  cancelada_em       timestamptz,
  mensagem_id        uuid REFERENCES msg_mensagem(id),      -- a mensagem "atividade concluída" no fio
  origin_node_id     uuid,
  version            integer,
  hlc                text,
  CHECK (concluida_em IS NULL OR cancelada_em IS NULL)
);
CREATE INDEX msg_atividade_fio ON msg_atividade (company_id, fio_id) WHERE ativo;
CREATE INDEX msg_atividade_responsavel ON msg_atividade (company_id, responsavel_id, prazo) WHERE ativo;

ALTER TABLE msg_anexo ADD CONSTRAINT msg_anexo_atividade_fk FOREIGN KEY (atividade_id) REFERENCES msg_atividade(id);
ALTER TABLE msg_notificacao ADD CONSTRAINT msg_notificacao_atividade_fk FOREIGN KEY (atividade_id) REFERENCES msg_atividade(id);
ALTER TABLE msg_mensagem ADD CONSTRAINT msg_mensagem_atividade_tipo_fk FOREIGN KEY (atividade_tipo_id) REFERENCES msg_atividade_tipo(id);

-- Relatório de atividades (equivale ao crm.activity.report): lê msg_atividade, que fica arquivada ao concluir.
-- empresa_id (não company_id): ferramentas que varrem "toda tabela com company_id" não tratam a view como tabela.
CREATE VIEW msg_atividade_relatorio WITH (security_invoker = true) AS
SELECT a.company_id AS empresa_id, a.tipo_id, t.nome AS tipo_nome, a.responsavel_id, f.modelo,
       CASE WHEN a.concluida_em IS NOT NULL THEN 'concluida'
            WHEN a.cancelada_em IS NOT NULL THEN 'cancelada'
            ELSE 'aberta' END AS situacao,
       (a.concluida_em IS NOT NULL AND a.concluida_em::date > a.prazo) AS concluida_com_atraso,
       (a.ativo AND a.prazo < current_date) AS atrasada,
       a.prazo, a.criado_em, a.concluida_em, a.id AS atividade_id
  FROM msg_atividade a
  JOIN msg_atividade_tipo t ON t.id = a.tipo_id
  LEFT JOIN msg_fio f ON f.id = a.fio_id;

DO $$
BEGIN
  ALTER TABLE msg_atividade ENABLE ROW LEVEL SECURITY;
  ALTER TABLE msg_atividade FORCE ROW LEVEL SECURITY;
  DROP POLICY IF EXISTS msg_atividade_company ON msg_atividade;
  CREATE POLICY msg_atividade_company ON msg_atividade USING (company_id = ANY (mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
  -- padrões do sistema (sem empresa) valem para todas; os da empresa, só para ela
  ALTER TABLE msg_atividade_tipo ENABLE ROW LEVEL SECURITY;
  ALTER TABLE msg_atividade_tipo FORCE ROW LEVEL SECURITY;
  DROP POLICY IF EXISTS msg_atividade_tipo_visibilidade ON msg_atividade_tipo;
  CREATE POLICY msg_atividade_tipo_visibilidade ON msg_atividade_tipo
    USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))
    WITH CHECK (company_id IS NOT NULL AND company_id = ANY (mooduo_allowed_companies()));
END $$;

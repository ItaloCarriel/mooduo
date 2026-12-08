-- mooduo_mensagens 0001 (etapa M0 do plano de mensagens): fio genérico (modelo + registro_id), mensagens, notas,
-- seguidores, notificações, arquivos por hash e anexos. Equivale ao mail.message / mail.followers / ir.attachment do Odoo.
-- Tudo por empresa com RLS FORCE (padrão da 0012 do Serviços). Atividades (0003) e planos (0004) vêm nas etapas M4 e M5.
-- Nada daqui é publicado na outbox ainda (a sincronização é a etapa M11, depois do relay com credencial e https).

-- ---------------------------------------------------------------------------------------------------- modelos e subtipos
-- Modelos que têm chatter (o modelo declara _mensagens = True no ORM e entra aqui). Global, sem empresa.
CREATE TABLE msg_modelo (
  modelo    text PRIMARY KEY,
  rotulo    text NOT NULL,
  ativo     boolean NOT NULL DEFAULT true,
  rastrear  jsonb NOT NULL DEFAULT '[]'
);
INSERT INTO msg_modelo (modelo, rotulo) VALUES ('svc.ordem', 'Ordem de serviço') ON CONFLICT DO NOTHING;

CREATE TABLE msg_subtipo (
  id          uuid PRIMARY KEY,
  company_id  uuid REFERENCES core_company(id),            -- nulo: padrão do sistema, vale para todas
  codigo      text NOT NULL,
  nome        text NOT NULL,
  interno     boolean NOT NULL DEFAULT false,
  padrao      boolean NOT NULL DEFAULT true,
  modelo      text,                                         -- nulo: todos os modelos
  ativo       boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX msg_subtipo_codigo ON msg_subtipo (coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), codigo);
INSERT INTO msg_subtipo (id, company_id, codigo, nome, interno, padrao) VALUES
  (gen_random_uuid(), NULL, 'comentario', 'Mensagens', false, true),
  (gen_random_uuid(), NULL, 'nota', 'Notas internas', true, true),
  (gen_random_uuid(), NULL, 'sistema', 'Eventos do sistema', true, true),
  (gen_random_uuid(), NULL, 'atividade', 'Atividades', true, true),
  (gen_random_uuid(), NULL, 'alteracao', 'Alterações', true, false);

-- ---------------------------------------------------------------------------------------------------- fio e mensagens
CREATE TABLE msg_fio (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  modelo              text NOT NULL REFERENCES msg_modelo(modelo),
  registro_id         uuid NOT NULL,
  criado_em           timestamptz NOT NULL DEFAULT now(),
  ultima_mensagem_em  timestamptz,
  qtd                 integer NOT NULL DEFAULT 0,
  -- sincronização (etapa M11): colunas reservadas, ainda sem publicação
  origin_node_id      uuid,
  version             integer,
  hlc                 text
);
CREATE UNIQUE INDEX msg_fio_registro ON msg_fio (company_id, modelo, registro_id);

CREATE TABLE msg_mensagem (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  fio_id             uuid NOT NULL REFERENCES msg_fio(id),
  tipo               text NOT NULL CHECK (tipo IN ('comentario', 'nota', 'sistema', 'alteracao', 'atividade_concluida',
                                                   'email_entrada', 'email_saida', 'whatsapp_entrada', 'whatsapp_saida', 'chat')),
  subtipo_id         uuid REFERENCES msg_subtipo(id),
  interno            boolean NOT NULL DEFAULT true,
  direcao            text NOT NULL DEFAULT 'interna' CHECK (direcao IN ('interna', 'saida', 'entrada')),
  canal              text,                                  -- simulado, email, whatsapp… (nulo: só no sistema)
  autor_usuario_id   uuid REFERENCES core_user(id),
  autor_nome         text,                                  -- nome gravado (histórico migrado só tem o nome)
  corpo              text NOT NULL DEFAULT '',              -- texto puro (nunca HTML livre); a tela escapa
  pai_id             uuid REFERENCES msg_mensagem(id),
  atividade_tipo_id  uuid,                                  -- FK na 0003 (atividades)
  id_externo         text,
  status_entrega     text CHECK (status_entrega IN ('enfileirado', 'enviado', 'entregue', 'lido', 'bounce', 'reclamacao', 'falhou')),
  destino            text,
  criada_em          timestamptz NOT NULL DEFAULT now(),
  editada_em         timestamptz,
  apagada_em         timestamptz,
  anonimizada_em     timestamptz,
  -- origem do histórico migrado (svc.evento, svc.anexo): garante migração idempotente
  origem_modelo      text,
  origem_id          uuid,
  origin_node_id     uuid,
  version            integer,
  hlc                text
);
CREATE INDEX msg_mensagem_fio ON msg_mensagem (company_id, fio_id, criada_em);
CREATE UNIQUE INDEX msg_mensagem_origem ON msg_mensagem (origem_modelo, origem_id) WHERE origem_id IS NOT NULL;

CREATE TABLE msg_seguidor (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  fio_id      uuid NOT NULL REFERENCES msg_fio(id),
  usuario_id  uuid REFERENCES core_user(id),
  parceiro_id uuid REFERENCES core_parceiro(id),
  subtipos    text[] NOT NULL DEFAULT '{}',                 -- vazio: os subtipos padrão
  criado_em   timestamptz NOT NULL DEFAULT now(),
  CHECK ((usuario_id IS NULL) <> (parceiro_id IS NULL))
);
CREATE UNIQUE INDEX msg_seguidor_usuario ON msg_seguidor (fio_id, usuario_id) WHERE usuario_id IS NOT NULL;
CREATE UNIQUE INDEX msg_seguidor_parceiro ON msg_seguidor (fio_id, parceiro_id) WHERE parceiro_id IS NOT NULL;

CREATE TABLE msg_notificacao (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  mensagem_id        uuid REFERENCES msg_mensagem(id),
  atividade_id       uuid,
  usuario_id         uuid NOT NULL REFERENCES core_user(id),
  canal              text NOT NULL DEFAULT 'app' CHECK (canal IN ('app', 'email', 'whatsapp', 'push')),
  estado             text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'enviada', 'lida', 'falhou', 'cancelada')),
  criada_em          timestamptz NOT NULL DEFAULT now(),
  lida_em            timestamptz,
  email_mensagem_id  uuid,
  erro               text
);
CREATE INDEX msg_notificacao_usuario ON msg_notificacao (company_id, usuario_id, estado);

-- ---------------------------------------------------------------------------------------------------- arquivos e anexos
-- Blob endereçado pelo conteúdo, por empresa (sem dedupe entre empresas, para não vazar a existência de um arquivo).
-- armazenamento 'banco' guarda em conteudo; 'disco' em MOODUO_ANEXOS_DIR/<empresa>/<sha[:2]>/<sha> (chave).
CREATE TABLE msg_arquivo (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  sha256         text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  tamanho        bigint NOT NULL,
  mime           text,
  armazenamento  text NOT NULL DEFAULT 'banco' CHECK (armazenamento IN ('banco', 'disco')),
  conteudo       bytea,
  chave          text,
  na_central     boolean NOT NULL DEFAULT false,
  criado_em      timestamptz NOT NULL DEFAULT now(),
  CHECK (armazenamento <> 'banco' OR conteudo IS NOT NULL)
);
CREATE UNIQUE INDEX msg_arquivo_hash ON msg_arquivo (company_id, sha256);

CREATE TABLE msg_anexo (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  arquivo_id       uuid NOT NULL REFERENCES msg_arquivo(id),
  fio_id           uuid NOT NULL REFERENCES msg_fio(id),
  mensagem_id      uuid REFERENCES msg_mensagem(id),
  atividade_id     uuid,
  nome             text,
  tipo             text NOT NULL DEFAULT 'documento' CHECK (tipo IN ('foto', 'documento', 'assinatura')),
  legenda          text,
  mime             text,
  tamanho          bigint,
  criado_por       uuid REFERENCES core_user(id),
  autor_nome       text,
  criado_em        timestamptz NOT NULL DEFAULT now(),
  removido_em      timestamptz,                             -- removido na origem (svc.anexo apagado): o arquivo fica
  recusado_motivo  text,
  origem_modelo    text,
  origem_id        uuid
);
CREATE INDEX msg_anexo_fio ON msg_anexo (company_id, fio_id, criado_em);
CREATE INDEX msg_anexo_arquivo ON msg_anexo (arquivo_id);
CREATE UNIQUE INDEX msg_anexo_origem ON msg_anexo (origem_modelo, origem_id) WHERE origem_id IS NOT NULL;

-- ---------------------------------------------------------------------------------------------------- RLS
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['msg_fio', 'msg_mensagem', 'msg_seguidor', 'msg_notificacao', 'msg_arquivo', 'msg_anexo']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
  -- subtipos padrão do sistema (sem empresa) valem para todas; os da empresa, só para ela
  ALTER TABLE msg_subtipo ENABLE ROW LEVEL SECURITY;
  ALTER TABLE msg_subtipo FORCE ROW LEVEL SECURITY;
  DROP POLICY IF EXISTS msg_subtipo_visibilidade ON msg_subtipo;
  CREATE POLICY msg_subtipo_visibilidade ON msg_subtipo
    USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))
    WITH CHECK (company_id IS NOT NULL AND company_id = ANY (mooduo_allowed_companies()));
END $$;

-- mooduo_mensagens 0005 (chat interno, fase 1): canais de equipe, como o discuss.channel do Odoo.
-- O canal é só mais um registro com chatter: o fio dele é msg_fio(modelo = 'msg.canal', registro_id = canal), as
-- mensagens ficam em msg_mensagem (tipo 'chat', que já existe no CHECK da 0001) e os membros são os seguidores do fio
-- (msg_seguidor). Nada de tabela paralela de mensagens ou de membros. Só acréscimos: nenhuma coluna ou dado antigo muda.

INSERT INTO msg_modelo (modelo, rotulo) VALUES ('msg.canal', 'Canal de equipe') ON CONFLICT DO NOTHING;

CREATE TABLE msg_canal (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL CHECK (btrim(nome) <> ''),
  descricao   text,
  privado     boolean NOT NULL DEFAULT false,               -- privado: só os membros veem o canal e as mensagens
  criado_por  uuid REFERENCES core_user(id),
  criado_em   timestamptz NOT NULL DEFAULT now(),
  ativo       boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX msg_canal_nome ON msg_canal (company_id, lower(btrim(nome))) WHERE ativo;

-- Quem foi mencionado (@nome) na mensagem. Serve ao canal e, na fase 2, às notas do chatter dos formulários.
ALTER TABLE msg_mensagem ADD COLUMN IF NOT EXISTS mencionados uuid[] NOT NULL DEFAULT '{}';
-- Paginação do canal (as mais recentes primeiro) e "minhas menções".
CREATE INDEX IF NOT EXISTS msg_mensagem_fio_recentes ON msg_mensagem (fio_id, criada_em DESC, id DESC) WHERE apagada_em IS NULL;
CREATE INDEX IF NOT EXISTS msg_mensagem_mencionados ON msg_mensagem USING gin (mencionados);

ALTER TABLE msg_canal ENABLE ROW LEVEL SECURITY;
ALTER TABLE msg_canal FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS msg_canal_company ON msg_canal;
CREATE POLICY msg_canal_company ON msg_canal USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

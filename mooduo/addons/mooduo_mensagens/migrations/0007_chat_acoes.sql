-- mooduo_mensagens 0007 (chat interno, ações): mensagens diretas, reações, mensagens fixadas, favoritas, silenciar
-- e presença ("online"). Só acréscimos: nenhuma coluna antiga muda de tipo; a única troca é o nome do canal passar a
-- poder ficar vazio, e só para a mensagem direta (CHECK abaixo continua exigindo nome nos canais).

-- Mensagem direta é um msg_canal com tipo 'direto', exatamente 2 membros (seguidores do fio) e sem nome.
ALTER TABLE msg_canal ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT 'canal' CHECK (tipo IN ('canal', 'direto'));
ALTER TABLE msg_canal ALTER COLUMN nome DROP NOT NULL;
ALTER TABLE msg_canal DROP CONSTRAINT IF EXISTS msg_canal_nome_check;
ALTER TABLE msg_canal ADD CONSTRAINT msg_canal_nome_check
  CHECK (tipo = 'direto' OR (nome IS NOT NULL AND btrim(nome) <> ''));
DROP INDEX IF EXISTS msg_canal_nome;
CREATE UNIQUE INDEX msg_canal_nome ON msg_canal (company_id, lower(btrim(nome))) WHERE ativo AND tipo = 'canal';

-- Mensagem fixada (por canal: a lista "Mensagens fixadas" é do canal).
ALTER TABLE msg_mensagem ADD COLUMN IF NOT EXISTS fixada_em timestamptz;
ALTER TABLE msg_mensagem ADD COLUMN IF NOT EXISTS fixada_por uuid REFERENCES core_user(id);
CREATE INDEX IF NOT EXISTS msg_mensagem_fixadas ON msg_mensagem (fio_id, fixada_em DESC) WHERE fixada_em IS NOT NULL;

-- Silenciar a conversa: o membro deixa de receber contador de não lidas e aviso de menção nela.
ALTER TABLE msg_seguidor ADD COLUMN IF NOT EXISTS silenciado boolean NOT NULL DEFAULT false;

-- Reação com emoji: uma por pessoa, por emoji, por mensagem. A contagem é visível a todos os membros.
CREATE TABLE msg_reacao (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  mensagem_id uuid NOT NULL REFERENCES msg_mensagem(id) ON DELETE CASCADE,
  usuario_id  uuid NOT NULL REFERENCES core_user(id),
  emoji       text NOT NULL CHECK (char_length(emoji) BETWEEN 1 AND 16),
  criado_em   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (mensagem_id, usuario_id, emoji)
);
CREATE INDEX msg_reacao_mensagem ON msg_reacao (mensagem_id);

-- Favorita: marcação pessoal (cada um vê as suas).
CREATE TABLE msg_favorita (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  mensagem_id uuid NOT NULL REFERENCES msg_mensagem(id) ON DELETE CASCADE,
  usuario_id  uuid NOT NULL REFERENCES core_user(id),
  criado_em   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (mensagem_id, usuario_id)
);
CREATE INDEX msg_favorita_usuario ON msg_favorita (usuario_id, criado_em DESC);

-- Presença: última vez que a pessoa abriu o chat (o "online" é recente, ver canais.online_ids). Sem websocket.
CREATE TABLE msg_presenca (
  company_id  uuid NOT NULL REFERENCES core_company(id),
  usuario_id  uuid NOT NULL REFERENCES core_user(id),
  visto_em    timestamptz NOT NULL,
  PRIMARY KEY (company_id, usuario_id)
);

ALTER TABLE msg_reacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE msg_reacao FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS msg_reacao_company ON msg_reacao;
CREATE POLICY msg_reacao_company ON msg_reacao USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

ALTER TABLE msg_favorita ENABLE ROW LEVEL SECURITY;
ALTER TABLE msg_favorita FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS msg_favorita_company ON msg_favorita;
CREATE POLICY msg_favorita_company ON msg_favorita USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

ALTER TABLE msg_presenca ENABLE ROW LEVEL SECURITY;
ALTER TABLE msg_presenca FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS msg_presenca_company ON msg_presenca;
CREATE POLICY msg_presenca_company ON msg_presenca USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

-- Controle de acesso por grupos (como o Odoo): grupos por aplicativo com níveis que se herdam, permissões por modelo
-- (ler, alterar, criar, arquivar) e regras de registro (filtro por grupo ou para todos). Quem é administrador
-- passa por tudo; sem grupo configurado para um modelo, o modelo continua aberto aos usuários internos.
CREATE TABLE acesso_grupo (
  id         uuid PRIMARY KEY,
  nome       text NOT NULL,
  categoria  text NOT NULL,                 -- chave do aplicativo (vendas, restaurante…) ou "administracao"
  nivel      integer NOT NULL DEFAULT 10,   -- ordem dentro do aplicativo: 10 usuário, 20 administrador…
  descricao  text,
  sistema    boolean NOT NULL DEFAULT false,
  padrao     boolean NOT NULL DEFAULT false, -- novo usuário já entra neste grupo
  ativo      boolean NOT NULL DEFAULT true,
  UNIQUE (categoria, nome)
);
CREATE TABLE acesso_grupo_implica (
  grupo_id   uuid NOT NULL REFERENCES acesso_grupo(id) ON DELETE CASCADE,
  implica_id uuid NOT NULL REFERENCES acesso_grupo(id) ON DELETE CASCADE,
  PRIMARY KEY (grupo_id, implica_id),
  CHECK (grupo_id <> implica_id)
);
CREATE TABLE acesso_usuario_grupo (
  grupo_id uuid NOT NULL REFERENCES acesso_grupo(id) ON DELETE CASCADE,
  user_id  uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
  PRIMARY KEY (grupo_id, user_id)
);
CREATE INDEX acesso_usuario_grupo_user ON acesso_usuario_grupo (user_id);
CREATE TABLE acesso_permissao (
  id          uuid PRIMARY KEY,
  grupo_id    uuid NOT NULL REFERENCES acesso_grupo(id) ON DELETE CASCADE,
  model       text NOT NULL,
  perm_read   boolean NOT NULL DEFAULT false,
  perm_write  boolean NOT NULL DEFAULT false,
  perm_create boolean NOT NULL DEFAULT false,
  perm_unlink boolean NOT NULL DEFAULT false,
  UNIQUE (grupo_id, model)
);
CREATE INDEX acesso_permissao_model ON acesso_permissao (model);
CREATE TABLE acesso_regra (
  id          uuid PRIMARY KEY,
  nome        text NOT NULL,
  model       text NOT NULL,
  grupo_id    uuid REFERENCES acesso_grupo(id) ON DELETE CASCADE,   -- vazio = vale para todos (regra global)
  dominio     text NOT NULL DEFAULT '[]',                           -- filtro tipado (JSON), o mesmo das buscas
  perm_read   boolean NOT NULL DEFAULT true,
  perm_write  boolean NOT NULL DEFAULT true,
  perm_create boolean NOT NULL DEFAULT true,
  perm_unlink boolean NOT NULL DEFAULT true,
  ativo       boolean NOT NULL DEFAULT true
);
CREATE INDEX acesso_regra_model ON acesso_regra (model);

-- Menus personalizados por usuário: o que mostrar, o nome e a ordem de cada item de cada app.
CREATE TABLE settings_menu_usuario (
  user_id  uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
  app_key  text NOT NULL,
  chave    text NOT NULL,            -- o caminho do item (ou "grupo:<nome>" para um submenu)
  rotulo   text,                     -- nome escolhido; vazio = o nome do app
  posicao  integer NOT NULL DEFAULT 0,
  oculto   boolean NOT NULL DEFAULT false,
  PRIMARY KEY (user_id, app_key, chave)
);

-- Buscas favoritas das listas (como os favoritos do Odoo): a consulta é a própria query string da lista.
-- Cada pessoa guarda as suas; "compartilhada" aparece para todos; "padrão" abre a lista já com essa busca.
CREATE TABLE settings_busca_favorita (
  id          uuid PRIMARY KEY,
  user_id     uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
  model       text NOT NULL,
  nome        text NOT NULL,
  consulta    text NOT NULL,
  padrao      boolean NOT NULL DEFAULT false,
  compartilhada boolean NOT NULL DEFAULT false,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX settings_busca_favorita_model ON settings_busca_favorita (model, user_id);

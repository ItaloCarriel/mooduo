-- mooduo_studio 0.2.0 — Configurações › Técnico.
-- Rótulo e ajuda próprios para campos de base (os do código continuam iguais;
-- a tela mostra o texto daqui). Global da instalação, como os demais metadados.

CREATE TABLE studio_field_override (
  model      text NOT NULL,
  name       text NOT NULL,
  label      text,
  help       text,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (model, name)
);

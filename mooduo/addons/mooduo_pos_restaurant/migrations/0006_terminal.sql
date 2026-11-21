-- Incremento 7 do restaurante: terminal com fila local (offline). Cada operação enviada tem chave única.

CREATE TABLE rest_terminal_op (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  chave      text NOT NULL,
  tipo       text,
  ok         boolean NOT NULL DEFAULT true,
  erro       text,
  criado_em  timestamptz,
  UNIQUE (company_id, chave)
);

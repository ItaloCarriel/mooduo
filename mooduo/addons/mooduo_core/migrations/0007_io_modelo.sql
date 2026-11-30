-- Modelos de exportação gravados por usuário (a lista "Modelo" da janela Exportar dados).
CREATE TABLE IF NOT EXISTS io_modelo_exportacao (
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL,
  model text NOT NULL,
  nome text NOT NULL,
  campos jsonb NOT NULL,
  compativel boolean NOT NULL DEFAULT false,
  formato text NOT NULL DEFAULT 'xlsx',
  UNIQUE (user_id, model, nome)
);

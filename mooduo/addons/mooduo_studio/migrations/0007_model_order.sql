-- Ordenação padrão das listas de um modelo (Técnico › Modelos). Sem linha, vale o `_order` do código.
CREATE TABLE studio_model_order (
  model      text PRIMARY KEY,
  ordem      text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);

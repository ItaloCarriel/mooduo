-- Etiquetas gerenciais (N:N) nas ordens de serviço.
CREATE TABLE IF NOT EXISTS svc_ordem_etiqueta (
  ordem_id    uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  etiqueta_id uuid NOT NULL REFERENCES etiqueta_gerencial(id) ON DELETE CASCADE,
  PRIMARY KEY (ordem_id, etiqueta_id)
);

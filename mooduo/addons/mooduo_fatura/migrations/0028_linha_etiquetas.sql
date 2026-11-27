-- Etiquetas gerenciais (N:N) nas partidas do lançamento contábil (fin.movimento_linha).
CREATE TABLE IF NOT EXISTS fin_movimento_linha_etiqueta (
  linha_id    uuid NOT NULL REFERENCES fin_movimento_linha(id) ON DELETE CASCADE,
  etiqueta_id uuid NOT NULL REFERENCES etiqueta_gerencial(id) ON DELETE CASCADE,
  PRIMARY KEY (linha_id, etiqueta_id)
);

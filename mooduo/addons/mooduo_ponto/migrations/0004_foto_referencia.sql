-- Foto de referência privada do vínculo. Não faz parte das marcações, anexos ou sincronização.
ALTER TABLE ponto_vinculo ADD CONSTRAINT ponto_vinculo_foto_referencia_uk
  UNIQUE (id, company_id, parceiro_id);

CREATE TABLE ponto_foto_referencia (
  vinculo_id    uuid PRIMARY KEY,
  company_id    uuid NOT NULL,
  parceiro_id   uuid NOT NULL,
  foto_cifrada  bytea NOT NULL CHECK (octet_length(foto_cifrada) BETWEEN 1 AND 2800000),
  atualizado_em timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (vinculo_id, company_id, parceiro_id)
    REFERENCES ponto_vinculo (id, company_id, parceiro_id)
);

-- Só eventos. Sem imagem, hash de imagem, caminhos, nomes de arquivo ou dados do request.
CREATE TABLE ponto_foto_referencia_evento (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company (id),
  vinculo_id    uuid NOT NULL,
  ator_id       uuid NOT NULL,
  momento       timestamptz NOT NULL DEFAULT clock_timestamp(),
  acao          text NOT NULL CHECK (acao IN ('cadastrou', 'substituiu', 'removeu', 'visualizou'))
);
CREATE INDEX ponto_foto_referencia_evento_vinculo_idx
  ON ponto_foto_referencia_evento (company_id, vinculo_id, momento DESC);

ALTER TABLE ponto_foto_referencia ENABLE ROW LEVEL SECURITY;
ALTER TABLE ponto_foto_referencia FORCE ROW LEVEL SECURITY;
CREATE POLICY ponto_foto_referencia_empresa ON ponto_foto_referencia
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

ALTER TABLE ponto_foto_referencia_evento ENABLE ROW LEVEL SECURITY;
ALTER TABLE ponto_foto_referencia_evento FORCE ROW LEVEL SECURITY;
CREATE POLICY ponto_foto_referencia_evento_empresa_leitura ON ponto_foto_referencia_evento
  FOR SELECT USING (company_id = ANY(mooduo_allowed_companies()));
CREATE POLICY ponto_foto_referencia_evento_empresa_inclusao ON ponto_foto_referencia_evento
  FOR INSERT WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

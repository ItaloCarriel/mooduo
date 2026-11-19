-- Veículo da oficina, separado do equipamento. A quilometragem é um histórico de visitas.

CREATE TABLE svc_veiculo (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  cliente_id    uuid REFERENCES core_parceiro(id),
  nome          text NOT NULL,
  modelo        text,
  numero_serie  text,
  placa         text,
  renavam       text,
  marca         text,
  fabricante    text,
  ano           integer,
  revenda       text,
  selo          text,
  inmetro       text,
  observacao    text,
  ativo         boolean NOT NULL DEFAULT true
);

CREATE INDEX svc_veiculo_placa ON svc_veiculo (company_id, placa);

CREATE TABLE svc_veiculo_km (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  veiculo_id      uuid NOT NULL REFERENCES svc_veiculo(id) ON DELETE CASCADE,
  ordem_id        uuid REFERENCES svc_ordem(id) ON DELETE SET NULL,
  data            date,
  quilometragem   integer NOT NULL
);

CREATE UNIQUE INDEX svc_veiculo_km_ordem ON svc_veiculo_km (ordem_id) WHERE ordem_id IS NOT NULL;

ALTER TABLE svc_ordem
  ADD COLUMN atende text NOT NULL DEFAULT 'veiculo'
    CHECK (atende IN ('veiculo', 'equipamento')),
  ADD COLUMN veiculo_id uuid REFERENCES svc_veiculo(id);

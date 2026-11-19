-- Fabricante, marca e modelo de veículo viram cadastros para buscar. O texto antigo do veículo é migrado e continua
-- sendo gravado junto (a OS copia esses nomes), então nada do que já existia se perde.
CREATE TABLE svc_veiculo_fabricante (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL,
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);
CREATE TABLE svc_veiculo_marca (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  nome           text NOT NULL,
  fabricante_id  uuid REFERENCES svc_veiculo_fabricante(id),
  ativo          boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);
CREATE TABLE svc_veiculo_modelo (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  nome           text NOT NULL,
  marca_id       uuid REFERENCES svc_veiculo_marca(id),
  fabricante_id  uuid REFERENCES svc_veiculo_fabricante(id),
  ativo          boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);

ALTER TABLE svc_veiculo
  ADD COLUMN fabricante_id uuid REFERENCES svc_veiculo_fabricante(id),
  ADD COLUMN marca_id uuid REFERENCES svc_veiculo_marca(id),
  ADD COLUMN modelo_id uuid REFERENCES svc_veiculo_modelo(id);
CREATE INDEX svc_veiculo_modelo_idx ON svc_veiculo (modelo_id);

INSERT INTO svc_veiculo_fabricante (id, company_id, nome)
  SELECT gen_random_uuid(), company_id, btrim(fabricante) FROM svc_veiculo
  WHERE btrim(coalesce(fabricante, '')) <> '' GROUP BY company_id, btrim(fabricante);
INSERT INTO svc_veiculo_marca (id, company_id, nome)
  SELECT gen_random_uuid(), company_id, btrim(marca) FROM svc_veiculo
  WHERE btrim(coalesce(marca, '')) <> '' GROUP BY company_id, btrim(marca);
INSERT INTO svc_veiculo_modelo (id, company_id, nome)
  SELECT gen_random_uuid(), company_id, btrim(modelo) FROM svc_veiculo
  WHERE btrim(coalesce(modelo, '')) <> '' GROUP BY company_id, btrim(modelo);

UPDATE svc_veiculo v SET fabricante_id = f.id FROM svc_veiculo_fabricante f
  WHERE f.company_id = v.company_id AND f.nome = btrim(v.fabricante);
UPDATE svc_veiculo v SET marca_id = m.id FROM svc_veiculo_marca m
  WHERE m.company_id = v.company_id AND m.nome = btrim(v.marca);
UPDATE svc_veiculo v SET modelo_id = m.id FROM svc_veiculo_modelo m
  WHERE m.company_id = v.company_id AND m.nome = btrim(v.modelo);

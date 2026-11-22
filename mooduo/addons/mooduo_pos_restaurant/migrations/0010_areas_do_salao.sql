-- Área do salão: onde ficam as mesas (Salão, Varanda, Área externa…). O mapa mostra cada área separada.
CREATE TABLE rest_area (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome       text NOT NULL,
  sequencia  integer NOT NULL DEFAULT 10,
  ativo      boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);
ALTER TABLE rest_mesa ADD COLUMN area_id uuid REFERENCES rest_area(id) ON DELETE SET NULL;

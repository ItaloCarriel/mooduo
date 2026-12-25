-- Cliente cadastrado/vinculado é condição opcional, sem alterar campanhas antigas.
ALTER TABLE catalogo_promocao ADD COLUMN exige_cliente_identificado boolean NOT NULL DEFAULT false;

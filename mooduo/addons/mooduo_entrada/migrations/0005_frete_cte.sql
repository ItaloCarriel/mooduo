-- NF-e que teve CT-e: o frete precisa ser indicado (ou conferido como sem frete) para dar entrada.
ALTER TABLE entrada_nota ADD COLUMN frete_conferido boolean NOT NULL DEFAULT false;

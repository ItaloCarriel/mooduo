-- Novo benefício, sem reinterpretar 'progressivo' (Leve N, Pague M).
ALTER TABLE catalogo_promocao DROP CONSTRAINT catalogo_promocao_tipo_check;
ALTER TABLE catalogo_promocao ADD CONSTRAINT catalogo_promocao_tipo_check
 CHECK (tipo IN ('percentual','valor','preco','progressivo','faixas','brinde'));
ALTER TABLE catalogo_promocao DROP CONSTRAINT catalogo_promocao_beneficio;
ALTER TABLE catalogo_promocao ADD CONSTRAINT catalogo_promocao_beneficio CHECK (
 (tipo='percentual' AND valor>0 AND valor<100) OR
 (tipo IN ('valor','preco') AND valor>0) OR
 (tipo='progressivo' AND leve>pague AND pague>0) OR tipo IN ('faixas','brinde'));
ALTER TABLE catalogo_promocao ADD COLUMN modo_faixas text NOT NULL DEFAULT 'todas'
 CHECK (modo_faixas IN ('todas','excedentes'));
CREATE TABLE catalogo_promocao_faixa (
 id uuid PRIMARY KEY,
 company_id uuid NOT NULL REFERENCES core_company(id),
 promocao_id uuid NOT NULL,
 quantidade numeric(16,3) NOT NULL CHECK (quantidade>0 AND quantidade<'Infinity'::numeric),
 percentual numeric(9,4) NOT NULL CHECK (percentual>0 AND percentual<100),
 FOREIGN KEY(company_id,promocao_id) REFERENCES catalogo_promocao(company_id,id) ON DELETE RESTRICT,
 UNIQUE(company_id,promocao_id,quantidade)
);
ALTER TABLE catalogo_promocao_faixa ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_promocao_faixa FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_promocao_faixa_company ON catalogo_promocao_faixa
 USING (company_id = ANY (mooduo_allowed_companies()))
 WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

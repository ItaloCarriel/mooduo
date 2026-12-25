-- Uma campanha permite um conjunto explícito de formas. O vínculo usa as
-- duas chaves do ORM; a política confere a mesma empresa em ambas as pontas.
CREATE TABLE catalogo_promocao_forma (
    promocao_id uuid NOT NULL REFERENCES catalogo_promocao(id) ON DELETE CASCADE,
    forma_id uuid NOT NULL REFERENCES pgto_forma(id) ON DELETE RESTRICT,
    PRIMARY KEY (promocao_id, forma_id)
);
INSERT INTO catalogo_promocao_forma (promocao_id, forma_id)
SELECT id,forma_pagamento_id FROM catalogo_promocao WHERE forma_pagamento_id IS NOT NULL;
UPDATE catalogo_promocao SET forma_pagamento_id=NULL WHERE forma_pagamento_id IS NOT NULL;
ALTER TABLE catalogo_promocao_forma ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_promocao_forma FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_promocao_forma_empresa ON catalogo_promocao_forma
USING (EXISTS (
    SELECT 1 FROM catalogo_promocao p JOIN pgto_forma f ON f.company_id=p.company_id
    WHERE p.id=promocao_id AND f.id=forma_id AND p.company_id=ANY(mooduo_allowed_companies())
))
WITH CHECK (EXISTS (
    SELECT 1 FROM catalogo_promocao p JOIN pgto_forma f ON f.company_id=p.company_id
    WHERE p.id=promocao_id AND f.id=forma_id AND p.company_id=ANY(mooduo_allowed_companies())
));

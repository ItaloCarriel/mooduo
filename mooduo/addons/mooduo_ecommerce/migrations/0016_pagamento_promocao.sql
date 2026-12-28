-- Opções públicas não são IDs de pgto.forma. Mapeamento comercial explícito.
CREATE TABLE ecommerce_pagamento_promocao (
    company_id uuid NOT NULL REFERENCES core_company(id),
    opcao_id uuid NOT NULL,
    componente text NOT NULL CHECK (componente IN ('manual','pix','cartao_credito')),
    forma_id uuid NOT NULL REFERENCES pgto_forma(id) ON DELETE RESTRICT,
    PRIMARY KEY (company_id, opcao_id, componente)
);
ALTER TABLE ecommerce_pagamento_promocao ENABLE ROW LEVEL SECURITY;
ALTER TABLE ecommerce_pagamento_promocao FORCE ROW LEVEL SECURITY;
CREATE POLICY ecommerce_pagamento_promocao_empresa ON ecommerce_pagamento_promocao
    USING (company_id=ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id=ANY(mooduo_allowed_companies()) AND EXISTS (
        SELECT 1 FROM pgto_forma f WHERE f.id=ecommerce_pagamento_promocao.forma_id
          AND f.company_id=ecommerce_pagamento_promocao.company_id
    ));

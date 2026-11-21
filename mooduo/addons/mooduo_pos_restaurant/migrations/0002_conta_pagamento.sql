-- Incremento 3 do restaurante: taxa de serviço e pagamentos da conta (dinheiro, cartão e Pix).

ALTER TABLE rest_comanda ADD COLUMN taxa_servico_pct numeric(5,2) CHECK (taxa_servico_pct IS NULL OR taxa_servico_pct BETWEEN 0 AND 100);

CREATE TABLE rest_pagamento (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  comanda_id        uuid NOT NULL REFERENCES rest_comanda(id) ON DELETE CASCADE,
  forma             text NOT NULL CHECK (forma IN ('dinheiro', 'cartao_credito', 'cartao_debito', 'pix')),
  valor             numeric(14,2) NOT NULL CHECK (valor > 0),
  pessoa            text,
  estado            text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'pago', 'cancelado')),
  client_request_id text,
  pix_id            text,
  pix_copia_cola    text,
  criado_em         timestamptz,
  pago_em           timestamptz
);

CREATE INDEX rest_pagamento_comanda ON rest_pagamento (comanda_id, criado_em);
CREATE UNIQUE INDEX rest_pagamento_request ON rest_pagamento (company_id, client_request_id) WHERE client_request_id IS NOT NULL;
CREATE UNIQUE INDEX rest_pagamento_pix ON rest_pagamento (company_id, pix_id) WHERE pix_id IS NOT NULL;

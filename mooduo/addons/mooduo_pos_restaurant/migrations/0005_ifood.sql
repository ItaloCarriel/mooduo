-- Incremento 6 do restaurante: pedidos do iFood (busca por polling, idempotente pelo código do evento).

ALTER TABLE rest_item ADD COLUMN codigo_ifood text;

ALTER TABLE rest_pagamento DROP CONSTRAINT rest_pagamento_forma_check;
ALTER TABLE rest_pagamento ADD CONSTRAINT rest_pagamento_forma_check
  CHECK (forma IN ('dinheiro', 'cartao_credito', 'cartao_debito', 'pix', 'online'));

ALTER TABLE rest_comanda_item DROP CONSTRAINT rest_comanda_item_origem_check;
ALTER TABLE rest_comanda_item ADD CONSTRAINT rest_comanda_item_origem_check
  CHECK (origem IN ('equipe', 'cliente', 'ifood'));

CREATE TABLE rest_ifood_pedido (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  ifood_id       text NOT NULL,
  display_id     text,
  comanda_id     uuid REFERENCES rest_comanda(id) ON DELETE SET NULL,
  estado         text NOT NULL DEFAULT 'PLACED'
                 CHECK (estado IN ('PLACED', 'CONFIRMED', 'READY_TO_PICKUP', 'DISPATCHED', 'CONCLUDED', 'CANCELLED')),
  tipo           text NOT NULL DEFAULT 'DELIVERY' CHECK (tipo IN ('DELIVERY', 'TAKEOUT')),
  entregue_por   text,
  cliente_nome   text,
  telefone       text,
  endereco       text,
  observacao     text,
  total_itens    numeric(14,2) NOT NULL DEFAULT 0,
  taxa_entrega   numeric(14,2) NOT NULL DEFAULT 0,
  beneficios     numeric(14,2) NOT NULL DEFAULT 0,
  total_ifood    numeric(14,2) NOT NULL DEFAULT 0,
  pago_online    numeric(14,2) NOT NULL DEFAULT 0,
  a_cobrar       numeric(14,2) NOT NULL DEFAULT 0,
  sem_codigo     integer NOT NULL DEFAULT 0,
  recebido_em    timestamptz,
  confirmar_ate  timestamptz,
  erro           text,
  UNIQUE (company_id, ifood_id)
);

CREATE INDEX rest_ifood_pedido_estado ON rest_ifood_pedido (company_id, estado, recebido_em);

CREATE TABLE rest_ifood_evento (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  evento_id    text NOT NULL,
  codigo       text,
  pedido_ifood text,
  recebido_em  timestamptz,
  UNIQUE (company_id, evento_id)
);

-- Ambiente (sandbox x produção) e URL base da API por conta; a cobrança guarda
-- a URL base usada na criação para o payment_check consultar o mesmo ambiente.
ALTER TABLE infinitepay_config ADD COLUMN ambiente text NOT NULL DEFAULT 'producao'
  CHECK (ambiente IN ('producao','sandbox'));
ALTER TABLE infinitepay_config ADD COLUMN url_base text NOT NULL
  DEFAULT 'https://api.checkout.infinitepay.io';
ALTER TABLE infinitepay_cobranca ADD COLUMN url_base text NOT NULL
  DEFAULT 'https://api.checkout.infinitepay.io';

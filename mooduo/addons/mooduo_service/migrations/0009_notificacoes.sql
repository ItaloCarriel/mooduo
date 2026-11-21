-- Incremento 6: mensagens ao cliente (WhatsApp ou e-mail, prontas para enviar) por situação e pelo pedido de aprovação.

ALTER TABLE svc_situacao
  ADD COLUMN notifica_cliente boolean NOT NULL DEFAULT false,
  ADD COLUMN mensagem         text;

CREATE TABLE svc_notificacao (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  ordem_id     uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  situacao_id  uuid REFERENCES svc_situacao(id) ON DELETE SET NULL,
  canal        text NOT NULL DEFAULT 'whatsapp' CHECK (canal IN ('whatsapp', 'email')),
  destino      text,
  assunto      text,
  texto        text NOT NULL,
  link         text,
  estado       text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'enviada', 'descartada')),
  criada_em    timestamptz NOT NULL DEFAULT now(),
  enviada_em   timestamptz,
  usuario      text
);

CREATE INDEX svc_notificacao_ordem ON svc_notificacao (ordem_id, criada_em);

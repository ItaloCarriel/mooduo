-- Incremento 1 do restaurante: cardápio, modificadores, mesas e comanda.

CREATE TABLE rest_categoria (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome       text NOT NULL,
  sequencia  integer NOT NULL DEFAULT 10,
  ativo      boolean NOT NULL DEFAULT true
);

CREATE TABLE rest_grupo_mod (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome       text NOT NULL,
  minimo     integer NOT NULL DEFAULT 0 CHECK (minimo >= 0),
  maximo     integer NOT NULL DEFAULT 1 CHECK (maximo >= 0),
  ativo      boolean NOT NULL DEFAULT true
);

CREATE TABLE rest_modificador (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  grupo_id    uuid NOT NULL REFERENCES rest_grupo_mod(id) ON DELETE CASCADE,
  sequencia   integer NOT NULL DEFAULT 10,
  nome        text NOT NULL,
  preco_extra numeric(14,2) NOT NULL DEFAULT 0,
  ativo       boolean NOT NULL DEFAULT true
);

CREATE TABLE rest_item (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  nome         text NOT NULL,
  categoria_id uuid REFERENCES rest_categoria(id) ON DELETE SET NULL,
  produto_id   uuid REFERENCES core_produto(id) ON DELETE SET NULL,
  descricao    text,
  preco        numeric(14,2) NOT NULL DEFAULT 0 CHECK (preco >= 0),
  estacao      text NOT NULL DEFAULT 'cozinha' CHECK (estacao IN ('cozinha', 'bar', 'sobremesa', 'nenhuma')),
  disponivel   boolean NOT NULL DEFAULT true,
  hora_inicio  text,
  hora_fim     text,
  ativo        boolean NOT NULL DEFAULT true
);

CREATE TABLE rest_item_grupo (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  item_id    uuid NOT NULL REFERENCES rest_item(id) ON DELETE CASCADE,
  grupo_id   uuid NOT NULL REFERENCES rest_grupo_mod(id) ON DELETE CASCADE,
  sequencia  integer NOT NULL DEFAULT 10,
  UNIQUE (item_id, grupo_id)
);

CREATE TABLE rest_mesa (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome       text NOT NULL,
  lugares    integer NOT NULL DEFAULT 4 CHECK (lugares > 0),
  ativo      boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);

CREATE TABLE rest_comanda (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  nome                text,
  tipo                text NOT NULL DEFAULT 'salao' CHECK (tipo IN ('salao', 'retirada', 'delivery')),
  mesa_id             uuid REFERENCES rest_mesa(id) ON DELETE SET NULL,
  cliente_nome        text,
  estado              text NOT NULL DEFAULT 'aberta' CHECK (estado IN ('aberta', 'fechada', 'cancelada')),
  client_request_id   text,
  aberta_em           timestamptz,
  fechada_em          timestamptz,
  motivo_cancelamento text,
  observacao          text,
  total               numeric(14,2) NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX rest_comanda_request ON rest_comanda (company_id, client_request_id) WHERE client_request_id IS NOT NULL;
CREATE INDEX rest_comanda_estado ON rest_comanda (company_id, estado, aberta_em);

CREATE TABLE rest_comanda_item (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  comanda_id          uuid NOT NULL REFERENCES rest_comanda(id) ON DELETE CASCADE,
  sequencia           integer NOT NULL DEFAULT 10,
  item_id             uuid REFERENCES rest_item(id) ON DELETE SET NULL,
  descricao           text NOT NULL,
  estacao             text NOT NULL DEFAULT 'cozinha' CHECK (estacao IN ('cozinha', 'bar', 'sobremesa', 'nenhuma')),
  quantidade          numeric(16,3) NOT NULL DEFAULT 1 CHECK (quantidade > 0),
  preco_unitario      numeric(14,2) NOT NULL DEFAULT 0,
  modificadores       jsonb,
  observacao          text,
  estado              text NOT NULL DEFAULT 'novo'
                      CHECK (estado IN ('novo', 'enviado', 'preparando', 'pronto', 'entregue', 'cancelado')),
  motivo_cancelamento text,
  enviado_em          timestamptz,
  subtotal            numeric(14,2) NOT NULL DEFAULT 0
);

CREATE INDEX rest_comanda_item_comanda ON rest_comanda_item (comanda_id, sequencia);

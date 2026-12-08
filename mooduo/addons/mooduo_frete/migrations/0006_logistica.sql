-- mooduo_frete 0.7.0 — tabela de frete, trechos (roteirização), praças e vale-pedágio, posições (rastreamento).

CREATE TABLE IF NOT EXISTS frete_tabela (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  nome            text NOT NULL,
  contratante_id  uuid REFERENCES core_parceiro(id),
  vigencia_ini    date,
  vigencia_fim    date,
  ativo           boolean NOT NULL DEFAULT true,
  observacao      text
);

CREATE TABLE IF NOT EXISTS frete_tabela_linha (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  tabela_id           uuid NOT NULL REFERENCES frete_tabela(id) ON DELETE CASCADE,
  origem_cidade_id    uuid REFERENCES clientes_cidade(id),
  destino_cidade_id   uuid REFERENCES clientes_cidade(id),
  destino_uf          text,
  valor_fixo          numeric(16,2) NOT NULL DEFAULT 0,
  valor_kg            numeric(16,4) NOT NULL DEFAULT 0,
  valor_km            numeric(16,4) NOT NULL DEFAULT 0,
  minimo              numeric(16,2) NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS frete_tabela_linha_tabela ON frete_tabela_linha (tabela_id);

CREATE TABLE IF NOT EXISTS frete_trecho (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  origem_cidade_id    uuid NOT NULL REFERENCES clientes_cidade(id),
  destino_cidade_id   uuid NOT NULL REFERENCES clientes_cidade(id),
  km                  numeric(10,1) NOT NULL,
  horas               numeric(6,2) NOT NULL DEFAULT 0,
  UNIQUE (company_id, origem_cidade_id, destino_cidade_id)
);

CREATE TABLE IF NOT EXISTS frete_praca (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  nome                text NOT NULL,
  rodovia             text,
  uf                  text,
  tarifa_2_eixos      numeric(16,2) NOT NULL DEFAULT 0,
  tarifa_eixo_extra   numeric(16,2) NOT NULL DEFAULT 0,
  ativo               boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS frete_viagem_praca (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  viagem_id   uuid NOT NULL REFERENCES frete_viagem(id) ON DELETE CASCADE,
  praca_id    uuid NOT NULL REFERENCES frete_praca(id),
  sequencia   integer NOT NULL DEFAULT 10
);
CREATE INDEX IF NOT EXISTS frete_viagem_praca_viagem ON frete_viagem_praca (viagem_id);

CREATE TABLE IF NOT EXISTS frete_posicao (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  viagem_id   uuid NOT NULL REFERENCES frete_viagem(id) ON DELETE CASCADE,
  momento     timestamptz NOT NULL,
  latitude    numeric(9,6) NOT NULL,
  longitude   numeric(9,6) NOT NULL,
  velocidade  numeric(6,1),
  evento      text NOT NULL DEFAULT 'posicao' CHECK (evento IN ('posicao','saida','parada','chegada','entrega','incidente')),
  descricao   text,
  origem      text NOT NULL DEFAULT 'app'
);
CREATE INDEX IF NOT EXISTS frete_posicao_viagem ON frete_posicao (viagem_id, momento);

CREATE TABLE IF NOT EXISTS frete_vale_pedagio (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  viagem_id         uuid NOT NULL UNIQUE REFERENCES frete_viagem(id) ON DELETE CASCADE,
  eixos             integer,
  valor_estimado    numeric(16,2),
  situacao          text NOT NULL DEFAULT 'estimado' CHECK (situacao IN ('estimado','comprado','erro')),
  operadora         text,
  numero            text,
  fornecedor_cnpj   text,
  valor_comprado    numeric(16,2),
  erro              text
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['frete_tabela','frete_tabela_linha','frete_trecho','frete_praca','frete_viagem_praca',
                           'frete_posicao','frete_vale_pedagio'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;

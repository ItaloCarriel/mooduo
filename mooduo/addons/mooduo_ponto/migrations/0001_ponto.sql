-- mooduo_ponto — Fase 1: jornadas, vínculo do funcionário e marcações (REP-P).
-- Idempotente: pode rodar de novo sem erro.
-- Marcação é imutável (trigger bloqueia UPDATE e DELETE), numerada por empresa (NSR sem buracos)
-- e encadeada por hash: cada registro carrega o hash do anterior, então apagar ou trocar um meio
-- quebra a cadeia e verificar_cadeia() aponta onde.

CREATE TABLE IF NOT EXISTS ponto_jornada (
  id                       uuid PRIMARY KEY,
  company_id               uuid NOT NULL REFERENCES core_company(id),
  nome                     text NOT NULL,
  regime                   text NOT NULL DEFAULT 'mensalista'
                           CHECK (regime IN ('mensalista', 'horista', 'flexivel', 'movel')),
  minutos_dia              integer NOT NULL DEFAULT 480 CHECK (minutos_dia > 0),
  tolerancia_atraso_min    integer NOT NULL DEFAULT 0 CHECK (tolerancia_atraso_min >= 0),
  tolerancia_extra_min     integer NOT NULL DEFAULT 0 CHECK (tolerancia_extra_min >= 0),
  ativo                    boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);

CREATE TABLE IF NOT EXISTS ponto_vinculo (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  parceiro_id   uuid NOT NULL REFERENCES core_parceiro(id),
  jornada_id    uuid NOT NULL REFERENCES ponto_jornada(id),
  inicio        date NOT NULL DEFAULT current_date,
  fim           date,
  ativo         boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX IF NOT EXISTS ponto_vinculo_ativo
  ON ponto_vinculo (company_id, parceiro_id) WHERE ativo;

-- Último NSR emitido por empresa. Incrementado com UPDATE ... RETURNING, o que trava a linha
-- até o fim da transação: duas marcações simultâneas não repetem número.
CREATE TABLE IF NOT EXISTS ponto_contador (
  company_id  uuid PRIMARY KEY REFERENCES core_company(id),
  ultimo_nsr  bigint NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ponto_marcacao (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  parceiro_id     uuid NOT NULL REFERENCES core_parceiro(id),
  nsr             bigint NOT NULL CHECK (nsr > 0),
  momento         timestamptz NOT NULL,            -- hora do servidor, nunca a do aparelho
  origem          text NOT NULL CHECK (origem IN ('web', 'mobile')),
  latitude        numeric(9, 6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
  longitude       numeric(9, 6) NOT NULL CHECK (longitude BETWEEN -180 AND 180),
  precisao_m      numeric(8, 2),
  foto            bytea NOT NULL,
  foto_mime       text NOT NULL CHECK (foto_mime IN ('image/jpeg', 'image/png')),
  foto_sha256     text NOT NULL,
  usuario_id      uuid REFERENCES core_user(id),
  ip              text,
  hash_anterior   text NOT NULL,                   -- '' só no primeiro NSR da empresa
  hash            text NOT NULL,
  criado_em       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, nsr)
);

CREATE OR REPLACE FUNCTION ponto_marcacao_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'Marcação de ponto é imutável: não pode ser alterada nem apagada (Portaria MTP 671/2021)';
END $$;

DROP TRIGGER IF EXISTS ponto_marcacao_imutavel ON ponto_marcacao;
CREATE TRIGGER ponto_marcacao_imutavel
  BEFORE UPDATE OR DELETE ON ponto_marcacao
  FOR EACH ROW EXECUTE FUNCTION ponto_marcacao_imutavel();

-- RLS por empresa (segunda barreira, como nas demais tabelas com company_id).
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['ponto_jornada', 'ponto_vinculo', 'ponto_contador', 'ponto_marcacao'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = t AND policyname = t || '_company') THEN
      EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) '
        'WITH CHECK (company_id = ANY(mooduo_allowed_companies()))', t || '_company', t);
    END IF;
  END LOOP;
END $$;

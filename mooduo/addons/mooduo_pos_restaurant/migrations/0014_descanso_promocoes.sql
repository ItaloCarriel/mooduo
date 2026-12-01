-- Incremento 14 do restaurante: promoções da empresa para a tela de descanso do cardápio do cliente.
-- A empresa cadastra as promoções (texto e imagem opcional). Sem promoção ativa, a tela de descanso mostra a logo.

CREATE TABLE rest_promocao (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  titulo         text NOT NULL,
  texto          text,
  imagem         bytea,
  ativo          boolean NOT NULL DEFAULT true,
  sequencia      integer NOT NULL DEFAULT 10,
  valido_ate     date,
  atualizado_em  timestamptz
);

-- RLS por empresa, igual às demais tabelas do cardápio (0011_rls_empresa.sql).
ALTER TABLE rest_promocao ENABLE ROW LEVEL SECURITY;
ALTER TABLE rest_promocao FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rest_promocao_company ON rest_promocao;
CREATE POLICY rest_promocao_company ON rest_promocao
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

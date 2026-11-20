-- mooduo_frete 0.1.0 — frota, condutores e viagens (base do MDF-e). Estado local do nó.

CREATE TABLE IF NOT EXISTS frete_veiculo (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  placa           text NOT NULL,
  tipo            text NOT NULL DEFAULT 'tracao' CHECK (tipo IN ('tracao','reboque')),
  renavam         text,
  uf              text,
  tara            integer NOT NULL DEFAULT 0,
  cap_kg          integer NOT NULL DEFAULT 0,
  cap_m3          integer NOT NULL DEFAULT 0,
  tp_rod          text NOT NULL DEFAULT '03',
  tp_car          text NOT NULL DEFAULT '00',
  eixos           text,                          -- categCombVeic do vale-pedágio (02 = 2 eixos ... 14 = acima de 10)
  proprio         boolean NOT NULL DEFAULT true,
  prop_parceiro_id uuid REFERENCES core_parceiro(id),
  prop_rntrc      text,
  prop_tipo       text NOT NULL DEFAULT '2' CHECK (prop_tipo IN ('0','1','2')),
  interno         text,
  observacao      text,
  ativo           boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, placa)
);

CREATE TABLE IF NOT EXISTS frete_condutor (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL,
  cpf         text NOT NULL,
  telefone    text,
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, cpf)
);

CREATE TABLE IF NOT EXISTS frete_viagem (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  nome              text,
  estado            text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho','emitida','encerrada','cancelada')),
  tp_emit           text NOT NULL DEFAULT '2' CHECK (tp_emit IN ('1','2','3')),
  tp_transp         text CHECK (tp_transp IN ('1','2','3')),
  uf_ini            text,
  uf_fim            text,
  cidade_carga_id   uuid REFERENCES clientes_cidade(id),
  inicio_viagem     timestamptz,
  veiculo_id        uuid REFERENCES frete_veiculo(id),
  reboque_id        uuid REFERENCES frete_veiculo(id),
  reboque2_id       uuid REFERENCES frete_veiculo(id),
  reboque3_id       uuid REFERENCES frete_veiculo(id),
  condutor_id       uuid REFERENCES frete_condutor(id),
  condutor2_id      uuid REFERENCES frete_condutor(id),
  rntrc             text,
  ciot              text,
  ciot_responsavel  text,
  ciot_dispensado   boolean NOT NULL DEFAULT false,
  vale_fornecedor   text,
  vale_valor        numeric(16,2),
  vale_numero       text,
  vale_tipo         text,
  contratante_id    uuid REFERENCES core_parceiro(id),
  contratado_id     uuid REFERENCES core_parceiro(id),
  valor_frete       numeric(16,2),
  a_prazo           boolean NOT NULL DEFAULT false,
  vencimento        date,
  adiantamento      numeric(16,2),
  pix               text,
  seguradora        text,
  seguradora_cnpj   text,
  apolice           text,
  averbacao         text,
  produto           text,
  tp_carga          text NOT NULL DEFAULT '05',
  ncm               text,
  valor_carga       numeric(16,2),
  peso_carga        numeric(16,4),
  unidade           text NOT NULL DEFAULT '01' CHECK (unidade IN ('01','02')),
  mdfe_chave        text,
  mdfe_protocolo    text,
  mdfe_situacao     text,
  mdfe_motivo       text,
  observacao        text
);
CREATE INDEX IF NOT EXISTS frete_viagem_estado ON frete_viagem (company_id, estado);

CREATE TABLE IF NOT EXISTS frete_viagem_doc (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  viagem_id     uuid NOT NULL REFERENCES frete_viagem(id) ON DELETE CASCADE,
  sequencia     integer NOT NULL DEFAULT 10,
  emitido_id    uuid REFERENCES fiscal_emitido(id),
  tipo          text NOT NULL DEFAULT 'nfe' CHECK (tipo IN ('nfe','cte')),
  chave         text,
  cod_municipio text,
  municipio     text,
  valor         numeric(16,2),
  peso          numeric(16,4)
);
CREATE INDEX IF NOT EXISTS frete_viagem_doc_viagem ON frete_viagem_doc (viagem_id);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['frete_veiculo','frete_condutor','frete_viagem','frete_viagem_doc'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;

-- mooduo_planos 0.1.0: catálogo versionado de planos da Mooduo (base central).
-- Plano com código estável; versões com vigência, preços (centavos), limites, módulos e add-ons, campos fiscais e ids
-- nos gateways. Só cria tabelas novas (nenhum dado existente muda). Reverso em migrations_reverso/0001_reverso.sql.
--
-- O que o banco garante (além do ORM, que dá a mensagem amigável antes):
--   * o código do plano não muda e o plano com versão publicada não é apagado (arquiva-se);
--   * a versão publicada ou encerrada não é apagada e só muda o que é de vitrine (site), o fim da vigência e o
--     encerramento; preço, limites, módulos e campos fiscais dela não mudam (mudar = versão nova);
--   * duas versões publicadas ou encerradas do mesmo plano não têm vigência sobreposta.

CREATE TABLE pln_plano (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  codigo             text NOT NULL CHECK (codigo ~ '^[a-z0-9-]+$'),
  nome               text NOT NULL CHECK (btrim(nome) <> ''),
  resumo             text,
  ativo              boolean NOT NULL DEFAULT true,
  -- Resumo da versão vigente, para a lista (recalculado ao publicar, encerrar e criar versão).
  situacao           text NOT NULL DEFAULT 'rascunho' CHECK (situacao IN ('rascunho', 'publicada', 'encerrada')),
  versao_vigente_id  uuid,
  preco_mensal_txt   text,
  preco_anual_txt    text,
  visivel_site       boolean NOT NULL DEFAULT false,
  ordem              integer NOT NULL DEFAULT 10,
  criado_em          timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, codigo)
);

CREATE TABLE pln_versao (
  id                          uuid PRIMARY KEY,
  company_id                  uuid NOT NULL REFERENCES core_company(id),
  plano_id                    uuid NOT NULL REFERENCES pln_plano(id),
  numero                      integer NOT NULL CHECK (numero > 0),
  estado                      text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'publicada', 'encerrada')),
  -- Vigência
  valido_de                   date NOT NULL,
  valido_ate                  date,
  trial_dias                  integer CHECK (trial_dias IS NULL OR trial_dias >= 0),
  -- Site (vitrine: pode mudar depois de publicada)
  visivel_site                boolean NOT NULL DEFAULT false,
  ordem                       integer NOT NULL DEFAULT 10,
  destaque                    boolean NOT NULL DEFAULT false,
  selo                        text,
  botao_rotulo                text,
  botao_link                  text,
  -- Fiscal (NFS-e da Mooduo; valores a confirmar com o Fiscal)
  item_lc116                  text,
  codigo_trib_nacional        text,
  nbs                         text,
  descricao_fiscal            text,
  conta_receita               text,
  conta_receita_diferida      text,
  taxa_implantacao_centavos   integer CHECK (taxa_implantacao_centavos IS NULL OR taxa_implantacao_centavos >= 0),
  reajuste_indice             text,
  reajuste_data_base          date,
  desconto_tipo               text CHECK (desconto_tipo IS NULL OR desconto_tipo IN ('percentual', 'valor')),
  desconto_percentual         numeric(5, 2) CHECK (desconto_percentual IS NULL
                                                   OR (desconto_percentual >= 0 AND desconto_percentual <= 100)),
  desconto_valor_centavos     integer CHECK (desconto_valor_centavos IS NULL OR desconto_valor_centavos >= 0),
  desconto_prazo_meses        integer CHECK (desconto_prazo_meses IS NULL OR desconto_prazo_meses > 0),
  observacao                  text,
  publicado_em                timestamptz,
  publicado_por               uuid REFERENCES core_user(id),
  encerrado_em                timestamptz,
  CHECK (valido_ate IS NULL OR valido_ate >= valido_de),
  CHECK (estado = 'rascunho' OR publicado_em IS NOT NULL),
  UNIQUE (plano_id, numero)
);
CREATE INDEX pln_versao_plano ON pln_versao (plano_id, estado);

ALTER TABLE pln_plano ADD CONSTRAINT pln_plano_versao_vigente_fk
  FOREIGN KEY (versao_vigente_id) REFERENCES pln_versao(id);

-- Um preço por periodicidade. O anual é preço próprio, não desconto sobre o mensal.
CREATE TABLE pln_preco (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  versao_id       uuid NOT NULL REFERENCES pln_versao(id) ON DELETE CASCADE,
  periodicidade   text NOT NULL CHECK (periodicidade IN ('mensal', 'anual')),
  valor_centavos  integer NOT NULL CHECK (valor_centavos >= 0),
  moeda           text NOT NULL DEFAULT 'BRL' CHECK (moeda = 'BRL'),
  UNIQUE (versao_id, periodicidade)
);

-- Limites tipados e abertos (usuarios, empresas, pdvs, notas_mes, armazenamento_gb...).
CREATE TABLE pln_limite (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  versao_id    uuid NOT NULL REFERENCES pln_versao(id) ON DELETE CASCADE,
  chave        text NOT NULL CHECK (chave ~ '^[a-z0-9_]+$'),
  tipo         text NOT NULL DEFAULT 'quantidade' CHECK (tipo IN ('quantidade', 'sim_nao')),
  valor        bigint CHECK (valor IS NULL OR valor >= 0),
  ilimitado    boolean NOT NULL DEFAULT false,
  rotulo_site  text,
  ordem        integer NOT NULL DEFAULT 10,
  CHECK (ilimitado OR valor IS NOT NULL),
  CHECK (tipo <> 'sim_nao' OR (NOT ilimitado AND valor IN (0, 1))),
  UNIQUE (versao_id, chave)
);

-- Módulos incluídos e add-ons, pelo código do módulo (receita separável), com ramo opcional (vazio = todos).
CREATE TABLE pln_item (
  id                     uuid PRIMARY KEY,
  company_id             uuid NOT NULL REFERENCES core_company(id),
  versao_id              uuid NOT NULL REFERENCES pln_versao(id) ON DELETE CASCADE,
  tipo                   text NOT NULL DEFAULT 'modulo' CHECK (tipo IN ('modulo', 'addon')),
  modulo                 text NOT NULL CHECK (modulo ~ '^mooduo_[a-z0-9_]+$'),
  rotulo                 text,
  incluido               boolean NOT NULL DEFAULT true,
  valor_addon_centavos   integer CHECK (valor_addon_centavos IS NULL OR valor_addon_centavos >= 0),
  periodicidade_addon    text CHECK (periodicidade_addon IS NULL OR periodicidade_addon IN ('mensal', 'anual')),
  ramo                   text,
  ordem                  integer NOT NULL DEFAULT 10,
  CHECK (tipo = 'addon' OR (valor_addon_centavos IS NULL AND periodicidade_addon IS NULL))
);
CREATE UNIQUE INDEX pln_item_unico ON pln_item (versao_id, modulo, coalesce(ramo, ''));

-- Id do plano (ou do preço) em cada gateway. Não é termo comercial: pode ser preenchido depois de publicar.
CREATE TABLE pln_gateway (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  versao_id      uuid NOT NULL REFERENCES pln_versao(id) ON DELETE CASCADE,
  gateway        text NOT NULL CHECK (gateway IN ('stripe', 'asaas')),
  periodicidade  text CHECK (periodicidade IS NULL OR periodicidade IN ('mensal', 'anual')),
  id_externo     text NOT NULL CHECK (btrim(id_externo) <> '')
);
CREATE UNIQUE INDEX pln_gateway_unico ON pln_gateway (versao_id, gateway, coalesce(periodicidade, ''));

-- ---------------------------------------------------------------------------------------------------------- travas
-- Plano: o código não muda; com versão publicada ou encerrada, o plano não é apagado (arquiva-se).
CREATE FUNCTION pln_plano_trava() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF EXISTS (SELECT 1 FROM pln_versao WHERE plano_id = OLD.id AND estado <> 'rascunho') THEN
      RAISE EXCEPTION 'Plano com versão publicada não é apagado: arquive.' USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
  END IF;
  IF NEW.codigo IS DISTINCT FROM OLD.codigo OR NEW.company_id IS DISTINCT FROM OLD.company_id THEN
    RAISE EXCEPTION 'O código do plano não muda depois de criado.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER pln_plano_trava BEFORE UPDATE OR DELETE ON pln_plano
  FOR EACH ROW EXECUTE FUNCTION pln_plano_trava();

-- Versão: a mesma empresa do plano; publicada ou encerrada não é apagada e só muda a vitrine, o fim da vigência
-- (enquanto publicada) e o encerramento.
CREATE FUNCTION pln_versao_trava() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.estado <> 'rascunho' THEN
      RAISE EXCEPTION 'Versão publicada não é apagada.' USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pln_plano p WHERE p.id = NEW.plano_id AND p.company_id = NEW.company_id) THEN
    RAISE EXCEPTION 'A versão tem de ser da mesma empresa do plano.' USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'INSERT' THEN
    IF NEW.estado <> 'rascunho' THEN
      RAISE EXCEPTION 'A versão nasce em rascunho: publique depois de conferir.' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF OLD.estado = 'rascunho' THEN
    IF NEW.estado = 'encerrada' THEN
      RAISE EXCEPTION 'Versão em rascunho não é encerrada: publique ou apague.' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.estado = 'rascunho' OR (OLD.estado = 'encerrada' AND NEW.estado <> 'encerrada') THEN
    RAISE EXCEPTION 'Versão publicada não volta para rascunho: crie uma versão nova.' USING ERRCODE = 'check_violation';
  END IF;
  IF (NEW.company_id, NEW.plano_id, NEW.numero, NEW.valido_de, NEW.trial_dias, NEW.item_lc116,
      NEW.codigo_trib_nacional, NEW.nbs, NEW.descricao_fiscal, NEW.conta_receita, NEW.conta_receita_diferida,
      NEW.taxa_implantacao_centavos, NEW.reajuste_indice, NEW.reajuste_data_base, NEW.desconto_tipo,
      NEW.desconto_percentual, NEW.desconto_valor_centavos, NEW.desconto_prazo_meses, NEW.publicado_em,
      NEW.publicado_por)
     IS DISTINCT FROM
     (OLD.company_id, OLD.plano_id, OLD.numero, OLD.valido_de, OLD.trial_dias, OLD.item_lc116,
      OLD.codigo_trib_nacional, OLD.nbs, OLD.descricao_fiscal, OLD.conta_receita, OLD.conta_receita_diferida,
      OLD.taxa_implantacao_centavos, OLD.reajuste_indice, OLD.reajuste_data_base, OLD.desconto_tipo,
      OLD.desconto_percentual, OLD.desconto_valor_centavos, OLD.desconto_prazo_meses, OLD.publicado_em,
      OLD.publicado_por) THEN
    RAISE EXCEPTION 'Versão publicada não muda: crie uma versão nova.' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.estado = 'encerrada' AND (NEW.valido_ate IS DISTINCT FROM OLD.valido_ate
                                   OR NEW.encerrado_em IS DISTINCT FROM OLD.encerrado_em) THEN
    RAISE EXCEPTION 'Versão encerrada não muda de vigência.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER pln_versao_trava BEFORE INSERT OR UPDATE OR DELETE ON pln_versao
  FOR EACH ROW EXECUTE FUNCTION pln_versao_trava();

-- Vigência sem sobreposição entre as versões publicadas ou encerradas do mesmo plano (trava o plano: duas
-- publicações ao mesmo tempo não passam juntas).
CREATE FUNCTION pln_versao_vigencia() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.estado = 'rascunho' THEN
    RETURN NEW;
  END IF;
  PERFORM 1 FROM pln_plano WHERE id = NEW.plano_id FOR UPDATE;
  IF EXISTS (SELECT 1 FROM pln_versao v
              WHERE v.plano_id = NEW.plano_id AND v.id <> NEW.id AND v.estado <> 'rascunho'
                AND daterange(v.valido_de, v.valido_ate, '[]') && daterange(NEW.valido_de, NEW.valido_ate, '[]')) THEN
    RAISE EXCEPTION 'A vigência desta versão se sobrepõe à de outra versão publicada do plano.'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER pln_versao_vigencia AFTER INSERT OR UPDATE ON pln_versao
  FOR EACH ROW EXECUTE FUNCTION pln_versao_vigencia();

-- Preços, limites e módulos: só mudam enquanto a versão está em rascunho, e com a empresa da versão.
CREATE FUNCTION pln_filho_trava() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  est text;
  cia uuid;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT estado INTO est FROM pln_versao WHERE id = OLD.versao_id;
    IF est IS NOT NULL AND est <> 'rascunho' THEN
      RAISE EXCEPTION 'Versão publicada não muda: crie uma versão nova.' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  SELECT estado, company_id INTO est, cia FROM pln_versao WHERE id = NEW.versao_id;
  IF est <> 'rascunho' THEN
    RAISE EXCEPTION 'Versão publicada não muda: crie uma versão nova.' USING ERRCODE = 'check_violation';
  END IF;
  IF cia IS DISTINCT FROM NEW.company_id THEN
    RAISE EXCEPTION 'A linha tem de ser da mesma empresa da versão.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER pln_preco_trava BEFORE INSERT OR UPDATE OR DELETE ON pln_preco
  FOR EACH ROW EXECUTE FUNCTION pln_filho_trava();
CREATE TRIGGER pln_limite_trava BEFORE INSERT OR UPDATE OR DELETE ON pln_limite
  FOR EACH ROW EXECUTE FUNCTION pln_filho_trava();
CREATE TRIGGER pln_item_trava BEFORE INSERT OR UPDATE OR DELETE ON pln_item
  FOR EACH ROW EXECUTE FUNCTION pln_filho_trava();

-- Gateway: muda a qualquer momento, mas sempre com a empresa da versão.
CREATE FUNCTION pln_gateway_empresa() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pln_versao v WHERE v.id = NEW.versao_id AND v.company_id = NEW.company_id) THEN
    RAISE EXCEPTION 'A linha tem de ser da mesma empresa da versão.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER pln_gateway_empresa BEFORE INSERT OR UPDATE ON pln_gateway
  FOR EACH ROW EXECUTE FUNCTION pln_gateway_empresa();

-- RLS por empresa (segunda barreira atrás da regra de registro do ORM): mesma política das tabelas transacionais.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['pln_plano', 'pln_versao', 'pln_preco', 'pln_limite', 'pln_item', 'pln_gateway']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;

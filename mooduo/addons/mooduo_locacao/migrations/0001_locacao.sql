-- mooduo_locacao 0.1.0 (Fase 1): bens locáveis, seções e cláusulas, modelos de contrato, contratos, bens do contrato
-- (com a reserva por data), cláusulas copiadas no assinar, fotos de retirada e devolução.
-- Só cria tabelas novas (nenhum dado existente muda). Reverso em migrations_reverso/0001_reverso.sql.

CREATE TABLE loc_bem (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  produto_id      uuid NOT NULL REFERENCES core_produto(id),
  tipo            text NOT NULL DEFAULT 'equipamento' CHECK (tipo IN ('impressora', 'veiculo', 'equipamento')),
  identificacao   text NOT NULL CHECK (btrim(identificacao) <> ''),
  situacao        text NOT NULL DEFAULT 'disponivel' CHECK (situacao IN ('disponivel', 'locado', 'manutencao')),
  medidor         integer CHECK (medidor IS NULL OR medidor >= 0),
  observacao      text,
  ativo           boolean NOT NULL DEFAULT true
);
-- Número de série ou placa é único por empresa entre os bens ativos.
CREATE UNIQUE INDEX loc_bem_identificacao ON loc_bem (company_id, lower(btrim(identificacao))) WHERE ativo;
CREATE INDEX loc_bem_produto ON loc_bem (company_id, produto_id);

CREATE TABLE loc_secao (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL CHECK (btrim(nome) <> ''),
  ativo       boolean NOT NULL DEFAULT true
);

CREATE TABLE loc_clausula (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  titulo      text NOT NULL CHECK (btrim(titulo) <> ''),
  texto       text NOT NULL CHECK (btrim(texto) <> ''),
  ativo       boolean NOT NULL DEFAULT true
);

CREATE TABLE loc_secao_clausula (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  secao_id    uuid NOT NULL REFERENCES loc_secao(id) ON DELETE CASCADE,
  clausula_id uuid NOT NULL REFERENCES loc_clausula(id),
  ordem       integer NOT NULL DEFAULT 1,
  UNIQUE (secao_id, clausula_id)
);

CREATE TABLE loc_modelo (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL CHECK (btrim(nome) <> ''),
  observacao  text,
  ativo       boolean NOT NULL DEFAULT true
);

CREATE TABLE loc_modelo_secao (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  modelo_id   uuid NOT NULL REFERENCES loc_modelo(id) ON DELETE CASCADE,
  secao_id    uuid NOT NULL REFERENCES loc_secao(id),
  ordem       integer NOT NULL DEFAULT 1,
  UNIQUE (modelo_id, secao_id)
);

CREATE TABLE loc_contrato (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  numero       integer NOT NULL CHECK (numero > 0),
  cliente_id   uuid NOT NULL REFERENCES core_parceiro(id),
  modelo_id    uuid REFERENCES loc_modelo(id),
  inicio       date NOT NULL,
  fim          date NOT NULL,
  estado       text NOT NULL DEFAULT 'rascunho'
               CHECK (estado IN ('rascunho', 'assinado', 'em_andamento', 'encerrado', 'cancelado')),
  assinado_em  timestamptz,
  observacao   text,
  criado_em    timestamptz NOT NULL DEFAULT now(),
  CHECK (fim >= inicio),
  UNIQUE (company_id, numero)
);
CREATE INDEX loc_contrato_cliente ON loc_contrato (company_id, cliente_id);

CREATE TABLE loc_contrato_item (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  contrato_id         uuid NOT NULL REFERENCES loc_contrato(id),
  bem_id              uuid NOT NULL REFERENCES loc_bem(id),
  produto_id          uuid REFERENCES core_produto(id),
  inicio              date NOT NULL,
  fim                 date NOT NULL,
  estado              text NOT NULL DEFAULT 'pendente'
                      CHECK (estado IN ('pendente', 'retirado', 'devolvido', 'cancelado')),
  travado             boolean NOT NULL DEFAULT false,
  retirada_em         timestamptz,
  retirada_por        uuid REFERENCES core_user(id),
  leitura_inicial     integer CHECK (leitura_inicial IS NULL OR leitura_inicial >= 0),
  checklist_retirada  jsonb,
  devolucao_em        timestamptz,
  devolucao_por       uuid REFERENCES core_user(id),
  leitura_final       integer CHECK (leitura_final IS NULL OR leitura_final >= 0),
  checklist_devolucao jsonb,
  observacao          text,
  CHECK (fim >= inicio)
);
CREATE INDEX loc_contrato_item_contrato ON loc_contrato_item (contrato_id);
CREATE INDEX loc_contrato_item_bem ON loc_contrato_item (bem_id, inicio, fim) WHERE travado;

CREATE TABLE loc_contrato_clausula (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  contrato_id uuid NOT NULL REFERENCES loc_contrato(id),
  ordem       integer NOT NULL DEFAULT 1,
  secao_nome  text,
  titulo      text NOT NULL,
  texto       text NOT NULL
);
CREATE INDEX loc_contrato_clausula_contrato ON loc_contrato_clausula (contrato_id, ordem);

CREATE TABLE loc_foto (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  item_id     uuid NOT NULL REFERENCES loc_contrato_item(id),
  tipo        text NOT NULL CHECK (tipo IN ('retirada', 'devolucao')),
  nome        text,
  mime        text NOT NULL,
  tamanho     integer NOT NULL CHECK (tamanho > 0 AND tamanho <= 5242880),
  dados       bytea NOT NULL,
  criado_em   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX loc_foto_item ON loc_foto (item_id);

-- Trava da reserva. Um bem não pode estar em dois itens travados com datas sobrepostas. A trava é por bem (advisory
-- lock da transação): duas reservas do mesmo bem andam em fila, e a segunda vê a primeira já gravada. Assim a checagem
-- vale mesmo com duas telas ou dois processos ao mesmo tempo, não só na tela.
CREATE OR REPLACE FUNCTION loc_item_trava() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  estado_contrato text;
  contrato_outro  text;
BEGIN
  IF TG_OP = 'UPDATE' AND OLD.travado
     AND (NEW.bem_id IS DISTINCT FROM OLD.bem_id OR NEW.inicio IS DISTINCT FROM OLD.inicio
          OR NEW.fim IS DISTINCT FROM OLD.fim) THEN
    RAISE EXCEPTION 'Bem já reservado por contrato assinado: o bem e as datas não mudam. Cancele o contrato e faça outro.'
      USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'INSERT' THEN
    SELECT c.estado INTO estado_contrato FROM loc_contrato c WHERE c.id = NEW.contrato_id;
    IF estado_contrato IS DISTINCT FROM 'rascunho' THEN
      RAISE EXCEPTION 'Só se acrescenta bem a contrato em rascunho.' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  IF NEW.travado THEN
    PERFORM pg_advisory_xact_lock(hashtext('loc_bem:' || NEW.bem_id::text));
    SELECT 'LOC-' || lpad(c.numero::text, 6, '0') INTO contrato_outro
      FROM loc_contrato_item i JOIN loc_contrato c ON c.id = i.contrato_id
     WHERE i.bem_id = NEW.bem_id AND i.travado AND i.id <> NEW.id
       AND i.inicio <= NEW.fim AND NEW.inicio <= i.fim
     LIMIT 1;
    IF contrato_outro IS NOT NULL THEN
      RAISE EXCEPTION 'Bem já reservado no contrato % nessas datas.', contrato_outro
        USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER loc_item_trava BEFORE INSERT OR UPDATE OF travado, bem_id, inicio, fim ON loc_contrato_item
  FOR EACH ROW EXECUTE FUNCTION loc_item_trava();

-- Item só sai do contrato em rascunho e nunca reservado: o que já está assinado não se apaga.
CREATE OR REPLACE FUNCTION loc_item_nao_apaga() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  estado_contrato text;
BEGIN
  SELECT c.estado INTO estado_contrato FROM loc_contrato c WHERE c.id = OLD.contrato_id;
  IF OLD.travado OR estado_contrato IS DISTINCT FROM 'rascunho' THEN
    RAISE EXCEPTION 'Bem de contrato assinado não se tira do contrato. Cancele o contrato e faça outro.'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN OLD;
END;
$$;

CREATE TRIGGER loc_item_nao_apaga BEFORE DELETE ON loc_contrato_item
  FOR EACH ROW EXECUTE FUNCTION loc_item_nao_apaga();

-- Cláusula copiada no assinar não se altera nem se apaga: é o texto que o cliente assinou.
CREATE OR REPLACE FUNCTION loc_clausula_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'Cláusula de contrato assinado não se altera: o texto foi copiado no assinar.'
    USING ERRCODE = 'check_violation';
END;
$$;

CREATE TRIGGER loc_contrato_clausula_imutavel BEFORE UPDATE OR DELETE ON loc_contrato_clausula
  FOR EACH ROW EXECUTE FUNCTION loc_clausula_imutavel();

-- RLS por empresa (segunda barreira atrás da regra de registro do ORM): mesma política das tabelas transacionais.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'loc_bem', 'loc_secao', 'loc_clausula', 'loc_secao_clausula', 'loc_modelo', 'loc_modelo_secao',
    'loc_contrato', 'loc_contrato_item', 'loc_contrato_clausula', 'loc_foto'
  ]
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

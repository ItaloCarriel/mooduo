-- mooduo_3d 0.1.0 (etapa E1, esqueleto): categorias, modelos, versões (receita), parâmetros, ajustes salvos, modelos
-- globais ocultos, variantes, projetos, arquivos e exportações do Personalizador 3D. Só cria tabelas novas (nenhum dado
-- existente muda) e o grupo Curador Mooduo. Reverso em migrations_reverso/0001_reverso.sql.
--
-- Catálogo global da Mooduo = company_id NULL (como core_produto): toda empresa lê, nenhuma grava (RLS abaixo).

CREATE TABLE m3d_categoria (
  id          uuid PRIMARY KEY,
  company_id  uuid REFERENCES core_company(id),
  nome        text NOT NULL CHECK (btrim(nome) <> ''),
  slug        text NOT NULL CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  pai_id      uuid REFERENCES m3d_categoria(id),
  ordem       integer NOT NULL DEFAULT 10,
  icone       text,
  ativo       boolean NOT NULL DEFAULT true,
  CHECK (pai_id IS NULL OR pai_id <> id)
);
CREATE UNIQUE INDEX m3d_categoria_slug ON m3d_categoria
  (coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), slug) WHERE ativo;

CREATE TABLE m3d_modelo (
  id                            uuid PRIMARY KEY,
  company_id                    uuid REFERENCES core_company(id),
  codigo                        text NOT NULL CHECK (btrim(codigo) <> ''),
  nome                          text NOT NULL CHECK (btrim(nome) <> ''),
  descricao                     text,
  categoria_id                  uuid REFERENCES m3d_categoria(id),
  estado                        text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'publicado', 'arquivado')),
  versao_publicada_id           uuid,
  miniatura_arquivo_id          uuid REFERENCES msg_arquivo(id),
  tags                          jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(tags) = 'array'),
  destaque                      boolean NOT NULL DEFAULT false,
  licenca                       text NOT NULL DEFAULT 'empresa' CHECK (licenca IN ('mooduo', 'empresa', 'cc_by', 'cc_by_sa', 'outra')),
  autor_nome                    text,
  produto_id                    uuid REFERENCES core_produto(id),
  material_sugerido_produto_id  uuid REFERENCES core_produto(id),
  slug_publico                  text CHECK (slug_publico IS NULL OR slug_publico ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  criado_por                    uuid REFERENCES core_user(id),
  criado_em                     timestamptz NOT NULL DEFAULT now(),
  ativo                         boolean NOT NULL DEFAULT true,
  CHECK (estado <> 'publicado' OR versao_publicada_id IS NOT NULL)
);
CREATE UNIQUE INDEX m3d_modelo_codigo ON m3d_modelo
  (coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), lower(btrim(codigo))) WHERE ativo;
CREATE INDEX m3d_modelo_catalogo ON m3d_modelo (company_id, estado) WHERE ativo;

-- Receita (JSON, esquema v1 do plano §5.2). Imutável depois de publicada (trigger abaixo).
CREATE TABLE m3d_modelo_versao (
  id             uuid PRIMARY KEY,
  company_id     uuid REFERENCES core_company(id),
  modelo_id      uuid NOT NULL REFERENCES m3d_modelo(id),
  numero         integer NOT NULL CHECK (numero > 0),
  receita        jsonb NOT NULL CHECK (jsonb_typeof(receita) = 'object'),
  schema_versao  integer NOT NULL DEFAULT 1 CHECK (schema_versao > 0),
  motor_versao   text,
  hash_receita   text CHECK (hash_receita IS NULL OR hash_receita ~ '^[0-9a-f]{64}$'),
  publicado_em   timestamptz,
  publicado_por  uuid REFERENCES core_user(id),
  notas          text,
  UNIQUE (modelo_id, numero),
  CHECK (publicado_em IS NULL OR hash_receita IS NOT NULL)
);
ALTER TABLE m3d_modelo ADD CONSTRAINT m3d_modelo_versao_publicada_fk
  FOREIGN KEY (versao_publicada_id) REFERENCES m3d_modelo_versao(id);

-- Projeção de receita.parametros. Todo parâmetro tem ajuda; número tem unidade, mínimo e máximo (D21: plano_exigido
-- guarda o código técnico estável do plano, ex.: 'pro'; NULL = livre).
CREATE TABLE m3d_parametro (
  id             uuid PRIMARY KEY,
  company_id     uuid REFERENCES core_company(id),
  versao_id      uuid NOT NULL REFERENCES m3d_modelo_versao(id),
  chave          text NOT NULL CHECK (chave ~ '^[a-z][a-z0-9_]{0,39}$'),
  rotulo         text NOT NULL CHECK (btrim(rotulo) <> ''),
  tipo           text NOT NULL CHECK (tipo IN ('numero', 'inteiro', 'texto', 'cor', 'escolha', 'booleano', 'fonte', 'imagem', 'forma')),
  unidade        text CHECK (unidade IN ('mm', 'graus', '%', '—')),
  minimo         numeric,
  maximo         numeric,
  passo          numeric CHECK (passo IS NULL OR passo > 0),
  padrao         jsonb,
  opcoes         jsonb,
  ajuda          text NOT NULL CHECK (btrim(ajuda) <> ''),
  plano_exigido  text CHECK (plano_exigido IS NULL OR plano_exigido ~ '^[a-z][a-z0-9_]{0,29}$'),
  secao          text NOT NULL DEFAULT 'essencial' CHECK (secao IN ('essencial', 'cores', 'forma', 'avancado')),
  recolhida      boolean NOT NULL DEFAULT false,
  ordem          integer NOT NULL DEFAULT 10,
  obrigatorio    boolean NOT NULL DEFAULT false,
  UNIQUE (versao_id, chave),
  CHECK (tipo NOT IN ('numero', 'inteiro')
         OR (unidade IS NOT NULL AND minimo IS NOT NULL AND maximo IS NOT NULL AND minimo <= maximo))
);

-- Ajustes salvos. usuario_id NULL = Padrão da empresa (D22: só o Administrador grava esse e o cadeado; regra no ORM).
CREATE TABLE m3d_preset (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  modelo_id       uuid NOT NULL REFERENCES m3d_modelo(id),
  usuario_id      uuid REFERENCES core_user(id),
  nome            text NOT NULL CHECK (btrim(nome) <> ''),
  valores         jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(valores) = 'object'),
  bloqueado       boolean NOT NULL DEFAULT false,
  padrao_da_casa  boolean NOT NULL DEFAULT false,
  criado_em       timestamptz NOT NULL DEFAULT now(),
  ativo           boolean NOT NULL DEFAULT true,
  CHECK (NOT padrao_da_casa OR usuario_id IS NULL)
);
CREATE UNIQUE INDEX m3d_preset_padrao_da_casa ON m3d_preset (company_id, modelo_id) WHERE padrao_da_casa AND ativo;
CREATE INDEX m3d_preset_modelo ON m3d_preset (company_id, modelo_id, usuario_id) WHERE ativo;

-- Modelo global que a empresa escondeu do catálogo dela.
CREATE TABLE m3d_modelo_oculto (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  modelo_id     uuid NOT NULL REFERENCES m3d_modelo(id),
  ocultado_por  uuid REFERENCES core_user(id),
  ocultado_em   timestamptz NOT NULL DEFAULT now(),
  ativo         boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX m3d_modelo_oculto_unico ON m3d_modelo_oculto (company_id, modelo_id) WHERE ativo;

CREATE TABLE m3d_variante (
  id                    uuid PRIMARY KEY,
  company_id            uuid REFERENCES core_company(id),
  modelo_id             uuid NOT NULL REFERENCES m3d_modelo(id),
  nome                  text NOT NULL CHECK (btrim(nome) <> ''),
  valores               jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(valores) = 'object'),
  produto_id            uuid REFERENCES core_produto(id),
  miniatura_arquivo_id  uuid REFERENCES msg_arquivo(id),
  ordem                 integer NOT NULL DEFAULT 10,
  padrao                boolean NOT NULL DEFAULT false,
  ativo                 boolean NOT NULL DEFAULT true
);
CREATE INDEX m3d_variante_modelo ON m3d_variante (modelo_id) WHERE ativo;

-- Personalização salva. Situações do adendo rev 1.2: Rascunho, Salvo, Baixado e Modelo arquivado (+ Encomendado, fase 2).
CREATE TABLE m3d_projeto (
  id                    uuid PRIMARY KEY,
  company_id            uuid NOT NULL REFERENCES core_company(id),
  modelo_id             uuid NOT NULL REFERENCES m3d_modelo(id),
  versao_id             uuid NOT NULL REFERENCES m3d_modelo_versao(id),
  variante_id           uuid REFERENCES m3d_variante(id),
  nome                  text NOT NULL CHECK (btrim(nome) <> ''),
  valores               jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(valores) = 'object'),
  ativos                jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(ativos) = 'array'),
  miniatura_arquivo_id  uuid REFERENCES msg_arquivo(id),
  dono_tipo             text NOT NULL DEFAULT 'usuario' CHECK (dono_tipo IN ('usuario', 'parceiro', 'anonimo')),
  usuario_id            uuid REFERENCES core_user(id),
  parceiro_id           uuid REFERENCES core_parceiro(id),
  token_hash            text CHECK (token_hash IS NULL OR token_hash ~ '^[0-9a-f]{64}$'),
  estado                text NOT NULL DEFAULT 'rascunho'
                        CHECK (estado IN ('rascunho', 'salvo', 'baixado', 'modelo_arquivado', 'encomendado')),
  expira_em             timestamptz,
  criado_em             timestamptz NOT NULL DEFAULT now(),
  alterado_em           timestamptz NOT NULL DEFAULT now(),
  ativo                 boolean NOT NULL DEFAULT true,
  CHECK (dono_tipo <> 'usuario' OR usuario_id IS NOT NULL),
  CHECK (dono_tipo <> 'parceiro' OR parceiro_id IS NOT NULL),
  CHECK (dono_tipo <> 'anonimo' OR (token_hash IS NOT NULL AND expira_em IS NOT NULL))
);
CREATE INDEX m3d_projeto_dono ON m3d_projeto (company_id, usuario_id) WHERE ativo;
CREATE UNIQUE INDEX m3d_projeto_token ON m3d_projeto (token_hash) WHERE token_hash IS NOT NULL;

-- Imagens enviadas, contornos, fontes e malhas prontas (arquivo em msg_arquivo). Imagem do cliente só com a declaração
-- de direitos (plano §5.8).
CREATE TABLE m3d_ativo (
  id                 uuid PRIMARY KEY,
  company_id         uuid REFERENCES core_company(id),
  arquivo_id         uuid REFERENCES msg_arquivo(id),
  tipo               text NOT NULL CHECK (tipo IN ('imagem', 'contorno', 'fonte', 'malha_base', 'miniatura')),
  nome               text NOT NULL CHECK (btrim(nome) <> ''),
  mime               text,
  bytes              bigint CHECK (bytes IS NULL OR bytes >= 0),
  largura            integer CHECK (largura IS NULL OR largura > 0),
  altura             integer CHECK (altura IS NULL OR altura > 0),
  sha256             text CHECK (sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'),
  origem             text NOT NULL DEFAULT 'empresa' CHECK (origem IN ('cliente', 'empresa', 'mooduo')),
  licenca            text,
  declarou_direitos  boolean NOT NULL DEFAULT false,
  declarou_em        timestamptz,
  contorno           jsonb,
  removido_em        timestamptz,
  ativo              boolean NOT NULL DEFAULT true,
  CHECK (origem <> 'cliente' OR (declarou_direitos AND declarou_em IS NOT NULL))
);
CREATE INDEX m3d_ativo_sha ON m3d_ativo (company_id, sha256);

-- Registro de toda exportação (auditoria, métricas, produção). Não muda nem é apagado (trigger abaixo).
CREATE TABLE m3d_exportacao (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  projeto_id    uuid NOT NULL REFERENCES m3d_projeto(id),
  versao_id     uuid NOT NULL REFERENCES m3d_modelo_versao(id),
  formato       text NOT NULL CHECK (formato IN ('stl', 'obj', '3mf', 'zip')),
  triangulos    integer CHECK (triangulos IS NULL OR triangulos BETWEEN 0 AND 500000),
  partes        integer CHECK (partes IS NULL OR partes > 0),
  bytes         bigint CHECK (bytes IS NULL OR bytes >= 0),
  sha256        text CHECK (sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'),
  valores_hash  text,
  motor_versao  text,
  arquivo_id    uuid REFERENCES msg_arquivo(id),
  gerado_por    uuid REFERENCES core_user(id),
  gerado_em     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX m3d_exportacao_projeto ON m3d_exportacao (company_id, projeto_id);

-- ---------------------------------------------------------------------------------------------------------------
-- Empresa coerente entre o registro e o que ele referencia. Argumentos: tabela do pai, coluna, regra:
--   igual            o pai é da mesma empresa (ou os dois são globais);
--   global_ou_igual  o pai é global ou da mesma empresa (personalização de modelo global);
--   global           o pai tem de ser global (ocultar modelo).
-- Pai que o RLS esconde (outra empresa) conta como de outra empresa.
CREATE FUNCTION m3d_confere_empresa() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  ref uuid := (to_jsonb(NEW) ->> TG_ARGV[1])::uuid;
  achou boolean;
  empresa_pai uuid;
BEGIN
  IF ref IS NULL THEN
    RETURN NEW;
  END IF;
  EXECUTE format('SELECT true, company_id FROM %I WHERE id = $1', TG_ARGV[0]) INTO achou, empresa_pai USING ref;
  IF achou IS NULL
     OR (TG_ARGV[2] = 'igual' AND empresa_pai IS DISTINCT FROM NEW.company_id)
     OR (TG_ARGV[2] = 'global_ou_igual' AND empresa_pai IS NOT NULL AND empresa_pai IS DISTINCT FROM NEW.company_id)
     OR (TG_ARGV[2] = 'global' AND empresa_pai IS NOT NULL) THEN
    RAISE EXCEPTION '%.%: o registro referenciado é de outra empresa', TG_TABLE_NAME, TG_ARGV[1]
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER m3d_categoria_pai BEFORE INSERT OR UPDATE ON m3d_categoria
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_categoria', 'pai_id', 'global_ou_igual');
CREATE TRIGGER m3d_modelo_categoria BEFORE INSERT OR UPDATE ON m3d_modelo
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_categoria', 'categoria_id', 'global_ou_igual');
CREATE TRIGGER m3d_modelo_versao_publicada BEFORE INSERT OR UPDATE ON m3d_modelo
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo_versao', 'versao_publicada_id', 'igual');
CREATE TRIGGER m3d_modelo_versao_modelo BEFORE INSERT OR UPDATE ON m3d_modelo_versao
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo', 'modelo_id', 'igual');
CREATE TRIGGER m3d_parametro_versao BEFORE INSERT OR UPDATE ON m3d_parametro
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo_versao', 'versao_id', 'igual');
CREATE TRIGGER m3d_variante_modelo BEFORE INSERT OR UPDATE ON m3d_variante
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo', 'modelo_id', 'igual');
CREATE TRIGGER m3d_preset_modelo BEFORE INSERT OR UPDATE ON m3d_preset
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo', 'modelo_id', 'global_ou_igual');
CREATE TRIGGER m3d_modelo_oculto_modelo BEFORE INSERT OR UPDATE ON m3d_modelo_oculto
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo', 'modelo_id', 'global');
CREATE TRIGGER m3d_projeto_modelo BEFORE INSERT OR UPDATE ON m3d_projeto
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo', 'modelo_id', 'global_ou_igual');
CREATE TRIGGER m3d_projeto_versao BEFORE INSERT OR UPDATE ON m3d_projeto
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo_versao', 'versao_id', 'global_ou_igual');
CREATE TRIGGER m3d_projeto_variante BEFORE INSERT OR UPDATE ON m3d_projeto
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_variante', 'variante_id', 'global_ou_igual');
CREATE TRIGGER m3d_exportacao_projeto BEFORE INSERT ON m3d_exportacao
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_projeto', 'projeto_id', 'igual');
CREATE TRIGGER m3d_exportacao_versao BEFORE INSERT ON m3d_exportacao
  FOR EACH ROW EXECUTE FUNCTION m3d_confere_empresa('m3d_modelo_versao', 'versao_id', 'global_ou_igual');

-- Versão publicada não muda nem some (o projeto antigo continua abrindo na versão dele). Os parâmetros dela também não.
CREATE FUNCTION m3d_versao_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.publicado_em IS NULL THEN
    IF TG_OP = 'DELETE' THEN
      RETURN OLD;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Versão publicada do modelo 3D não é apagada.' USING ERRCODE = 'check_violation';
  END IF;
  IF (NEW.modelo_id, NEW.numero, NEW.receita, NEW.schema_versao, NEW.motor_versao, NEW.hash_receita,
      NEW.publicado_em, NEW.company_id)
     IS DISTINCT FROM
     (OLD.modelo_id, OLD.numero, OLD.receita, OLD.schema_versao, OLD.motor_versao, OLD.hash_receita,
      OLD.publicado_em, OLD.company_id) THEN
    RAISE EXCEPTION 'Versão publicada do modelo 3D não muda: crie uma versão nova.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER m3d_modelo_versao_imutavel BEFORE UPDATE OR DELETE ON m3d_modelo_versao
  FOR EACH ROW EXECUTE FUNCTION m3d_versao_imutavel();

CREATE FUNCTION m3d_parametro_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  publicada boolean := false;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT publicado_em IS NOT NULL INTO publicada FROM m3d_modelo_versao WHERE id = OLD.versao_id;
  END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') AND NOT coalesce(publicada, false) THEN
    SELECT publicado_em IS NOT NULL INTO publicada FROM m3d_modelo_versao WHERE id = NEW.versao_id;
  END IF;
  IF coalesce(publicada, false) THEN
    RAISE EXCEPTION 'Os parâmetros de uma versão publicada não mudam: crie uma versão nova.' USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER m3d_parametro_imutavel BEFORE INSERT OR UPDATE OR DELETE ON m3d_parametro
  FOR EACH ROW EXECUTE FUNCTION m3d_parametro_imutavel();

CREATE FUNCTION m3d_exportacao_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'Registro de exportação 3D não muda nem é apagado.' USING ERRCODE = 'check_violation';
END;
$$;
CREATE TRIGGER m3d_exportacao_imutavel BEFORE UPDATE OR DELETE ON m3d_exportacao
  FOR EACH ROW EXECUTE FUNCTION m3d_exportacao_imutavel();

-- ---------------------------------------------------------------------------------------------------------------
-- RLS FORCE (padrão de mooduo_website/migrations/0001_site.sql). Tabelas que aceitam o global: lê o global e o das
-- empresas permitidas; grava, altera e apaga só nas empresas permitidas (o global fica só leitura).
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['m3d_categoria', 'm3d_modelo', 'm3d_modelo_versao', 'm3d_parametro', 'm3d_variante', 'm3d_ativo']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I FOR SELECT USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))',
                   t || '_ler', t);
    EXECUTE format('CREATE POLICY %I ON %I FOR INSERT WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
                   t || '_criar', t);
    EXECUTE format('CREATE POLICY %I ON %I FOR UPDATE USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_alterar', t);
    EXECUTE format('CREATE POLICY %I ON %I FOR DELETE USING (company_id = ANY (mooduo_allowed_companies()))',
                   t || '_apagar', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['m3d_preset', 'm3d_modelo_oculto', 'm3d_projeto', 'm3d_exportacao']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;

-- Grupo do time da Mooduo que cuida do catálogo global (etapa E5). O par Usuário/Administrador do app nasce sozinho
-- (mooduo_settings/acesso_padrao.py) com a chave do app, personalizador_3d.
INSERT INTO acesso_grupo (id, nome, categoria, nivel, descricao, sistema, padrao)
VALUES (gen_random_uuid(), 'Curador Mooduo', 'personalizador_3d', 30,
        'Time da Mooduo: cria e publica os modelos, categorias, fontes e malhas do catálogo global.', true, false)
ON CONFLICT (categoria, nome) DO UPDATE SET ativo = true;          -- reaplicada depois do reverso: o grupo arquivado volta

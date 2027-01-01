-- Catálogo administrativo. As tabelas são privadas do serviço (não publicadas ao ORM genérico).
CREATE TABLE trein_curso (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id),
    responsavel_id uuid NOT NULL REFERENCES core_user(id),
    estado text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho','publicado','arquivado')),
    publicada_id uuid,
    criado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id,id),
    CHECK ((estado='rascunho' AND publicada_id IS NULL) OR (estado='publicado' AND publicada_id IS NOT NULL) OR estado='arquivado')
);
CREATE TABLE trein_versao (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL,
    curso_id uuid NOT NULL,
    numero integer NOT NULL CHECK (numero > 0),
    revisao integer NOT NULL DEFAULT 1 CHECK (revisao > 0),
    titulo text NOT NULL CHECK (length(trim(titulo)) BETWEEN 1 AND 180),
    descricao text NOT NULL DEFAULT '',
    categoria text NOT NULL DEFAULT '',
    tags text[] NOT NULL DEFAULT '{}',
    nivel text NOT NULL DEFAULT 'basico' CHECK (nivel IN ('basico','intermediario','avancado')),
    idioma text NOT NULL DEFAULT 'pt-BR' CHECK (length(idioma) BETWEEN 2 AND 20),
    duracao_min integer NOT NULL DEFAULT 0 CHECK (duracao_min BETWEEN 0 AND 100000),
    modalidade text NOT NULL DEFAULT 'online' CHECK (modalidade IN ('online','presencial','hibrido')),
    visibilidade text NOT NULL DEFAULT 'restrito' CHECK (visibilidade IN ('publico','restrito','link','turma')),
    inscricao text NOT NULL DEFAULT 'manual' CHECK (inscricao IN ('manual','convite','auto','link','turma')),
    conclusao text NOT NULL DEFAULT 'obrigatorias' CHECK (conclusao IN ('obrigatorias','todas','avaliacao')),
    nota_min numeric(5,2) NOT NULL DEFAULT 0 CHECK (nota_min BETWEEN 0 AND 100),
    sequencial boolean NOT NULL DEFAULT false,
    capa bytea,
    publicada_em timestamptz,
    publicada_por uuid REFERENCES core_user(id),
    FOREIGN KEY (company_id,curso_id) REFERENCES trein_curso(company_id,id),
    UNIQUE (company_id,curso_id,id),
    UNIQUE (company_id,curso_id,numero),
    CHECK ((publicada_em IS NULL) = (publicada_por IS NULL)),
    CHECK (capa IS NULL OR octet_length(capa) BETWEEN 1 AND 4194304)
);
CREATE UNIQUE INDEX trein_versao_um_rascunho ON trein_versao(company_id,curso_id) WHERE publicada_em IS NULL;
ALTER TABLE trein_curso ADD CONSTRAINT trein_curso_publicada_fk
    FOREIGN KEY (company_id,id,publicada_id) REFERENCES trein_versao(company_id,curso_id,id);
CREATE FUNCTION trein_curso_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND (NEW.id,NEW.company_id) IS DISTINCT FROM (OLD.id,OLD.company_id) THEN
        RAISE EXCEPTION 'O curso não muda de empresa' USING ERRCODE='check_violation';
    END IF;
    IF NEW.publicada_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trein_versao v
        WHERE v.company_id=NEW.company_id AND v.curso_id=NEW.id AND v.id=NEW.publicada_id AND v.publicada_em IS NOT NULL) THEN
        RAISE EXCEPTION 'A versão indicada ainda não foi publicada' USING ERRCODE='check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trein_curso_guard BEFORE INSERT OR UPDATE ON trein_curso FOR EACH ROW EXECUTE FUNCTION trein_curso_guard();
CREATE INDEX trein_curso_responsavel ON trein_curso(company_id,responsavel_id);
CREATE TABLE trein_secao (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL,
    curso_id uuid NOT NULL,
    versao_id uuid NOT NULL,
    titulo text NOT NULL CHECK (length(trim(titulo)) BETWEEN 1 AND 180),
    ordem integer NOT NULL CHECK (ordem BETWEEN 0 AND 99999),
    FOREIGN KEY (company_id,curso_id,versao_id) REFERENCES trein_versao(company_id,curso_id,id),
    UNIQUE (company_id,curso_id,versao_id,id)
);
CREATE TABLE trein_licao (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL,
    curso_id uuid NOT NULL,
    versao_id uuid NOT NULL,
    secao_id uuid NOT NULL,
    titulo text NOT NULL CHECK (length(trim(titulo)) BETWEEN 1 AND 180),
    ordem integer NOT NULL CHECK (ordem BETWEEN 0 AND 99999),
    obrigatoria boolean NOT NULL DEFAULT true,
    tipo text NOT NULL CHECK (tipo IN ('artigo','imagem','pdf','video_url','video_arquivo')),
    texto text NOT NULL DEFAULT '',
    url text,
    arquivo bytea,
    mime text,
    FOREIGN KEY (company_id,curso_id,versao_id,secao_id) REFERENCES trein_secao(company_id,curso_id,versao_id,id),
    CHECK (arquivo IS NULL OR octet_length(arquivo) BETWEEN 1 AND 5242880),
    CHECK ((tipo='artigo' AND length(trim(texto))>0 AND arquivo IS NULL AND url IS NULL AND mime IS NULL)
        OR (tipo='video_url' AND url IS NOT NULL AND arquivo IS NULL AND mime IS NULL)
        OR (tipo='imagem' AND arquivo IS NOT NULL AND mime IS NOT NULL AND mime='image/jpeg' AND url IS NULL)
        OR (tipo='pdf' AND arquivo IS NOT NULL AND mime IS NOT NULL AND mime='application/pdf' AND url IS NULL)
        OR (tipo='video_arquivo' AND arquivo IS NOT NULL AND mime IS NOT NULL AND mime IN ('video/mp4','video/webm') AND url IS NULL))
);
CREATE INDEX trein_secao_versao ON trein_secao(company_id,curso_id,versao_id,ordem,id);
CREATE INDEX trein_licao_secao ON trein_licao(company_id,curso_id,versao_id,secao_id,ordem,id);
CREATE TABLE trein_prerequisito (
    company_id uuid NOT NULL,
    curso_id uuid NOT NULL,
    versao_id uuid NOT NULL,
    requisito_id uuid NOT NULL,
    PRIMARY KEY (company_id,curso_id,versao_id,requisito_id),
    FOREIGN KEY (company_id,curso_id,versao_id) REFERENCES trein_versao(company_id,curso_id,id),
    FOREIGN KEY (company_id,requisito_id) REFERENCES trein_curso(company_id,id),
    CHECK (curso_id <> requisito_id)
);
CREATE TABLE trein_evento (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL,
    curso_id uuid NOT NULL,
    ator_id uuid NOT NULL REFERENCES core_user(id),
    versao_id uuid,
    alvo_id uuid,
    acao text NOT NULL CHECK (acao IN ('criar','editar','publicar','nova_versao','duplicar','arquivar','secao','licao','remover_secao','remover_licao')),
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (company_id,curso_id) REFERENCES trein_curso(company_id,id),
    FOREIGN KEY (company_id,curso_id,versao_id) REFERENCES trein_versao(company_id,curso_id,id)
);
CREATE INDEX trein_evento_curso ON trein_evento(company_id,curso_id,criado_em);

-- Apenas as ações do serviço publicam; até publicadas, as versões admitem edição.
CREATE FUNCTION trein_versao_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        IF NEW.publicada_em IS NOT NULL THEN RAISE EXCEPTION 'A versão deve nascer como rascunho' USING ERRCODE='check_violation'; END IF;
        RETURN NEW;
    END IF;
    IF OLD.publicada_em IS NOT NULL THEN RAISE EXCEPTION 'Uma versão publicada é imutável' USING ERRCODE='check_violation'; END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    IF (NEW.id,NEW.company_id,NEW.curso_id,NEW.numero) IS DISTINCT FROM (OLD.id,OLD.company_id,OLD.curso_id,OLD.numero) THEN
        RAISE EXCEPTION 'A identidade da versão é imutável' USING ERRCODE='check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trein_versao_guard BEFORE INSERT OR UPDATE OR DELETE ON trein_versao FOR EACH ROW EXECUTE FUNCTION trein_versao_guard();
CREATE FUNCTION trein_conteudo_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE publicada timestamptz;
BEGIN
    IF TG_OP IN ('UPDATE','DELETE') THEN
        SELECT publicada_em INTO publicada FROM trein_versao WHERE company_id=OLD.company_id AND curso_id=OLD.curso_id AND id=OLD.versao_id FOR UPDATE;
        IF NOT FOUND OR publicada IS NOT NULL THEN RAISE EXCEPTION 'O conteúdo publicado não pode ser alterado' USING ERRCODE='check_violation'; END IF;
    END IF;
    IF TG_OP IN ('INSERT','UPDATE') THEN
        SELECT publicada_em INTO publicada FROM trein_versao WHERE company_id=NEW.company_id AND curso_id=NEW.curso_id AND id=NEW.versao_id FOR UPDATE;
        IF NOT FOUND OR publicada IS NOT NULL THEN RAISE EXCEPTION 'O conteúdo publicado não pode ser alterado' USING ERRCODE='check_violation'; END IF;
        IF TG_OP='UPDATE' AND (OLD.company_id,OLD.curso_id,OLD.versao_id) IS DISTINCT FROM (NEW.company_id,NEW.curso_id,NEW.versao_id) THEN
            RAISE EXCEPTION 'O conteúdo não muda de versão' USING ERRCODE='check_violation';
        END IF;
        RETURN NEW;
    END IF;
    RETURN OLD;
END $$;
DO $$ DECLARE t text; BEGIN
    FOREACH t IN ARRAY ARRAY['trein_secao','trein_licao','trein_prerequisito'] LOOP
        EXECUTE format('CREATE TRIGGER %I BEFORE INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION trein_conteudo_guard()', t||'_guard',t);
    END LOOP;
END $$;
CREATE FUNCTION trein_evento_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'O histórico de treinamento não pode ser alterado' USING ERRCODE='check_violation'; END $$;
CREATE TRIGGER trein_evento_guard BEFORE UPDATE OR DELETE ON trein_evento FOR EACH ROW EXECUTE FUNCTION trein_evento_guard();

-- Os grupos são os grupos nativos. Nenhum usuário é inscrito ou promovido automaticamente.
INSERT INTO acesso_grupo(id,nome,categoria,nivel,descricao,sistema,padrao) VALUES
    (gen_random_uuid(),'Usuário','treinamentos',10,'Participante de treinamentos (área disponível em fase posterior).',true,false),
    (gen_random_uuid(),'Instrutor','treinamentos',15,'Gerencia os cursos sob sua responsabilidade.',true,false),
    (gen_random_uuid(),'Administrador','treinamentos',20,'Administra os cursos de sua empresa.',true,false)
ON CONFLICT (categoria,nome) DO NOTHING;
INSERT INTO acesso_grupo_implica(grupo_id,implica_id)
 SELECT a.id,b.id FROM acesso_grupo a JOIN acesso_grupo b ON b.categoria=a.categoria
 WHERE a.categoria='treinamentos' AND a.nome='Administrador' AND b.nome='Instrutor'
ON CONFLICT DO NOTHING;
-- FORCE RLS é a segunda barreira de empresa. Serviço valida usuário ativo, grupo, módulo e curso em cada ação.
DO $$ DECLARE t text; BEGIN
    FOREACH t IN ARRAY ARRAY['trein_curso','trein_versao','trein_secao','trein_licao','trein_prerequisito','trein_evento'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
        EXECUTE format('CREATE POLICY %I ON %I USING (company_id=ANY(mooduo_allowed_companies())) WITH CHECK (company_id=ANY(mooduo_allowed_companies()))',t||'_empresa',t);
    END LOOP;
END $$;

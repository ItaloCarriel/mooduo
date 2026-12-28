-- Uma reserva física não pode perder seu depósito ou tornar-se um serviço.
-- As FKs conferem integridade mesmo quando a RLS esconde a reserva de outra
-- empresa que utiliza o mesmo produto/tipo compartilhado. Não use um SELECT
-- de holds no trigger de produto: esse SELECT seria incompleto sob RLS.
ALTER TABLE estoque_ponto ADD CONSTRAINT estoque_ponto_brinde_ativo
    UNIQUE (company_id,id,ativo);

ALTER TABLE core_produto
    ADD COLUMN brinde_elegivel boolean GENERATED ALWAYS AS
        (ativo AND deleted_at IS NULL AND NOT controla_lote AND NOT mao_de_obra) STORED,
    ADD COLUMN brinde_empresa_chave text GENERATED ALWAYS AS (coalesce(company_id::text,'')) STORED,
    ADD COLUMN brinde_tipo_chave text GENERATED ALWAYS AS (coalesce(tipo_produto::text,'')) STORED,
    ADD CONSTRAINT core_produto_brinde_identidade
        UNIQUE (id,brinde_elegivel,brinde_empresa_chave,brinde_tipo_chave);

-- Mesmo critério de regras_contabeis.tipo_sem_estoque; um tipo arquivado
-- nunca deve ser aceito como prova de que o produto continua físico.
ALTER TABLE catalogo_tipo_produto
    ADD COLUMN brinde_elegivel boolean GENERATED ALWAYS AS
        (deleted_at IS NULL AND (coalesce(codigo,'') NOT IN ('07','09','99') OR conta_estoque_id IS NOT NULL)) STORED,
    ADD CONSTRAINT catalogo_tipo_brinde_elegivel UNIQUE (id,brinde_elegivel);

ALTER TABLE estoque_promocao_brinde
    ADD COLUMN cadastro_ativo boolean NOT NULL DEFAULT true CHECK (cadastro_ativo),
    ADD COLUMN produto_empresa_chave text,
    ADD COLUMN produto_tipo_chave text,
    ADD COLUMN tipo_id uuid;

-- Backfill de bases de teste já migradas: o instalador executa cada migração
-- em transação. Qualquer reserva inconsistente interrompe a migração em vez
-- de descartá-la. Não muda quantidade, ponto, intenção nem estado.
SELECT set_config('mooduo.allowed_company_ids',
    coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);
ALTER TABLE estoque_promocao_brinde DISABLE TRIGGER estoque_promocao_brinde_admissao;
UPDATE estoque_promocao_brinde e
    SET produto_empresa_chave=p.brinde_empresa_chave,
        produto_tipo_chave=p.brinde_tipo_chave,
        tipo_id=p.tipo_produto
    FROM core_produto p WHERE p.id=e.produto_id;
ALTER TABLE estoque_promocao_brinde ENABLE TRIGGER estoque_promocao_brinde_admissao;

ALTER TABLE estoque_promocao_brinde
    ALTER COLUMN produto_empresa_chave SET NOT NULL,
    ALTER COLUMN produto_tipo_chave SET NOT NULL,
    ADD CONSTRAINT estoque_brinde_empresa_cadastro
        CHECK (produto_empresa_chave IN ('',company_id::text)),
    ADD CONSTRAINT estoque_brinde_tipo_cadastro
        CHECK (produto_tipo_chave=coalesce(tipo_id::text,'')),
    ADD CONSTRAINT estoque_brinde_ponto_ativo
        FOREIGN KEY (company_id,ponto_id,cadastro_ativo)
        REFERENCES estoque_ponto(company_id,id,ativo),
    ADD CONSTRAINT estoque_brinde_produto_elegivel
        FOREIGN KEY (produto_id,cadastro_ativo,produto_empresa_chave,produto_tipo_chave)
        REFERENCES core_produto(id,brinde_elegivel,brinde_empresa_chave,brinde_tipo_chave),
    ADD CONSTRAINT estoque_brinde_tipo_elegivel
        FOREIGN KEY (tipo_id,cadastro_ativo) REFERENCES catalogo_tipo_produto(id,brinde_elegivel);

CREATE FUNCTION estoque_vincular_cadastro_brinde()
RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
DECLARE p record;
BEGIN
    SELECT brinde_empresa_chave,brinde_tipo_chave,tipo_produto INTO p
        FROM core_produto WHERE id=NEW.produto_id AND brinde_elegivel
        AND (company_id IS NULL OR company_id=NEW.company_id) FOR SHARE NOWAIT;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Produto de brinde precisa ser ativo e sem controle de lote' USING ERRCODE='23514';
    END IF;
    IF p.tipo_produto IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM catalogo_tipo_produto WHERE id=p.tipo_produto AND brinde_elegivel
        AND (company_id IS NULL OR company_id=NEW.company_id) FOR SHARE NOWAIT
    ) THEN
        RAISE EXCEPTION 'Tipo de produto de brinde precisa permitir estoque' USING ERRCODE='23514';
    END IF;
    NEW.cadastro_ativo=true;
    NEW.produto_empresa_chave=p.brinde_empresa_chave;
    NEW.produto_tipo_chave=p.brinde_tipo_chave;
    NEW.tipo_id=p.tipo_produto;
    RETURN NEW;
END;
$$;
-- Executa depois da admissão de 0014, ainda antes das FKs.
CREATE TRIGGER estoque_promocao_brinde_vincular_cadastro
BEFORE INSERT ON estoque_promocao_brinde
FOR EACH ROW EXECUTE FUNCTION estoque_vincular_cadastro_brinde();
SELECT set_config('mooduo.allowed_company_ids', '', true);
CREATE INDEX estoque_brinde_produto_guardado ON estoque_promocao_brinde(produto_id);
CREATE INDEX estoque_brinde_tipo_guardado ON estoque_promocao_brinde(tipo_id);

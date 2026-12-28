-- Parametrização específica de remessa de brinde. Não habilita nenhum canal.
-- A nova versão substitui a anterior a partir do início; se expirar, não há fallback.
CREATE TABLE estoque_brinde_config_fiscal (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES core_company(id),
    produto_id uuid NOT NULL REFERENCES core_produto(id),
    ponto_id uuid NOT NULL,
    uf_origem text NOT NULL CHECK (uf_origem ~ '^[A-Z]{2}$'),
    uf_destino text NOT NULL CHECK (uf_destino ~ '^[A-Z]{2}$'),
    municipio_origem text NOT NULL CHECK (municipio_origem ~ '^[0-9]{7}$'),
    municipio_destino text NOT NULL CHECK (municipio_destino ~ '^[0-9]{7}$'),
    crt smallint NOT NULL CHECK (crt IN (1,2,3,4)),
    ind_ie smallint NOT NULL CHECK (ind_ie IN (1,2,9)),
    ind_final boolean NOT NULL,
    inicio date NOT NULL,
    fim date NOT NULL CHECK (fim > inicio),
    dados jsonb NOT NULL CHECK (jsonb_typeof(dados)='object'),
    responsavel_id uuid NOT NULL REFERENCES core_user(id),
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(company_id,ponto_id) REFERENCES estoque_ponto(company_id,id),
    UNIQUE(company_id,produto_id,ponto_id,uf_origem,uf_destino,municipio_origem,municipio_destino,crt,ind_ie,ind_final,inicio)
);
ALTER TABLE estoque_brinde_config_fiscal ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_config_fiscal FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_brinde_config_fiscal_leitura ON estoque_brinde_config_fiscal FOR SELECT
    USING (company_id=ANY(mooduo_allowed_companies()));
CREATE POLICY estoque_brinde_config_fiscal_criacao ON estoque_brinde_config_fiscal FOR INSERT
    WITH CHECK (
        company_id=ANY(mooduo_allowed_companies())
        AND responsavel_id::text=current_setting('mooduo.user_id',true)
        AND EXISTS (SELECT 1 FROM core_user u WHERE u.id=responsavel_id AND u.ativo AND u.is_admin)
        AND EXISTS (SELECT 1 FROM core_produto p WHERE p.id=produto_id
                    AND (p.company_id IS NULL OR p.company_id=estoque_brinde_config_fiscal.company_id))
    );
-- Sem UPDATE/DELETE, inclusive em rotinas administrativas: preservar versão e autoria.
CREATE FUNCTION estoque_brinde_config_fiscal_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Configuração fiscal de brinde é versionada; crie outra versão' USING ERRCODE='23514';
END;
$$;
CREATE TRIGGER estoque_brinde_config_fiscal_preservar
    BEFORE UPDATE OR DELETE ON estoque_brinde_config_fiscal
    FOR EACH ROW EXECUTE FUNCTION estoque_brinde_config_fiscal_imutavel();

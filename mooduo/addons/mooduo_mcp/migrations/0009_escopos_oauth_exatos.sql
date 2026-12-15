-- NULL/NULL preserves existing OAuth and explicitly issued manual keys.
ALTER TABLE mcp_oauth_codigo ADD COLUMN ferramentas_oauth text[];
ALTER TABLE mcp_oauth_codigo ADD COLUMN escopos_oauth text[];
ALTER TABLE mcp_conexao ADD COLUMN ferramentas_oauth text[];
ALTER TABLE mcp_conexao ADD COLUMN escopos_oauth text[];

ALTER TABLE mcp_oauth_codigo ADD CONSTRAINT mcp_oauth_codigo_ferramentas_validas CHECK (
    (ferramentas_oauth IS NULL AND escopos_oauth IS NULL) OR (
        ferramentas_oauth IS NOT NULL AND escopos_oauth IS NOT NULL
        AND cardinality(ferramentas_oauth) BETWEEN 1 AND 256
        AND cardinality(escopos_oauth) BETWEEN 1 AND 7
        AND array_position(ferramentas_oauth,NULL) IS NULL
        AND array_position(escopos_oauth,NULL) IS NULL
    )
);
ALTER TABLE mcp_conexao ADD CONSTRAINT mcp_conexao_ferramentas_validas CHECK (
    (ferramentas_oauth IS NULL AND escopos_oauth IS NULL) OR (
        ferramentas_oauth IS NOT NULL AND escopos_oauth IS NOT NULL
        AND cardinality(ferramentas_oauth) BETWEEN 1 AND 256
        AND cardinality(escopos_oauth) BETWEEN 1 AND 7
        AND array_position(ferramentas_oauth,NULL) IS NULL
        AND array_position(escopos_oauth,NULL) IS NULL
    )
);
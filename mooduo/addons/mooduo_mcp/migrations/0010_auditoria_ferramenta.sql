-- Auditoria: qual ferramenta foi chamada e quanto tempo levou. Só nomes de ferramentas
-- conhecidas são gravados; nunca argumentos, respostas, IP ou credenciais.
ALTER TABLE mcp_requisicao ADD COLUMN ferramenta text CHECK (ferramenta IS NULL OR length(ferramenta) BETWEEN 1 AND 80);
ALTER TABLE mcp_requisicao ADD COLUMN duracao_ms integer CHECK (duracao_ms IS NULL OR duracao_ms >= 0);

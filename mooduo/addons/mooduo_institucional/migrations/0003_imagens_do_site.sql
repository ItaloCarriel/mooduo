-- mooduo_institucional 0.3.0: imagens do site (prints e fotos das páginas). Só cria tabela nova.
-- Reverso em migrations_reverso/0003_reverso.sql.
--
-- O que o banco garante (o serviço dá a mensagem amigável antes):
--   * só PNG, JPEG e WebP, até 2 MB, com o tamanho igual ao do conteúdo;
--   * imagem não é apagada pelo sistema: se sair de uso, fica guardada (sem DELETE no fluxo normal).

CREATE TABLE inst_imagem (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  nome            text NOT NULL CHECK (char_length(nome) BETWEEN 1 AND 120),
  tipo            text NOT NULL CHECK (tipo IN ('image/png', 'image/jpeg', 'image/webp')),
  tamanho         integer NOT NULL CHECK (tamanho BETWEEN 1 AND 2097152),
  conteudo        bytea NOT NULL CHECK (octet_length(conteudo) = tamanho),
  criado_em       timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE inst_imagem ENABLE ROW LEVEL SECURITY;
ALTER TABLE inst_imagem FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS inst_imagem_company ON inst_imagem;
CREATE POLICY inst_imagem_company ON inst_imagem
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

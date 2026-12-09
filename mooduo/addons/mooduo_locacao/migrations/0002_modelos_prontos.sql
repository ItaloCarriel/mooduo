-- mooduo_locacao 0.1.0 (modelos prontos): código de ligação das seções, cláusulas e modelos que vêm com o módulo, para a
-- garantia criar cada um uma vez por empresa. Só acrescenta colunas nulas e índices parciais: nenhum dado existente muda.
-- Reverso em migrations_reverso/0002_reverso.sql.

ALTER TABLE loc_secao ADD COLUMN codigo text;
ALTER TABLE loc_clausula ADD COLUMN codigo text;
ALTER TABLE loc_modelo ADD COLUMN codigo text;

CREATE UNIQUE INDEX loc_secao_codigo ON loc_secao (company_id, codigo) WHERE codigo IS NOT NULL;
CREATE UNIQUE INDEX loc_clausula_codigo ON loc_clausula (company_id, codigo) WHERE codigo IS NOT NULL;
CREATE UNIQUE INDEX loc_modelo_codigo ON loc_modelo (company_id, codigo) WHERE codigo IS NOT NULL;

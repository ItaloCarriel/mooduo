-- Competência da escrituração: a data do documento, lida do XML. Não é a data em que o registro foi criado.
ALTER TABLE fiscal_emitido ADD COLUMN IF NOT EXISTS data_documento date;
CREATE INDEX IF NOT EXISTS fiscal_emitido_competencia ON fiscal_emitido (company_id, data_documento);

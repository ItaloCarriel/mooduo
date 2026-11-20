-- O tema é opcional: formulário que não manda o campo (ou NULL) vale como "system" (segue o aparelho).
ALTER TABLE core_user ALTER COLUMN tema DROP NOT NULL;

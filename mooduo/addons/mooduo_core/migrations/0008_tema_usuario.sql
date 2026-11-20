-- Tema (aparência) escolhido no cadastro do usuário: system (segue o aparelho), light ou dark.
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS tema text NOT NULL DEFAULT 'system';

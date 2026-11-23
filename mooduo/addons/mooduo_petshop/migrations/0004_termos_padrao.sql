-- Termos padrão do sistema: marca os modelos que o Mooduo cria (a empresa pode usar, ajustar ou desativar).
ALTER TABLE petshop_termo ADD COLUMN IF NOT EXISTS padrao boolean NOT NULL DEFAULT false;

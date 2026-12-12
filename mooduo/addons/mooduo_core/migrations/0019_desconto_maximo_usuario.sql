-- Limite de desconto por usuário: maior desconto (%) que ele pode conceder.
-- Vazio (NULL) = sem limite; administrador não tem limite.
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS desconto_maximo_percentual numeric(8,4);

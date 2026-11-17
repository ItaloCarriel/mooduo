-- mooduo_core 0.2.0 — perfil de administrador (pode alterar as Configurações)
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false;
-- Bancos já existentes: o usuário 'admin' da demonstração vira administrador.
UPDATE core_user SET is_admin = true WHERE login = 'admin';

-- Desenvolvedor é uma permissão do usuário (vê Técnico, Studio, logs e a baratinha).
-- O modo desenvolvedor é a preferência dele: ligado, a baratinha volta em todo login.
-- O administrador da demonstração já nasce desenvolvedor, com o modo ligado.

ALTER TABLE core_user ADD COLUMN IF NOT EXISTS is_developer boolean NOT NULL DEFAULT false;
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS developer_mode boolean NOT NULL DEFAULT false;

UPDATE core_user
   SET is_developer = true,
       developer_mode = true
 WHERE is_admin
   AND NOT is_developer;

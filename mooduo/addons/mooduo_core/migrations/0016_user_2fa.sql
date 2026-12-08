-- 2FA por TOTP (RFC 6238), opcional por usuário. O segredo fica cifrado (chave derivada de MOODUO_SECRET_KEY).
-- Os códigos de recuperação são de uso único e ficam só como hash (nunca em claro).
CREATE TABLE IF NOT EXISTS core_user_2fa (
  user_id        uuid PRIMARY KEY REFERENCES core_user(id) ON DELETE CASCADE,
  segredo_cifrado text NOT NULL,
  ativo          boolean NOT NULL DEFAULT false,      -- false = gerado, ainda não confirmado com um código
  ultimo_passo   bigint NOT NULL DEFAULT 0,           -- último intervalo de 30 s aceito: um código não vale duas vezes
  criado_em      timestamptz NOT NULL DEFAULT now(),
  confirmado_em  timestamptz
);

CREATE TABLE IF NOT EXISTS core_user_2fa_recuperacao (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
  codigo_hash text NOT NULL,
  usado_em    timestamptz,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, codigo_hash)
);
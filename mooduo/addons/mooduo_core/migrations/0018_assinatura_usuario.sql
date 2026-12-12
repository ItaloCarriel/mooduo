-- Assinatura do usuário (como a do Odoo): HTML simples, usada nos e-mails pela variável {{ assinatura }}.
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS assinatura text;

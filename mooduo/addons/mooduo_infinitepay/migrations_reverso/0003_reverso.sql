ALTER TABLE infinitepay_cobranca DROP COLUMN IF EXISTS url_base;
ALTER TABLE infinitepay_config DROP COLUMN IF EXISTS url_base;
ALTER TABLE infinitepay_config DROP COLUMN IF EXISTS ambiente;
DELETE FROM mooduo_migration WHERE module = 'mooduo_infinitepay' AND filename = '0003_ambiente.sql';

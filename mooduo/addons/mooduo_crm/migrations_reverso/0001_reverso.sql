-- Reverso da 0001_crm.sql. Rodar só à mão, numa cópia primeiro. Apaga os leads e os consentimentos registrados:
-- não há como recuperar depois. O consentimento é a prova do aceite do titular (LGPD): exporte antes de rodar em base
-- com lead real.
DROP TRIGGER IF EXISTS crm_consentimento_trava ON crm_lead_consentimento;
DROP FUNCTION IF EXISTS crm_consentimento_trava();
DROP TRIGGER IF EXISTS crm_lead_trava ON crm_lead;
DROP FUNCTION IF EXISTS crm_lead_trava();

DROP TABLE IF EXISTS crm_lead_consentimento;
DROP TABLE IF EXISTS crm_lead;

DELETE FROM mooduo_migration WHERE module = 'mooduo_crm' AND filename = '0001_crm.sql';

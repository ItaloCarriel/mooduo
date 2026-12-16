-- Reverso de 0001_institucional.sql. Não apaga lead nem plano.
-- O GRANT do papel mooduo_site, se tiver sido feito à mão, fica: REVOKE INSERT ON
-- crm_lead, crm_lead_consentimento FROM mooduo_site;

DROP TRIGGER IF EXISTS inst_publicacao_trava ON inst_publicacao;
DROP FUNCTION IF EXISTS inst_publicacao_trava();
DROP TRIGGER IF EXISTS inst_documento_trava ON inst_documento;
DROP FUNCTION IF EXISTS inst_documento_trava();

DROP TABLE IF EXISTS inst_publicacao;
DROP TABLE IF EXISTS inst_rodape_link;
DROP TABLE IF EXISTS inst_rodape;
DROP TABLE IF EXISTS inst_documento;
DROP TABLE IF EXISTS inst_ramo;
DROP TABLE IF EXISTS inst_dados;

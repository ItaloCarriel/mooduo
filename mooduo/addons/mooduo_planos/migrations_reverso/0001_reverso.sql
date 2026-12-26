-- Reverso da 0001_planos.sql. Rodar só à mão, numa cópia primeiro. Apaga os planos, as versões e tudo o que elas
-- levam (preços, limites, módulos, ids nos gateways): não há como recuperar depois. Antes de rodar em base com plano
-- publicado, exporte o catálogo: plano publicado é dado comercial e fiscal (a regra é arquivar, não apagar).
DROP TRIGGER IF EXISTS pln_gateway_empresa ON pln_gateway;
DROP FUNCTION IF EXISTS pln_gateway_empresa();
DROP TRIGGER IF EXISTS pln_item_trava ON pln_item;
DROP TRIGGER IF EXISTS pln_limite_trava ON pln_limite;
DROP TRIGGER IF EXISTS pln_preco_trava ON pln_preco;
DROP FUNCTION IF EXISTS pln_filho_trava();
DROP TRIGGER IF EXISTS pln_versao_vigencia ON pln_versao;
DROP FUNCTION IF EXISTS pln_versao_vigencia();
DROP TRIGGER IF EXISTS pln_versao_trava ON pln_versao;
DROP FUNCTION IF EXISTS pln_versao_trava();
DROP TRIGGER IF EXISTS pln_plano_trava ON pln_plano;
DROP FUNCTION IF EXISTS pln_plano_trava();

DROP TABLE IF EXISTS pln_gateway;
DROP TABLE IF EXISTS pln_item;
DROP TABLE IF EXISTS pln_limite;
DROP TABLE IF EXISTS pln_preco;
ALTER TABLE IF EXISTS pln_plano DROP CONSTRAINT IF EXISTS pln_plano_versao_vigente_fk;
DROP TABLE IF EXISTS pln_versao;
DROP TABLE IF EXISTS pln_plano;

DELETE FROM mooduo_migration WHERE module = 'mooduo_planos' AND filename = '0001_planos.sql';

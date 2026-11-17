-- A alíquota de ICMS aceita percentual ou sigla (FF, II, NN): vira texto no produto e no grupo.
ALTER TABLE core_produto ALTER COLUMN icms_aliquota TYPE text USING replace(trim_scale(icms_aliquota)::text, '.', ',');
ALTER TABLE fiscal_grupo_tributacao ALTER COLUMN icms_aliquota TYPE text USING replace(trim_scale(icms_aliquota)::text, '.', ',');

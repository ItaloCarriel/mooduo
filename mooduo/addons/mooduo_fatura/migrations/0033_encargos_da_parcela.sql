-- Juros e multa por atraso próprios da parcela (título). Vazio: vale a configuração da empresa
-- (Configurações › Financeiro › Juros e multa por atraso). Só acrescenta.
ALTER TABLE fin_parcela ADD COLUMN IF NOT EXISTS multa_pct numeric(5, 2);
ALTER TABLE fin_parcela ADD COLUMN IF NOT EXISTS juros_mes_pct numeric(5, 2);

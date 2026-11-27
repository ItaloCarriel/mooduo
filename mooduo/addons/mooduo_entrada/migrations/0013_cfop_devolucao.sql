-- Padronização de CFOP: a mesma tabela (entrada_cfop_regra) passa a ter o CFOP de devolução
-- de venda e o de devolução de compra, além do de entrada. Semente revisável na tela.
-- Número 0013: a 0012 (vencimento da compra manual) é da Fase 4; a WIP do Claude em entrada para em 0012.

ALTER TABLE entrada_cfop_regra
  ADD COLUMN IF NOT EXISTS cfop_devolucao_venda text,
  ADD COLUMN IF NOT EXISTS cfop_devolucao_compra text,
  ADD COLUMN IF NOT EXISTS cfop_devolucao_venda_id uuid REFERENCES entrada_cfop(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS cfop_devolucao_compra_id uuid REFERENCES entrada_cfop(id) ON DELETE SET NULL;

ALTER TABLE entrada_cfop_regra DROP CONSTRAINT IF EXISTS entrada_cfop_regra_dev_venda_ck;
ALTER TABLE entrada_cfop_regra DROP CONSTRAINT IF EXISTS entrada_cfop_regra_dev_compra_ck;
ALTER TABLE entrada_cfop_regra
  ADD CONSTRAINT entrada_cfop_regra_dev_venda_ck
    CHECK (cfop_devolucao_venda IS NULL OR cfop_devolucao_venda ~ '^[0-9]{4}$'),
  ADD CONSTRAINT entrada_cfop_regra_dev_compra_ck
    CHECK (cfop_devolucao_compra IS NULL OR cfop_devolucao_compra ~ '^[0-9]{4}$');

SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

-- atualiza as regras já cadastradas (5102→1102 etc.) e insere as que faltam
CREATE TEMP TABLE _cfop_padrao (
  cfop_saida text, cfop_entrada text, cfop_devolucao_venda text, cfop_devolucao_compra text, nome text
) ON COMMIT DROP;
INSERT INTO _cfop_padrao VALUES
  ('5101', '1101', '1201', '5201', 'Compra para industrialização'),
  ('6101', '2101', '2201', '6201', 'Compra para industrialização (interestadual)'),
  ('5102', '1102', '1202', '5202', 'Compra para comercialização'),
  ('6102', '2102', '2202', '6202', 'Compra para comercialização (interestadual)'),
  ('5103', '1103', '1203', '5203', 'Compra de bem para o ativo imobilizado'),
  ('6103', '2103', '2203', '6203', 'Compra de bem para o ativo imobilizado (interestadual)'),
  ('5104', '1104', '1204', '5204', 'Compra para uso ou consumo'),
  ('6104', '2104', '2204', '6204', 'Compra para uso ou consumo (interestadual)'),
  ('5105', '1105', '1205', '5205', 'Compra de bem já recebido em consignação'),
  ('6105', '2105', '2205', '6205', 'Compra de bem já recebido em consignação (interestadual)'),
  ('5106', '1106', '1206', '5206', 'Compra de bem recebido em demonstração'),
  ('6106', '2106', '2206', '6206', 'Compra de bem recebido em demonstração (interestadual)'),
  ('5109', '1109', '1209', '5209', 'Compra de vasilhame ou sacaria'),
  ('6109', '2109', '2209', '6209', 'Compra de vasilhame ou sacaria (interestadual)'),
  ('5111', '1111', '1211', '5211', 'Compra de mercadoria recebida em consignação industrial'),
  ('6111', '2111', '2211', '6211', 'Compra de mercadoria recebida em consignação industrial (interestadual)'),
  ('5113', '1113', '1213', '5213', 'Compra de mercadoria recebida em consignação mercantil'),
  ('6113', '2113', '2213', '6213', 'Compra de mercadoria recebida em consignação mercantil (interestadual)'),
  ('5116', '1116', '1216', '5216', 'Compra para industrialização originada de encomenda'),
  ('6116', '2116', '2216', '6216', 'Compra para industrialização originada de encomenda (interestadual)'),
  ('5117', '1117', '1217', '5217', 'Compra para comercialização originada de encomenda'),
  ('6117', '2117', '2217', '6217', 'Compra para comercialização originada de encomenda (interestadual)'),
  ('5118', '1118', '1218', '5218', 'Compra em venda à ordem'),
  ('6118', '2118', '2218', '6218', 'Compra em venda à ordem (interestadual)'),
  ('5120', '1120', '1220', '5220', 'Compra em venda à ordem já recebida'),
  ('6120', '2120', '2220', '6220', 'Compra em venda à ordem já recebida (interestadual)'),
  ('5122', '1122', '1222', '5222', 'Compra remetida a industrializador'),
  ('6122', '2122', '2222', '6222', 'Compra remetida a industrializador (interestadual)'),
  ('5124', '1124', '1224', '5224', 'Industrialização efetuada por outra empresa'),
  ('6124', '2124', '2224', '6224', 'Industrialização efetuada por outra empresa (interestadual)'),
  ('5125', '1125', '1225', '5225', 'Industrialização sem transitar pelo adquirente'),
  ('6125', '2125', '2225', '6225', 'Industrialização sem transitar pelo adquirente (interestadual)'),
  ('5151', '1151', '1251', '5251', 'Transferência para industrialização'),
  ('6151', '2151', '2251', '6251', 'Transferência para industrialização (interestadual)'),
  ('5152', '1152', '1252', '5252', 'Transferência para comercialização'),
  ('6152', '2152', '2252', '6252', 'Transferência para comercialização (interestadual)'),
  ('5401', '1401', '1411', '5411', 'Compra com substituição tributária (indústria)'),
  ('6401', '2401', '2411', '6401', 'Compra com substituição tributária (indústria) (interestadual)'),
  ('5402', '1403', '1411', '5411', 'Compra com substituição tributária'),
  ('6402', '2403', '2402', '6403', 'Compra com substituição tributária (interestadual)'),
  ('5403', '1403', '1411', '5411', 'Compra com substituição tributária'),
  ('6403', '2403', '2411', '6403', 'Compra com substituição tributária (interestadual)'),
  ('5405', '1403', '1411', '5411', 'Mercadoria com ST já retida'),
  ('6405', '2403', '2405', '6403', 'Mercadoria com ST já retida (interestadual)'),
  ('5410', '1410', '1410', '5410', 'Devolução com ST recebida'),
  ('6410', '2410', '2410', '6410', 'Devolução com ST recebida (interestadual)'),
  ('5411', '1411', '1411', '5411', 'Devolução com ST recebida (comercialização)'),
  ('6411', '2411', '2411', '6411', 'Devolução com ST recebida (comercialização) (interestadual)'),
  ('5551', '1551', '1551', '5551', 'Compra de bem do ativo imobilizado'),
  ('6551', '2551', '2551', '6551', 'Compra de bem do ativo imobilizado (interestadual)'),
  ('5552', '1552', '1552', '5552', 'Transferência de bem do ativo imobilizado'),
  ('6552', '2552', '2552', '6552', 'Transferência de bem do ativo imobilizado (interestadual)'),
  ('5553', '1553', '1553', '5553', 'Devolução de venda de bem do ativo'),
  ('6553', '2553', '2553', '6553', 'Devolução de venda de bem do ativo (interestadual)'),
  ('5554', '1554', '1554', '5554', 'Retorno de bem do ativo remetido para uso fora'),
  ('6554', '2554', '2554', '6554', 'Retorno de bem do ativo remetido para uso fora (interestadual)'),
  ('5556', '1556', '1556', '5556', 'Retorno de bem do ativo remetido para industrialização'),
  ('6556', '2556', '2556', '6556', 'Retorno de bem do ativo remetido para industrialização (interestadual)'),
  ('5651', '1651', '1651', '5651', 'Compra de combustível ou lubrificante'),
  ('6651', '2651', '2651', '6651', 'Compra de combustível ou lubrificante (interestadual)'),
  ('5652', '1652', '1652', '5652', 'Transferência de combustível ou lubrificante'),
  ('6652', '2652', '2652', '6652', 'Transferência de combustível ou lubrificante (interestadual)'),
  ('5653', '1653', '1653', '5653', 'Devolução de combustível ou lubrificante'),
  ('6653', '2653', '2653', '6653', 'Devolução de combustível ou lubrificante (interestadual)'),
  ('5654', '1654', '1654', '5654', 'Retorno de combustível ou lubrificante'),
  ('6654', '2654', '2654', '6654', 'Retorno de combustível ou lubrificante (interestadual)'),
  ('5655', '1655', '1655', '5655', 'Retorno simbólico de combustível'),
  ('6655', '2655', '2655', '6655', 'Retorno simbólico de combustível (interestadual)'),
  ('5656', '1656', '1656', '5656', 'Combustível ou lubrificante recebido para armazenagem'),
  ('6656', '2656', '2656', '6656', 'Combustível ou lubrificante recebido para armazenagem (interestadual)'),
  ('5901', '1901', '1901', '5901', 'Remessa para industrialização por encomenda'),
  ('6901', '2901', '2901', '6901', 'Remessa para industrialização por encomenda (interestadual)'),
  ('5902', '1902', '1902', '5902', 'Retorno de mercadoria remetida para industrialização'),
  ('6902', '2902', '2902', '6902', 'Retorno de mercadoria remetida para industrialização (interestadual)'),
  ('5903', '1903', '1903', '5903', 'Retorno de mercadoria remetida para conserto'),
  ('6903', '2903', '2903', '6903', 'Retorno de mercadoria remetida para conserto (interestadual)'),
  ('5904', '1904', '1904', '5904', 'Retorno de remessa para demonstração'),
  ('6904', '2904', '2904', '6904', 'Retorno de remessa para demonstração (interestadual)'),
  ('5905', '1905', '1905', '5905', 'Retorno de mercadoria remetida para depósito'),
  ('6905', '2905', '2905', '6905', 'Retorno de mercadoria remetida para depósito (interestadual)'),
  ('5906', '1906', '1906', '5906', 'Retorno de mercadoria remetida para depósito fechado'),
  ('6906', '2906', '2906', '6906', 'Retorno de mercadoria remetida para depósito fechado (interestadual)'),
  ('5907', '1907', '1907', '5907', 'Retorno simbólico de mercadoria depositada'),
  ('6907', '2907', '2907', '6907', 'Retorno simbólico de mercadoria depositada (interestadual)'),
  ('5908', '1908', '1908', '5908', 'Remessa de bem por conta de contrato de comodato'),
  ('6908', '2908', '2908', '6908', 'Remessa de bem por conta de contrato de comodato (interestadual)'),
  ('5909', '1909', '1909', '5909', 'Retorno de bem recebido em comodato'),
  ('6909', '2909', '2909', '6909', 'Retorno de bem recebido em comodato (interestadual)'),
  ('5910', '1910', '1949', '5910', 'Bonificação, doação ou brinde'),
  ('6910', '2910', '2949', '6910', 'Bonificação, doação ou brinde (interestadual)'),
  ('5911', '1911', '1949', '5911', 'Amostra grátis'),
  ('6911', '2911', '2949', '6911', 'Amostra grátis (interestadual)'),
  ('5912', '1912', '1912', '5912', 'Remessa de mercadoria ou bem para demonstração'),
  ('6912', '2912', '2912', '6912', 'Remessa de mercadoria ou bem para demonstração (interestadual)'),
  ('5913', '1913', '1913', '5913', 'Retorno de mercadoria ou bem recebido para demonstração'),
  ('6913', '2913', '2913', '6913', 'Retorno de mercadoria ou bem recebido para demonstração (interestadual)'),
  ('5914', '1914', '1914', '5914', 'Remessa de mercadoria ou bem para exposição ou feira'),
  ('6914', '2914', '2914', '6914', 'Remessa de mercadoria ou bem para exposição ou feira (interestadual)'),
  ('5915', '1915', '1915', '5915', 'Remessa de mercadoria ou bem para conserto ou reparo'),
  ('6915', '2915', '2915', '6915', 'Remessa de mercadoria ou bem para conserto ou reparo (interestadual)'),
  ('5916', '1916', '1916', '5916', 'Retorno de mercadoria ou bem remetido para conserto'),
  ('6916', '2916', '2916', '6916', 'Retorno de mercadoria ou bem remetido para conserto (interestadual)'),
  ('5917', '1917', '1917', '5917', 'Remessa de mercadoria em consignação mercantil ou industrial'),
  ('6917', '2917', '2917', '6917', 'Remessa de mercadoria em consignação mercantil ou industrial (interestadual)'),
  ('5920', '1920', '1920', '5920', 'Retorno de vasilhame ou sacaria'),
  ('6920', '2920', '2920', '6920', 'Retorno de vasilhame ou sacaria (interestadual)'),
  ('5922', '1922', '1922', '5922', 'Lançamento efetuado a título de simples faturamento'),
  ('6922', '2922', '2922', '6922', 'Lançamento efetuado a título de simples faturamento (interestadual)'),
  ('5923', '1923', '1923', '5923', 'Remessa de vasilhame ou sacaria'),
  ('6923', '2923', '2923', '6923', 'Remessa de vasilhame ou sacaria (interestadual)'),
  ('5924', '1924', '1924', '5924', 'Remessa para industrialização por conta e ordem'),
  ('6924', '2924', '2924', '6924', 'Remessa para industrialização por conta e ordem (interestadual)'),
  ('5925', '1925', '1925', '5925', 'Retorno de mercadoria remetida para industrialização por conta e ordem'),
  ('6925', '2925', '2925', '6925', 'Retorno de mercadoria remetida para industrialização por conta e ordem (interestadual)'),
  ('5933', '1933', '1933', '5933', 'Prestação de serviço tributado pelo ISS'),
  ('6933', '2933', '2933', '6933', 'Prestação de serviço tributado pelo ISS (interestadual)'),
  ('5949', '1949', '1949', '5949', 'Outra saída não especificada'),
  ('6949', '2949', '2949', '6949', 'Outra saída não especificada (interestadual)'),
  ('6404', '2403', '2411', '6411', 'Mercadoria interestadual com ST já retida');

UPDATE entrada_cfop_regra r
   SET cfop_devolucao_venda  = COALESCE(r.cfop_devolucao_venda,  p.cfop_devolucao_venda),
       cfop_devolucao_compra = COALESCE(r.cfop_devolucao_compra, p.cfop_devolucao_compra),
       nome = COALESCE(r.nome, p.nome)
  FROM _cfop_padrao p
 WHERE r.company_id IS NULL AND r.cfop_saida = p.cfop_saida AND r.ativo;

INSERT INTO entrada_cfop_regra (id, cfop_saida, cfop_entrada, cfop_devolucao_venda, cfop_devolucao_compra, nome)
SELECT gen_random_uuid(), p.cfop_saida, p.cfop_entrada, p.cfop_devolucao_venda, p.cfop_devolucao_compra, p.nome
  FROM _cfop_padrao p
 WHERE NOT EXISTS (
   SELECT 1 FROM entrada_cfop_regra r
    WHERE r.company_id IS NULL AND r.cfop_saida = p.cfop_saida AND r.ativo);

-- liga os códigos à tabela vigente de CFOP, quando o código existe
UPDATE entrada_cfop_regra r
   SET cfop_devolucao_venda_id = c.id
  FROM entrada_cfop c
 WHERE r.cfop_devolucao_venda IS NOT NULL
   AND c.codigo = r.cfop_devolucao_venda AND c.company_id IS NULL AND c.ativo
   AND r.cfop_devolucao_venda_id IS NULL;

UPDATE entrada_cfop_regra r
   SET cfop_devolucao_compra_id = c.id
  FROM entrada_cfop c
 WHERE r.cfop_devolucao_compra IS NOT NULL
   AND c.codigo = r.cfop_devolucao_compra AND c.company_id IS NULL AND c.ativo
   AND r.cfop_devolucao_compra_id IS NULL;

-- ST interestadual: 64xx devolve com 2411 (não 24xx da troca simples)
UPDATE entrada_cfop_regra
   SET cfop_devolucao_venda = '2411'
 WHERE company_id IS NULL AND ativo AND cfop_saida IN ('6401','6402','6403','6404','6405')
   AND (cfop_devolucao_venda IS NULL OR cfop_devolucao_venda NOT LIKE '2411');
UPDATE entrada_cfop_regra
   SET cfop_devolucao_compra = '6411'
 WHERE company_id IS NULL AND ativo AND cfop_entrada IN ('2401','2403','2404')
   AND (cfop_devolucao_compra IS NULL OR cfop_devolucao_compra NOT LIKE '6411');

UPDATE entrada_cfop_regra SET cfop_devolucao_venda = '1949'
 WHERE company_id IS NULL AND ativo AND cfop_saida IN ('5910','5911','5949');
UPDATE entrada_cfop_regra SET cfop_devolucao_venda = '2949'
 WHERE company_id IS NULL AND ativo AND cfop_saida IN ('6910','6911','6949');
UPDATE entrada_cfop_regra SET cfop_entrada = '1910'
 WHERE company_id IS NULL AND ativo AND cfop_saida = '5910' AND cfop_entrada IS DISTINCT FROM '1910';

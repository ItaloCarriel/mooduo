-- Reverso da 0010_fila_nfce.sql. Rodar só à mão, numa cópia primeiro. As NFC-e continuam em fiscal_emitido
-- (situacao 'contingencia'); só a fila e o estado do cancelamento pedido se perdem.
DROP TABLE IF EXISTS fiscal_fila_nfce;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fiscal_br' AND filename = '0010_fila_nfce.sql';

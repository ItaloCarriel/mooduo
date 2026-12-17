-- Reverso da 0002_ajuste_empresa_com_cadeado.sql. Não tira o cadeado de nada: a 0002 não guardou quais ajustes da
-- empresa estavam sem cadeado, e o servidor exige cadeado nesses ajustes. Só esquece que a 0002 rodou.
DELETE FROM mooduo_migration WHERE module = 'mooduo_3d' AND filename = '0002_ajuste_empresa_com_cadeado.sql';

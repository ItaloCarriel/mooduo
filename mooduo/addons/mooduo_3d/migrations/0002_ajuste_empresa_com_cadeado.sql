-- A21 do #364 (parecer E3 e D22): ajuste salvo da empresa ("Para a empresa" ou "Padrão da empresa", usuario_id nulo)
-- sempre tem cadeado. O servidor passou a forçar isso ao salvar; esta migração acerta os que já estavam gravados sem
-- cadeado. Os ajustes "meu" (usuario_id preenchido) ficam como estão, com ou sem cadeado. Não muda mais nada.
UPDATE m3d_preset SET bloqueado = true WHERE usuario_id IS NULL AND NOT bloqueado;

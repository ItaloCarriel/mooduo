-- mooduo_service — solução aplicada na OS (SM-55, etapa 1 do plano de refrigeração).
--
-- Coluna genérica do Serviços (assistência, oficina, refrigeração…), não do vertical. Aditiva e idempotente:
-- nenhuma coluna é renomeada nem apagada, e OS antigas ficam com a solução vazia.
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS solucao text;

-- mooduo_mensagens 0008 (chat do portal): marca de usuário do portal (cliente externo) no core_user.
-- Quem tem portal = true entra só no chat: fala com os usuários internos por mensagem direta, não vê canais
-- nem o restante do sistema (a cerca fica em orm/acesso.py, web/guarda_modulos.py e canais.py).
-- Só acréscimo: usuários existentes continuam internos (false).
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS portal boolean NOT NULL DEFAULT false;

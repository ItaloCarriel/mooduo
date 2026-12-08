-- Computador do PDV passa a poder ser arquivado: sai da lista, o cadastro continua salvo.
-- Nenhuma linha existente muda: todos continuam ativos (quem quiser limpa os pendentes pela tela).
ALTER TABLE pos_terminal ADD COLUMN IF NOT EXISTS ativo boolean NOT NULL DEFAULT true;

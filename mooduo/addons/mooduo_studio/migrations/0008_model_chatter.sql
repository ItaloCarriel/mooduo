-- Opções do modelo na ficha (Studio › Modelos): thread de mensagens (chatter), atividades, e-mail e lista de bloqueio.
-- Só os modelos criados no Studio têm estas colunas ligadas; o chatter em si fica em msg_modelo (mooduo_mensagens).
ALTER TABLE studio_model
  ADD COLUMN chatter boolean NOT NULL DEFAULT false,
  ADD COLUMN atividades boolean NOT NULL DEFAULT false,
  ADD COLUMN email boolean NOT NULL DEFAULT false,
  ADD COLUMN lista_bloqueio_email boolean NOT NULL DEFAULT false;

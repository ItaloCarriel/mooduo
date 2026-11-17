-- mooduo_studio 0.3.0 — edição direta de visões de arquivo.
-- A visão do módulo continua no arquivo; a versão editada fica aqui e vale no lugar dela (o "Restaurar original"
-- apaga a linha). Assim atualizar o módulo não perde a edição, e dá para voltar ao original.
CREATE TABLE studio_view_override (
  xml_id     text PRIMARY KEY,
  arch       text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid
);

-- Faturamento automático ao concluir, NFS-e pela OS e envio automático das mensagens ao cliente.

ALTER TABLE svc_tipo
  ADD COLUMN fatura_automatica      boolean NOT NULL DEFAULT false,
  ADD COLUMN emite_nfse_automatica  boolean NOT NULL DEFAULT false;

ALTER TABLE svc_situacao
  ADD COLUMN ao_concluir boolean NOT NULL DEFAULT false;

ALTER TABLE svc_notificacao
  ADD COLUMN tentativas integer NOT NULL DEFAULT 0,
  ADD COLUMN erro       text;

-- Situações prontas dos presets que já existiam: marcam "Ao concluir" e ganham a mensagem ao cliente do preset.
UPDATE svc_situacao SET ao_concluir = true
 WHERE codigo IN ('oficina_pronta', 'assistencia_pronta', 'petshop_pronto');

UPDATE svc_situacao SET notifica_cliente = true,
       mensagem = 'Olá {cliente}, o seu veículo (OS {os}) está pronto para retirada. {empresa}'
 WHERE codigo = 'oficina_pronta' AND mensagem IS NULL AND NOT notifica_cliente;
UPDATE svc_situacao SET notifica_cliente = true,
       mensagem = 'Olá {cliente}, o seu aparelho (OS {os}) está pronto para retirada. {empresa}'
 WHERE codigo = 'assistencia_pronta' AND mensagem IS NULL AND NOT notifica_cliente;
UPDATE svc_situacao SET notifica_cliente = true,
       mensagem = 'Olá {cliente}, o {ativo} já está pronto para buscar! {empresa}'
 WHERE codigo = 'petshop_pronto' AND mensagem IS NULL AND NOT notifica_cliente;
UPDATE svc_situacao SET notifica_cliente = true,
       mensagem = 'Olá {cliente}, recebemos o {ativo}. Avisaremos quando ficar pronto. {empresa}'
 WHERE codigo = 'petshop_chegou' AND mensagem IS NULL AND NOT notifica_cliente;

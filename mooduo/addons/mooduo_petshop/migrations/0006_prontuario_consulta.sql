-- Prontuário da consulta: queixa, exame, diagnóstico, prescrição, peso, temperatura e retorno (na OS do pet).
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS queixa text;
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS exame_clinico text;
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS diagnostico text;
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS prescricao text;
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS peso_consulta numeric(7,3);
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS temperatura numeric(4,1);
ALTER TABLE svc_ordem ADD COLUMN IF NOT EXISTS retorno_em date;

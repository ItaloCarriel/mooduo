-- mooduo_oficina — a oficina sai do Serviços e vira um app de ramo (como salão, barbearia e pet shop).
--
-- Nenhuma tabela nem coluna é criada, renomeada ou apagada: svc_veiculo, svc_veiculo_km, svc_veiculo_fabricante,
-- svc_veiculo_marca, svc_veiculo_modelo e as colunas veiculo_id, quilometragem, selo e inmetro de svc_ordem continuam
-- onde estavam (criadas pelas migrações 0002/0003 do mooduo_service). Só o código passou a ser deste módulo.
-- Idempotente: pode rodar de novo sem erro.

-- 1) Personalizações do Studio nas telas de veículo seguem as telas (os ids passaram de mooduo_service.* para mooduo_oficina.*)
DO $$
DECLARE par text[];
BEGIN
  FOREACH par SLICE 1 IN ARRAY ARRAY[
    ARRAY['mooduo_service.veiculo_form', 'mooduo_oficina.veiculo_form'],
    ARRAY['mooduo_service.veiculo_list', 'mooduo_oficina.veiculo_list'],
    ARRAY['mooduo_service.veiculo_search', 'mooduo_oficina.veiculo_search'],
    ARRAY['mooduo_service.vfab_list', 'mooduo_oficina.vfab_list'],
    ARRAY['mooduo_service.vfab_form', 'mooduo_oficina.vfab_form'],
    ARRAY['mooduo_service.vfab_search', 'mooduo_oficina.vfab_search'],
    ARRAY['mooduo_service.vmarca_list', 'mooduo_oficina.vmarca_list'],
    ARRAY['mooduo_service.vmarca_form', 'mooduo_oficina.vmarca_form'],
    ARRAY['mooduo_service.vmarca_search', 'mooduo_oficina.vmarca_search'],
    ARRAY['mooduo_service.vmodelo_list', 'mooduo_oficina.vmodelo_list'],
    ARRAY['mooduo_service.vmodelo_form', 'mooduo_oficina.vmodelo_form'],
    ARRAY['mooduo_service.vmodelo_search', 'mooduo_oficina.vmodelo_search']
  ]
  LOOP
    IF to_regclass('studio_view_override') IS NOT NULL THEN
      UPDATE studio_view_override SET xml_id = par[2]
       WHERE xml_id = par[1] AND NOT EXISTS (SELECT 1 FROM studio_view_override o WHERE o.xml_id = par[2]);
    END IF;
    IF to_regclass('studio_view') IS NOT NULL THEN
      UPDATE studio_view SET inherit_xml_id = par[2] WHERE inherit_xml_id = par[1];
    END IF;
  END LOOP;
END $$;

-- 2) Empresa que já usa a oficina (tem veículo ou OS de veículo) e já tem os módulos configurados: o app Oficina fica
--    ligado para ela, para nada sumir. Empresa ainda não configurada vê tudo que está instalado e não é tocada.
--    As tabelas têm RLS por empresa: a leitura abaixo libera todas as empresas só dentro desta transação.
DO $$
DECLARE antes text := current_setting('mooduo.allowed_company_ids', true);
BEGIN
  IF to_regclass('core_company_module') IS NULL OR to_regclass('svc_veiculo') IS NULL THEN
    RETURN;
  END IF;
  PERFORM set_config('mooduo.allowed_company_ids',
                     coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);
  INSERT INTO core_company_module (company_id, module, ativo, origem)
  SELECT c.id, 'mooduo_oficina', true, 'em_uso'
    FROM core_company c
   WHERE EXISTS (SELECT 1 FROM core_company_module m WHERE m.company_id = c.id)
     AND (EXISTS (SELECT 1 FROM svc_veiculo v WHERE v.company_id = c.id)
          OR EXISTS (SELECT 1 FROM svc_ordem o WHERE o.company_id = c.id
                       AND (o.veiculo_id IS NOT NULL OR o.atende = 'veiculo')))
  ON CONFLICT (company_id, module) DO UPDATE SET ativo = true, origem = 'em_uso', updated_at = now()
    WHERE core_company_module.ativo = false;
  PERFORM set_config('mooduo.allowed_company_ids', coalesce(antes, ''), true);
END $$;

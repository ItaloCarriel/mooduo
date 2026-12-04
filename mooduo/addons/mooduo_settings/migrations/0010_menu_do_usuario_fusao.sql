-- Menus personalizados depois da fusão dos apps (Estoque no Catálogo; Notas recebidas e Entrada de mercadoria em
-- Compras; Sincronização em Configurações): o menu desses apps agora é um submenu do app dono, e a tela
-- "Personalizar menus" grava as regras com a chave do dono. As regras antigas, gravadas com a chave do app de dentro,
-- deixaram de valer.
--
-- 1) O que ainda faz sentido passa para o dono: item escondido ou renomeado (a chave é o endereço, que não mudou).
--    Submenus ("grupo:…") do app de dentro não passam: dentro do dono eles não existem com o mesmo nome. A posição
--    vale como a ordem dentro do submenu; se a pessoa já tem regra no dono para o mesmo endereço, a dela fica.
INSERT INTO settings_menu_usuario (user_id, app_key, chave, rotulo, posicao, oculto)
SELECT m.user_id,
       CASE m.app_key WHEN 'dfe' THEN 'compras' WHEN 'entrada' THEN 'compras'
                      WHEN 'estoque' THEN 'catalogo' ELSE 'configuracoes' END,
       m.chave, m.rotulo, m.posicao, m.oculto
  FROM settings_menu_usuario m
 WHERE m.app_key IN ('dfe', 'entrada', 'estoque', 'sincronizacao')
   AND m.chave NOT LIKE 'grupo:%'
   AND (m.oculto OR m.rotulo IS NOT NULL)
ON CONFLICT (user_id, app_key, chave) DO NOTHING;

-- 2) As linhas órfãs saem (nenhum app com essas chaves tem mais menu próprio).
DELETE FROM settings_menu_usuario WHERE app_key IN ('dfe', 'entrada', 'estoque', 'sincronizacao');

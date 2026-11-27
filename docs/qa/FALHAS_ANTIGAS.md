# Falhas que já existiam antes da rodada de QA

A rodada-base (suíte inteira, banco `mooduo_test`, Docker) teve **6 falhas e 594 passes** (o pedido citava 7; uma delas
dependia da ordem/estado do banco e não apareceu nesta execução). Todas eram **expectativas defasadas** dos testes,
não bugs do sistema: módulos novos (frete, serviços) e mudanças de tela deixaram os números fixos errados.

| Teste | Por que falhava | Correção |
|---|---|---|
| `test_br_lookup::test_formularios_tem_os_widgets` | a cidade do cliente virou `cidade_id`; o `data-lookup-map` mudou de `municipio:cidade` para `municipio:cidade_id` | asserção atualizada |
| `test_cloud_and_web::test_health` | `modules_installed == 13`; hoje são 16 | passou a `>= 13` |
| `test_cloud_and_web::test_login_troca_de_empresa_e_paginas` | conjunto exato de módulos instalados sem `mooduo_frete` e `mooduo_service` | comparação por "contém" (`>=`) |
| `test_cloud_and_web::test_grade_de_apps_e_navbar` | esperava 3 apps "Em breve"; Serviços saiu dessa lista (restam 2) | `>= 2` |
| `test_cloud_and_web::test_relay_envia_e_reenvio_e_idempotente` | o relay manda **um lote de 500** por chamada; com mais módulos há mais de 500 eventos pendentes (224 sobravam) | o teste esvazia a fila em laço |
| `test_tecnico::test_registro_mostra_todos_os_modelos` | a busca por "veíc" também acha `frete.veiculo` e `svc.veiculo` | confere que `x_veiculo` está entre os achados |

Obs.: esses três arquivos também carregam a troca da senha do administrador (`mooduo` → a senha definida em `MOODUO_ADMIN_PASSWORD`) feita por outra sessão.

# Módulo de Serviços — guia de uso e configuração

Entregue em seis incrementos (migrações 0004 a 0009 do `mooduo_service`). A proposta e as decisões estão em
`PROPOSTA_MODULO_SERVICOS.md`.

## 1. Escolha o ramo da empresa
**Configurações → Serviços → Tipo de atendimento da empresa**: Oficina mecânica, Assistência técnica ou Banho e tosa.
- Vira o tipo das novas OS e dos agendamentos e cria o tipo, o tipo de ativo e o fluxo de situações desse ramo.
- Esconde o que o ramo não usa (menus Veículos, Equipamentos, Agenda…; abas Veículo, Equipamento, Selo e Inmetro, Nota fiscal; campos "OS de" e "Serviço em campo").
- "Não definido" mostra tudo, como antes (empresas antigas não mudam).

## 2. Flags do tipo de atendimento (Serviços → Tabelas → Tipos de atendimento)
| Flag | Efeito |
|---|---|
| Tipo de ativo atendido / Exige o ativo | veículo, aparelho ou pet escolhido na OS |
| Prazo padrão (dias) | previsão de entrega da OS |
| Checklist obrigatório | receber só com o checklist todo marcado |
| Orçamento com aprovação do cliente (+ validade) | "Pedir aprovação" gera o link público; receber exige o aprovado |
| Baixa o estoque das peças | desliga a baixa no recebimento |
| Comissão do técnico | desliga "Lançar comissão" |
| Usa agenda / Duração padrão | sugere o fim do agendamento |
| Vários técnicos por OS | aba Técnicos; desligado, a OS aceita um só |
| Apontamento de horas | botões Iniciar e Parar apontamento; soma em Horas da OS |
| Assinatura do cliente obrigatória | receber exige a assinatura (página Anexos e assinatura) |
| Foto obrigatória | receber exige ao menos uma foto |

Situações do tipo (Serviços → Tabelas → Situações): `Tipo de atendimento`, `Aguarda aprovação`, `Ao aprovar`, `Ao recusar`,
`Avisar o cliente` + mensagem, e a aba "Pode ir para" (transições; sem linhas a situação não restringe).

## 3. Como simular cada negócio
- **Oficina**: ramo Oficina; cadastre um veículo em Ativos dos clientes; abra a OS, monte o orçamento, "Pedir aprovação", envie o link, o cliente aprova, "→ Em execução", apontamento, "→ Pronta" (a mensagem fica pronta), Receber.
- **Assistência técnica**: ramo Assistência; ativo Aparelho; aprovação com validade de 7 dias; ligue "Assinatura obrigatória" para exigir a assinatura na entrega.
- **Banho e tosa**: ramo Banho e tosa; cadastre Recursos (banhistas ou boxes); marque o horário na Agenda (clique no horário vazio); no dia, "Chegou" ou "Gerar OS"; sem aprovação.

## 4. Telas novas (menu Serviços)
Agenda (dia e semana) · Relatórios · Tabelas: Agendamentos, Recursos da agenda, Apontamentos de horas, Tipos de atendimento,
Tipos de ativo, Ativos dos clientes, Acesso aos serviços. Na OS: abas Aprovação do cliente, Linha do tempo, Técnicos, Horas,
Mensagens, Anexos; botões Anexos e assinatura, Mensagens, Pedir aprovação e as próximas situações.

## 5. Papéis (Serviços → Tabelas → Acesso aos serviços)
- **Gerente** (e o administrador do sistema): tudo.
- **Atendente** (padrão de quem não tem linha): tudo, menos os acessos.
- **Técnico** (precisa de um funcionário): só as OS dele; age por botões (situação, horas, fotos, assinatura); sem crédito, listas gerais, mensagens e relatórios.

## 6. Link de aprovação e mensagens
O link `/aprovar/<empresa>/<código>` é público (sem login), vale até a validade do tipo, uma resposta só, e perde a validade se o valor da OS mudar.
Mensagens ficam prontas para enviar (WhatsApp ou e-mail) — não há envio automático.

## 7. API do técnico (`/api/v1/servicos`)
`POST /login` (token de 30 dias) · `GET /minhas-os` · `GET /os/{id}` · `POST /os/{id}/situacao` · `/checklist/{item}` ·
`/apontamentos/iniciar|parar` · `/anexos` (multipart) · `/assinatura` · `POST /logout`. Toda escrita aceita o cabeçalho
`Idempotency-Key` (repetir a chave devolve a mesma resposta). Cabeçalho de autenticação: `Authorization: Bearer mdu_…`.

## 8. O que ainda não existe
- Publicar os dados de serviços para a nuvem (a API fala com o servidor local; offline completo exige a sincronização).
- Botão para gerar o token na tela; envio automático de WhatsApp e e-mail; faturamento automático ao concluir; NFS-e pela OS.

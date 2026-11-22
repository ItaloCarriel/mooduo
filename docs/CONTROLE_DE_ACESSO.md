# Controle de acesso por grupos

## Como o Odoo faz (o que estudamos)

| Peça do Odoo | O que é | Como entrou na Mooduo |
|---|---|---|
| `res.groups` | Grupo, por aplicativo (categoria), com níveis que se herdam: *Usuário → Administrador* (`implied_ids`) | `acesso_grupo` + `acesso_grupo_implica` |
| Usuário ⇄ grupos | Na ficha da pessoa há uma escolha por aplicativo (nenhum / usuário / administrador) e papéis extras | Página **Acessos por aplicativo** na ficha do usuário (`/configuracoes/usuarios/<id>/acessos`) |
| `ir.model.access` | Permissões por modelo e grupo: ler, escrever, criar, apagar. Vale o OU entre os grupos | `acesso_permissao` (ver, alterar, criar, arquivar) |
| `ir.rule` | Regra de registro: filtro por modelo. *Global* (sem grupo) soma E; *de grupo* só vale para quem está no grupo e entre elas vale OU | `acesso_regra` com o mesmo filtro tipado das buscas (`$empresa`, `$hoje`…) |
| Menus por grupo | Aplicativo e menu somem para quem não tem o grupo | Aplicativo some sem grupo do app; item de menu some quando a pessoa não pode **ver** o cadastro dele |
| Superusuário | Passa por tudo | `core_user.is_admin` e o sistema (sem usuário: semente, relay, testes) |
| Usuário novo | Entra nos grupos padrão do modelo de usuário | Grupos marcados "padrão para novos usuários" |

Diferença de propósito: no Odoo, modelo sem nenhuma permissão cadastrada é **negado**. Na Mooduo ele fica **aberto aos usuários
internos** até existir a primeira permissão; assim nada que já funcionava deixa de funcionar quando o sistema é atualizado.

## Regras de funcionamento

1. Os grupos da pessoa = os que ela tem + os que eles incluem (herança, qualquer profundidade).
2. **Permissão por cadastro**: cadastro com permissões listadas só aceita quem está em um grupo que concede aquela permissão.
   Arquivar usa a permissão *arquivar* (e não *alterar*). Ler grade e relações de um registro não pede a permissão do cadastro ligado.
3. **Regra de registro**: global = E entre todas; de grupo = OU entre as dos grupos da pessoa; as duas se somam. Regra com
   filtro quebrado **fecha** o acesso (nunca abre). Cada regra escolhe em quais ações vale (ver, alterar, criar, arquivar).
4. Administrador e sistema não são filtrados. Só administrador mexe em grupos, permissões e regras.
5. Sem permissão: página 403 com o motivo (ou mensagem no formulário), nunca erro do servidor.

## O que o sistema cria sozinho

* Cada aplicativo instalado: **Usuário** (padrão) e **Administrador** (inclui Usuário). Quem já existia entra no *Usuário* de todos
  os aplicativos, então ninguém perde acesso na atualização.
* **Restaurante**: *Garçom* (lança pedidos, não recebe), *Cozinha* (só o andamento dos itens), *Caixa* (recebe e fecha),
  *Gerente* (tudo do restaurante). Podem ser combinados com o nível.
* O que o administrador ajusta depois (permissões, regras, grupos de cada pessoa) nunca é refeito pela semente.

## Onde está

* `mooduo/orm/acesso.py` — leitura dos grupos, permissões e regras, e a conferência (`env.acesso`).
* `mooduo/orm/model.py` — `_regra_final(perm)` junta empresa + regras e confere a permissão em ver, criar, alterar e arquivar.
* `mooduo/addons/mooduo_settings/` — modelos `acesso.grupo`, `acesso.permissao`, `acesso.regra`; semente em `acesso_padrao.py`.
* Telas: Configurações › Usuários e Empresas › **Grupos de acesso**; ficha do usuário › **Acessos por aplicativo**.

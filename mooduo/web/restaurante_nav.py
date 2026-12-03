"""Navegação do aplicativo Restaurante: um só lugar com os nomes, a ordem e os papéis de cada acesso.

O menu do topo, a faixa lateral do salão e o Painel (a "central de acessos") leem daqui, então os nomes e a ordem não
divergem. Organização por fluxo e por papel (padrão Odoo: menu → submenu):

* Operação: o que acontece no salão durante o serviço (Salão, Garçom, Comandas, Delivery, Cozinha).
* Caixa: receber e fechar contas.
* Gestão: Painel (visão do dia) e Gerência (números e atrasos).
* Cadastros: cardápio (itens, categorias, modificadores, catálogo, promoções) e salão (áreas, mesas, QR).

Visibilidade é conforto, não segurança: cada tela continua conferindo a permissão dela. Quem não tem nenhum papel do
restaurante (administrador, usuário do aplicativo) vê tudo; quem tem papel vê o que o papel usa.
"""

from __future__ import annotations

PAPEIS = ("Garçom", "Cozinha", "Caixa", "Gerente")           # os mesmos de mooduo_settings.acesso_padrao.PAPEIS_RESTAURANTE
CATEGORIA = "restaurante"                                     # categoria dos grupos de acesso do aplicativo


def _i(chave, nome, href, desc, tecla=None, icone=None, papeis=None, trilho=True):
    return {"chave": chave, "nome": nome, "href": href, "desc": desc, "tecla": tecla, "icone": icone or chave,
            "papeis": papeis, "trilho": trilho}


GRUPOS = (
    {"chave": "operacao", "nome": "Operação", "papeis": None, "itens": (
        _i("salao", "Salão", "/restaurante/mapa", "Mesas livres, ocupadas e chamando", "m"),
        _i("garcom", "Garçom", "/restaurante/terminal", "Lançar pedidos pelo celular, mesmo sem internet", "g"),
        _i("comandas", "Comandas", "/restaurante", "Todas as comandas, abertas e fechadas", "o"),
        _i("delivery", "Delivery", "/restaurante/delivery", "iFood e Delivery Much", "d"),
        _i("cozinha", "Cozinha", "/restaurante/kds", "Pedidos para preparar, com a receita", "k"))},
    {"chave": "caixa", "nome": "Caixa", "papeis": ("Caixa", "Gerente"), "itens": (
        _i("caixa", "Caixa", "/restaurante/caixa", "Receber, conferir a conta e fechar", "c", papeis=("Caixa", "Gerente")),)},
    {"chave": "gestao", "nome": "Gestão", "papeis": None, "itens": (
        _i("painel", "Painel", "/restaurante/painel", "Visão do dia: o que está aberto e quem está chamando"),
        _i("gerencia", "Gerência", "/restaurante/gerente", "Vendas, pratos mais pedidos e atrasos", "e", papeis=("Gerente",)))},
    {"chave": "cadastros", "nome": "Cadastros", "papeis": ("Gerente",), "itens": (
        _i("itens", "Itens do cardápio", "/restaurante/itens", "Pratos, fotos, preparo e alérgenos", "i", trilho=False),
        _i("categorias", "Categorias", "/restaurante/categorias", "Agrupam o cardápio", trilho=False),
        _i("modificadores", "Grupos de modificadores", "/restaurante/modificadores", "Opções e adicionais dos pratos", trilho=False),
        _i("catalogo", "Trazer do catálogo", "/restaurante/catalogo", "Importar produtos do catálogo para o cardápio", trilho=False),
        _i("promocoes", "Promoções da tela de descanso", "/restaurante/promocoes", "Ofertas que o cliente vê na tela de descanso",
           trilho=False),
        _i("areas", "Áreas do salão", "/restaurante/areas", "Salão, varanda, andares", trilho=False),
        _i("mesas", "Mesas", "/restaurante/mesas", "Mesas, lugares e o código de cada uma", trilho=False),
        _i("qr", "QR das mesas", "/restaurante/qr-das-mesas", "Imprimir os QR e ver o cardápio do cliente", "q", trilho=False))},
)


def papeis_do_usuario(env) -> frozenset | None:
    """Papéis do restaurante da pessoa; None = sem restrição (administrador ou quem não tem nenhum papel do restaurante)."""
    return papeis_de(env.acesso)


def papeis_de(ac) -> frozenset | None:
    """O mesmo, a partir do objeto de acesso (o menu do topo só tem esse, não um ambiente)."""
    if ac.e_super():
        return None
    meus = frozenset(p for p in PAPEIS if ac.tem_grupo(CATEGORIA, p))
    return meus or None


def _pode(papeis_item, meus) -> bool:
    return meus is None or papeis_item is None or bool(set(papeis_item) & meus)


def grupos_visiveis(meus, *, so_trilho: bool = False, sem: tuple = ()) -> list[dict]:
    """Grupos e itens que o papel usa, na ordem do menu. ``sem`` tira itens por chave; grupo vazio some."""
    saida = []
    for g in GRUPOS:
        if not _pode(g["papeis"], meus):
            continue
        itens = [i for i in g["itens"] if _pode(i["papeis"], meus) and i["chave"] not in sem and (i["trilho"] or not so_trilho)]
        if itens:
            saida.append({**g, "itens": itens})
    return saida


def pode_gerencia(meus) -> bool:
    return _pode(("Gerente",), meus)


def pode_cadastros(meus) -> bool:
    return _pode(("Gerente",), meus)


def menus_topo(meus=None) -> list:
    """O menu do topo no formato do APPS (rótulo, endereço) ou (rótulo, [(rótulo, endereço), ...]).

    Grupo com um item só (Caixa) vira link direto. ``meus`` recorta pelo papel (None = tudo), como a faixa e o Painel.
    O APPS do app.py usa esta função, e o _restringir_apps a chama de novo com os papéis da pessoa."""
    menus = []
    for g in grupos_visiveis(meus):
        itens = [(i["nome"], i["href"]) for i in g["itens"]]
        menus.append((itens[0][0], itens[0][1]) if len(itens) == 1 else (g["nome"], itens))
    return menus

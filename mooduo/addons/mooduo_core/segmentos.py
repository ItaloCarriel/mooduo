"""Módulos por empresa conforme o ramo de atividade (segmento) do cadastro.

Mapa declarativo: cada ramo (código hierárquico, ``varejo.petshop``) liga um conjunto de módulos
opcionais além da base comum (vendas, compras, estoque, financeiro, fiscal), que vale para todas.

* A ativação é **por empresa** (``core_company_module``); a instalação continua sendo por banco
  (``mooduo_module_state``). Um módulo instalado e desligado para a empresa some do menu, da grade
  de apps e das rotas dela; os dados ficam guardados.
* Empresa sem nenhuma linha em ``core_company_module`` ainda não foi configurada: vê tudo que está
  instalado (comportamento antigo). O backfill e o primeiro salvamento do ramo a configuram.
* Trocar o ramo liga os módulos do ramo novo. Um módulo que sai do ramo só é desligado se a empresa
  não tem dados nele; com dados ele fica ligado e o administrador recebe um aviso para decidir.
"""

from __future__ import annotations

import contextvars
import logging
import time

log = logging.getLogger("mooduo.segmentos")

# Sempre ligados para toda empresa (não aparecem na tela de ajuste).
BASE = (
    "mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_studio", "mooduo_catalogo", "mooduo_clientes",
    "mooduo_financeiro", "mooduo_fatura", "mooduo_fiscal_br", "mooduo_dfe", "mooduo_entrada", "mooduo_estoque",
    "mooduo_escrituracao", "mooduo_pos_base",
)

# Módulos opcionais: ligados por ramo ou à mão. ``depende``: outros opcionais que precisam estar ligados junto.
# ``dados``: tabelas (com company_id) que indicam que a empresa usa o módulo. ``dados_de``: usa as tabelas
# transacionais do manifesto de outro módulo (o PDV Varejo grava nas tabelas do PDV base).
OPCIONAIS: dict[str, dict] = {
    "mooduo_pos_retail": {"rotulo": "PDV Varejo", "descricao": "Caixa de balcão: venda rápida, NFC-e, abertura e fechamento de caixa.",
                          "dados_de": "mooduo_pos_base"},
    "mooduo_pos_restaurant": {"rotulo": "Restaurante",
                              "descricao": "Comandas, mesas e salão, terminal do garçom, tela da cozinha, delivery e iFood."},
    "mooduo_service": {"rotulo": "Serviços", "descricao": "Ordens de serviço, agenda, checklist e equipamentos dos clientes."},
    "mooduo_petshop": {"rotulo": "Pet shop", "descricao": "Pets, banho e tosa, pacotes, vacinas, termos e avisos do dia.",
                       "depende": ["mooduo_service"]},
    "mooduo_loja_roupas": {"rotulo": "Loja de roupas", "descricao": "Grade de cores e tamanhos e variações com SKU e estoque próprios."},
    "mooduo_frete": {"rotulo": "Frete", "descricao": "Frota, condutores, MDF-e e CT-e (transporte de carga)."},
    "mooduo_website": {"rotulo": "Site", "descricao": "Site da empresa sem código, com modelo por ramo."},
    "mooduo_entregas": {"rotulo": "Entregas", "descricao": "Entregas ao cliente e recebimentos do fornecedor: painel, "
                                                           "atrasados, transportadora e registro por item."},
    # Locação (fase 1, sem cobrança): contrato com bens e datas, retirada e devolução com estoque. ``dados``: as tabelas
    # do contrato dizem que a empresa usa o módulo (desligar com contrato lançado pede confirmação).
    "mooduo_locacao": {"rotulo": "Locação",
                       "descricao": "Locação de bens (impressoras, veículos e equipamentos): contrato com cláusulas e datas, "
                                    "retirada e devolução com estoque, medidor de páginas e fotos.",
                       "dados": ["loc_contrato"]},
    "mooduo_barbearia": {"rotulo": "Barbearia", "descricao": "Serviços de barbearia (corte, barba, navalha) com agenda por barbeiro.",
                         "depende": ["mooduo_service"]},
    "mooduo_salao": {"rotulo": "Salão de beleza", "descricao": "Serviços de salão (cabelo, unhas, estética) com agenda por profissional.",
                     "depende": ["mooduo_service"]},
    "mooduo_oficina": {"rotulo": "Oficina mecânica", "descricao": "Veículos dos clientes, quilometragem, selo e Inmetro na ordem de serviço.",
                       "depende": ["mooduo_service"]},
    "mooduo_refrigeracao": {"rotulo": "Refrigeração",
                            "descricao": "Equipamento do cliente (geladeira, freezer, ar-condicionado), checklist do conserto e grupos de peças na ordem de serviço.",
                            "depende": ["mooduo_service"]},
    # Chat interno: o módulo Mensagens vem em toda instalação (chatter da OS, atividades); por empresa só liga ou
    # desliga o app Chat (canais). Nenhum ramo liga sozinho e ``so_a_mao`` o deixa desligado até na empresa ainda não
    # configurada: só o administrador liga. O uso é medido só pelos canais (``dados``), não pelas notas da OS.
    "mooduo_mensagens": {"rotulo": "Chat interno",
                         "descricao": "Canais de conversa da equipe, com anexos, áudio e menções. A conversa e as atividades "
                                      "da ordem de serviço continuam valendo com o chat desligado.",
                         "dados": ["msg_canal"], "so_a_mao": True},
    # CRM da Mooduo (base central): leads do site e do teste grátis. Nenhum ramo liga e ``so_a_mao`` o deixa desligado
    # em toda empresa até o administrador ligar em Apps (na base interna); cliente nenhum vê o app.
    "mooduo_crm": {"rotulo": "CRM da Mooduo",
                   "descricao": "Leads do site, do teste grátis e de indicação, com o consentimento registrado.",
                   "dados": ["crm_lead"], "so_a_mao": True},
    "mooduo_mcp": {"rotulo": "Conexões MCP",
                   "descricao": "Conexões de IA somente leitura, autorizadas nesta empresa.",
                   "so_a_mao": True},
    # Personalizador 3D (sob demanda): nenhum ramo liga sozinho; quem instala em Apps liga na empresa ativa.
    "mooduo_3d": {"rotulo": "Personalizador 3D",
                  "descricao": "Catálogo de modelos 3D que o cliente personaliza (texto, cores e formas) e baixa em "
                               "STL, OBJ ou 3MF.",
                  "dados": ["m3d_projeto"]},
    # Planos (base central): catálogo de planos da própria Mooduo. Nenhum ramo liga e ``so_a_mao`` o deixa desligado
    # em toda empresa até o administrador ligar em Apps (na base interna); cliente nenhum vê o app.
    "mooduo_planos": {"rotulo": "Planos da Mooduo",
                      "descricao": "Catálogo versionado dos planos vendidos pela Mooduo (base central).",
                      "dados": ["pln_plano"], "so_a_mao": True},
    # Site da Mooduo (base central): dados públicos, ramos, documentos legais e publicações. Cliente nenhum vê o app.
    "mooduo_institucional": {"rotulo": "Site da Mooduo",
                             "descricao": "Dados públicos, ramos, documentos legais e as publicações do site (base central).",
                             "dados": ["inst_dados", "inst_ramo", "inst_documento", "inst_publicacao"], "so_a_mao": True},
}

# Ramos de atividade: código, rótulo, módulos opcionais que o ramo liga, ramo do app Serviços (servicos.tipo_padrao).
# O segmento (varejo, restaurante, serviços) é o primeiro pedaço do código.
_PDV, _REST, _SVC = "mooduo_pos_retail", "mooduo_pos_restaurant", "mooduo_service"
_SALAO, _BARBEARIA, _OFICINA = "mooduo_salao", "mooduo_barbearia", "mooduo_oficina"
_REFRIGERACAO = "mooduo_refrigeracao"
ATIVIDADES: list[tuple[str, str, tuple[str, ...], str | None]] = [
    ("varejo", "Varejo (loja em geral)", (_PDV,), None),
    ("varejo.mercado", "Varejo › Mercado, mercearia e conveniência", (_PDV,), None),
    ("varejo.petshop", "Varejo › Pet shop", (_PDV, _SVC, "mooduo_petshop"), "petshop"),
    ("varejo.oficina", "Varejo › Oficina mecânica e autopeças", (_PDV, _SVC, _OFICINA), "oficina"),
    ("varejo.refrigeracao", "Varejo › Refrigeração (peças e assistência)", (_PDV, _SVC, _REFRIGERACAO), "refrigeracao"),
    ("varejo.assistencia", "Varejo › Assistência técnica (celular e eletrônicos)", (_PDV, _SVC), "assistencia"),
    ("varejo.vestuario", "Varejo › Loja de roupas e vestuário", (_PDV, "mooduo_loja_roupas"), None),
    ("varejo.farmacia", "Varejo › Farmácia e drogaria", (_PDV,), None),
    ("varejo.construcao", "Varejo › Materiais de construção", (_PDV,), None),
    ("varejo.atacado", "Varejo › Atacado e distribuição", (_PDV, "mooduo_frete"), None),
    ("restaurante", "Restaurante", (_REST,), None),
    ("restaurante.lanchonete", "Restaurante › Lanchonete e fast food", (_REST,), None),
    ("restaurante.pizzaria", "Restaurante › Pizzaria e delivery", (_REST,), None),
    ("restaurante.bar", "Restaurante › Bar e choperia", (_REST,), None),
    ("restaurante.padaria", "Restaurante › Padaria e confeitaria", (_REST, _PDV), None),
    ("servicos", "Serviços (em geral)", (_SVC,), None),
    ("servicos.salao", "Serviços › Salão de beleza e estética", (_SVC, _SALAO), "salao"),
    ("servicos.barbearia", "Serviços › Barbearia", (_SVC, _BARBEARIA), "barbearia"),
    ("servicos.clinica", "Serviços › Clínica e consultório", (_SVC,), None),
    ("servicos.academia", "Serviços › Academia e estúdio", (_SVC,), None),
    ("servicos.escritorio", "Serviços › Escritório, contabilidade e consultoria", (_SVC,), None),
    ("servicos.transporte", "Serviços › Transportadora e logística", ("mooduo_frete",), None),
]
ATIVIDADE = {c: {"rotulo": r, "modulos": m, "ramo_servicos": s} for c, r, m, s in ATIVIDADES}
OPCOES = [(c, r) for c, r, _m, _s in ATIVIDADES]
# Segmento antigo sem ramo próprio no cadastro → ramo equivalente (o 'vestuario' vem da branch da loja de roupas).
LEGADO = {"vestuario": "varejo.vestuario"}


# --------------------------------------------------------------------------- perfis de instalação
# Um perfil é gravado no banco (``mooduo_install_profile``) **antes** da primeira instalação, só pelo comando
# ``python -m mooduo criar-empresa --perfil <nome>``. Com perfil, o ``install_all`` instala só o fecho dos ``modulos``
# (mais os ``modulos_previstos`` que já existirem no disco), recusa ``MOODUO_INSTALL_ALL=1`` e o botão Instalar recusa
# os ``proibidos``. Banco sem perfil (clientes, demonstrações) segue exatamente como antes.
PERFIS: dict[str, dict] = {
    "mooduo_interno": {
        "rotulo": "Mooduo (base central: ERP interno, console e site)",
        "ramo": "servicos",                       # ATIVIDADES: liga só o mooduo_service
        "modulos": [                              # pedido explícito; o fecho sai dos manifestos
            "mooduo_core", "mooduo_settings", "mooduo_studio", "mooduo_clientes", "mooduo_catalogo",
            "mooduo_service",                     # O.S., serviços e agenda
            "mooduo_financeiro", "mooduo_fatura", # financeiro e contabilidade
            "mooduo_fiscal_br",                   # só NFS-e (``fiscal``, abaixo); traz o mooduo_dfe
            "mooduo_email",                       # e-mail do lead e da O.S.
            "mooduo_mensagens",                   # conversa, notas, anexos e atividades (padrão em toda instalação, rev 1.6)
        ],
        # Módulos novos do plano da base central (CRM, planos, institucional): entram no alvo quando existirem.
        "modulos_previstos": ["mooduo_crm", "mooduo_planos", "mooduo_institucional"],
        "proibidos": ["mooduo_estoque", "mooduo_entrada", "mooduo_pos_base", "mooduo_pos_retail",
                      "mooduo_pos_restaurant", "mooduo_escrituracao", "mooduo_frete", "mooduo_loja_roupas",
                      "mooduo_website", "mooduo_petshop", "mooduo_salao", "mooduo_barbearia",
                      "mooduo_oficina", "mooduo_refrigeracao"],
        "apps_ocultos": ["vendas", "compras", "dfe", "entrada", "estoque", "pdv"],
        "menus_ocultos": ["/fiscal/sped"],
        # Endereços que respondem 404 na base do perfil (guarda_modulos), mesmo com o módulo necessário instalado.
        "prefixos_ocultos": ["/vendas", "/compras", "/devolucao-venda", "/devolucao-compra", "/dfe", "/entrada",
                             "/estoque", "/pdv", "/fiscal/sped"],
        "fiscal": {"fiscal_emite_nfse": True},    # NF-e, NFC-e, CT-e e MDF-e ficam false
        "empresa": {"regime_tributario": "simples", "uf": "RO", "municipio": "Porto Velho",
                    "municipio_ibge": "1100205"},
    },
}
DOCUMENTOS_FISCAIS = ("fiscal_emite_nfe", "fiscal_emite_nfce", "fiscal_emite_cte", "fiscal_emite_mdfe",
                      "fiscal_emite_nfse")


def modulos_do_perfil(nome: str, manifests: dict) -> list[str]:
    """Pedido do perfil que existe no disco: os ``modulos`` e os ``modulos_previstos`` já criados."""
    p = PERFIS[nome]
    return list(p["modulos"]) + [m for m in p.get("modulos_previstos", []) if m in manifests]


def fecho_do_perfil(nome: str, manifests: dict) -> list[str]:
    """Ordem de instalação do perfil (módulos pedidos e as dependências deles, pelos manifestos)."""
    from mooduo.modules.manifest import resolve_order

    return resolve_order(manifests, modulos_do_perfil(nome, manifests))


def validar_perfis(manifests: dict) -> list[str]:
    """Erros dos perfis (usado nos testes e no criar-empresa): módulo inexistente, proibido no fecho, ramo inválido."""
    erros = []
    for nome, p in PERFIS.items():
        for m in p["modulos"]:
            if m not in manifests:
                erros.append(f"perfil {nome}: {m} não existe nos manifestos")
        for m in p["proibidos"]:
            if m not in manifests:
                erros.append(f"perfil {nome}: proibido {m} não existe nos manifestos")
        if p["ramo"] not in ATIVIDADE:
            erros.append(f"perfil {nome}: ramo {p['ramo']} não existe")
        if erros:
            continue
        try:
            fecho = set(fecho_do_perfil(nome, manifests))
        except ValueError as exc:                 # ManifestError: dependência ausente ou ciclo
            erros.append(f"perfil {nome}: fecho de dependências inválido: {exc}")
            continue
        for m in sorted(fecho & set(p["proibidos"])):
            erros.append(f"perfil {nome}: {m} é proibido, mas entra pelo fecho de dependências")
        for m in modulos_da_atividade(p["ramo"]):
            if m not in fecho:
                erros.append(f"perfil {nome}: o ramo {p['ramo']} liga {m}, que está fora do fecho")
        for k in p.get("fiscal", {}):
            if k not in DOCUMENTOS_FISCAIS:
                erros.append(f"perfil {nome}: documento fiscal desconhecido {k}")
    return erros


_perfil_cache: list = []          # [(instante, nome do perfil | None)]: o perfil é por banco e quase nunca muda


def perfil_gravado(conn) -> str | None:
    """Nome do perfil gravado no banco (cache curto, a guarda das rotas consulta a cada requisição)."""
    agora = time.monotonic()
    if _perfil_cache and agora - _perfil_cache[0][0] < _TTL:
        return _perfil_cache[0][1]
    try:
        from mooduo.modules.installer import perfil_gravado as _ler

        nome = _ler(conn)
    except Exception:  # noqa: BLE001 — banco sem a tabela (antes da migração): sem perfil
        log.debug("perfil da instalação indisponível", exc_info=True)
        nome = None
    _perfil_cache[:] = [(agora, nome)]
    return nome


def perfil_em_cache() -> tuple[bool, str | None]:
    """``(fresco, nome)`` sem ir ao banco: a guarda das rotas só abre conexão quando o cache venceu."""
    if _perfil_cache and time.monotonic() - _perfil_cache[0][0] < _TTL:
        return True, _perfil_cache[0][1]
    return False, None


def addon_do_modelo(cls) -> str | None:
    """Módulo (pasta em ``mooduo/addons``) que define a classe do modelo: ``mooduo.addons.mooduo_entrada.models`` →
    ``mooduo_entrada``."""
    partes = (getattr(cls, "__module__", "") or "").split(".")
    return partes[2] if len(partes) > 2 and partes[:2] == ["mooduo", "addons"] else None


def modelo_fora_do_perfil(conn, cls) -> bool:
    """O modelo é de um módulo proibido pelo perfil da instalação? (Sem perfil: nunca.)"""
    fresco, nome = perfil_em_cache()
    if not fresco:
        if conn is None:
            return False
        nome = perfil_gravado(conn)
    if not nome:
        return False
    return addon_do_modelo(cls) in PERFIS.get(nome, {}).get("proibidos", ())


def _do_perfil(conn, chave: str) -> set[str]:
    nome = perfil_gravado(conn)
    return set(PERFIS.get(nome, {}).get(chave, ())) if nome else set()


def apps_ocultos(conn) -> set[str]:
    """Chaves de ``APPS`` que o perfil da instalação esconde (vazio sem perfil)."""
    return _do_perfil(conn, "apps_ocultos")


def menus_ocultos(conn) -> set[str]:
    """Endereços de itens de menu que o perfil da instalação esconde (vazio sem perfil)."""
    return _do_perfil(conn, "menus_ocultos")


def prefixos_ocultos(conn) -> set[str]:
    """Endereços que respondem 404 na base do perfil (vazio sem perfil)."""
    return _do_perfil(conn, "prefixos_ocultos")


def segmento_de(atividade: str | None) -> str | None:
    """Segmento (primeiro pedaço) de um ramo: ``varejo.petshop`` → ``varejo``."""
    return atividade.split(".", 1)[0] if atividade else None


def atividade_efetiva(atividade: str | None, segmento: str | None) -> str:
    """Ramo usado para o mapa: o do cadastro ou, se vazio, o do segmento."""
    if atividade in ATIVIDADE:
        return atividade
    if segmento in LEGADO:
        return LEGADO[segmento]
    return segmento if segmento in ATIVIDADE else "varejo"


def com_dependencias(modulos) -> list[str]:
    out: list[str] = []
    pilha = list(modulos)
    while pilha:
        m = pilha.pop(0)
        if m in out:
            continue
        out.append(m)
        pilha.extend(OPCIONAIS.get(m, {}).get("depende", []))
    return out


def modulos_da_atividade(atividade: str | None, segmento: str | None = None) -> list[str]:
    """Opcionais que o ramo liga (com as dependências), em ordem."""
    return com_dependencias(ATIVIDADE[atividade_efetiva(atividade, segmento)]["modulos"])


def validar_mapa(manifests: dict | None = None) -> list[str]:
    """Erros do mapa (usado nos testes): ramo com módulo que não é opcional, segmento sem ramo-raiz, perfil com
    módulo inexistente ou com proibido no fecho etc."""
    if manifests is None:
        from mooduo.config import settings
        from mooduo.modules.manifest import load_manifests

        manifests = load_manifests(settings.addons_path)
    erros = validar_perfis(manifests)
    for c, _r, mods, _s in ATIVIDADES:
        for m in mods:
            if m not in OPCIONAIS:
                erros.append(f"{c}: {m} não está em OPCIONAIS")
        if segmento_de(c) not in ATIVIDADE:
            erros.append(f"{c}: segmento {segmento_de(c)} sem ramo-raiz")
    for m, d in OPCIONAIS.items():
        for dep in d.get("depende", []):
            if dep not in OPCIONAIS:
                erros.append(f"{m}: depende de {dep}, que não é opcional")
    for b in BASE:
        if b in OPCIONAIS:
            erros.append(f"{b} está na base e nos opcionais")
    return erros


# --------------------------------------------------------------------------- estado por empresa
_cache: dict = {}
_TTL = 3.0


def ligado_sem_configuracao(modulo: str, instalados) -> bool:
    """Empresa ainda não configurada vê o que está instalado, menos o opcional ``so_a_mao`` (só o administrador liga)."""
    return modulo in instalados and not OPCIONAIS.get(modulo, {}).get("so_a_mao")


def limpar_cache() -> None:
    _cache.clear()
    _perfil_cache.clear()


def estado(conn, company_id) -> dict[str, bool] | None:
    """Ligado/desligado de cada opcional para a empresa; None = empresa ainda não configurada (vê tudo)."""
    rows = conn.execute("SELECT module, ativo FROM core_company_module WHERE company_id = %s", (company_id,)).fetchall()
    if not rows:
        return None
    comp = conn.execute("SELECT atividade, segmento FROM core_company WHERE id = %s", (company_id,)).fetchone()
    do_ramo = set(modulos_da_atividade(*(comp or (None, None))))
    gravado = {m: bool(a) for m, a in rows}
    return {m: gravado.get(m, m in do_ramo) for m in OPCIONAIS}


def desligados(conn, company_id) -> set[str]:
    """Opcionais desligados para a empresa (com cache curto: a guarda das rotas consulta a cada requisição)."""
    if company_id is None:
        return set()
    agora = time.monotonic()
    hit = _cache.get(company_id)
    if hit and agora - hit[0] < _TTL:
        return hit[1]
    try:
        est = estado(conn, company_id)
    except Exception:  # noqa: BLE001 — banco sem a tabela (antes da migração): nada fica escondido
        log.debug("estado dos módulos da empresa indisponível", exc_info=True)
        est = None
    if est is None:
        out = {m for m, d in OPCIONAIS.items() if d.get("so_a_mao")}
    else:
        out = {m for m, ligado in est.items() if not ligado}
    _cache[company_id] = (agora, out)
    return out


def _tabelas_de_uso(modulo: str) -> list[str]:
    if OPCIONAIS.get(modulo, {}).get("dados"):            # tabelas escolhidas à mão (o módulo faz mais do que o opcional)
        return list(OPCIONAIS[modulo]["dados"])
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    try:
        mans = load_manifests(settings.addons_path)
    except Exception:  # noqa: BLE001
        return []
    nomes = [modulo, OPCIONAIS.get(modulo, {}).get("dados_de")]
    out = []
    for n in nomes:
        m = mans.get(n or "")
        if m:
            out += [x.replace(".", "_") for x in (m.multi_company or {}).get("transactional_models", [])]
    return out


def tem_dados(conn, company_id, modulo: str) -> bool:
    """A empresa já gravou algo no módulo? (Conta em qualquer tabela transacional dele.)"""
    tabelas = _tabelas_de_uso(modulo)
    if not tabelas:
        return False
    from psycopg import sql

    existentes = [t for (t,) in conn.execute(
        """SELECT c.table_name FROM information_schema.columns c
            WHERE c.table_schema = current_schema() AND c.column_name = 'company_id' AND c.table_name = ANY(%s)""",
        (tabelas,)).fetchall()]
    if not existentes:
        return False
    antes = conn.execute("SELECT current_setting('mooduo.allowed_company_ids', true)").fetchone()[0]
    conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(company_id) + "}",))
    try:
        for t in existentes:
            q = sql.SQL("SELECT EXISTS (SELECT 1 FROM {} WHERE company_id = %s)").format(sql.Identifier(t))
            if conn.execute(q, (company_id,)).fetchone()[0]:
                return True
        return False
    finally:
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", (antes or "",))


def _gravar(conn, company_id, modulo: str, ativo: bool, origem: str) -> None:
    conn.execute(
        """INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s, %s, %s, %s)
           ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo, origem = EXCLUDED.origem, updated_at = now()""",
        (company_id, modulo, ativo, origem))


def aplicar_ramo(conn, company_id, *, origem: str = "segmento", manter_manuais: bool = True) -> dict:
    """Liga os módulos do ramo da empresa. Os que saem do ramo: sem dados, desligam; com dados ou ligados à mão, ficam.

    Devolve ``{"ligados": [...], "desligados": [...], "mantidos": [...], "instalar": [...]}`` — ``mantidos`` são os
    que ficaram ligados porque a empresa tem dados neles (o administrador decide), ``instalar`` os que o ramo pede
    e ainda não estão instalados no banco. ``manter_manuais=False`` (botão Reaplicar o ramo) também desliga os extras
    ligados à mão que não têm dados.
    """
    comp = conn.execute("SELECT atividade, segmento FROM core_company WHERE id = %s", (company_id,)).fetchone()
    if not comp:
        raise ValueError("Empresa não encontrada.")
    querer = modulos_da_atividade(*comp)
    rows = {m: (bool(a), o) for m, a, o in conn.execute(
        "SELECT module, ativo, origem FROM core_company_module WHERE company_id = %s", (company_id,)).fetchall()}
    nova = not rows                       # empresa não configurada: até agora via tudo que estava instalado
    instalados = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    res = {"ligados": [], "desligados": [], "mantidos": [], "instalar": []}
    for m in OPCIONAIS:
        ligado, orig = rows.get(m, (nova and ligado_sem_configuracao(m, instalados), None))
        if m in querer:
            if not ligado or m not in rows:
                _gravar(conn, company_id, m, True, origem)
                if not ligado:
                    res["ligados"].append(m)
            if m not in instalados:
                res["instalar"].append(m)
            continue
        if not ligado:
            if m not in rows:
                _gravar(conn, company_id, m, False, origem)
            continue
        if orig == "manual" and manter_manuais:    # ligado à mão pelo administrador: a troca de ramo não mexe
            continue
        if tem_dados(conn, company_id, m):
            _gravar(conn, company_id, m, True, "em_uso")
            res["mantidos"].append(m)
        else:
            _gravar(conn, company_id, m, False, origem)
            if not nova:                  # empresa nova não "perde" nada: só não recebe o que o ramo não usa
                res["desligados"].append(m)
    limpar_cache()
    return res


def ajustar(conn, company_id, ligados: set[str]) -> dict:
    """Ajuste manual do administrador: liga exatamente ``ligados`` (com as dependências). Dados nunca são apagados."""
    ligados = set(com_dependencias(m for m in ligados if m in OPCIONAIS))
    comp = conn.execute("SELECT atividade, segmento FROM core_company WHERE id = %s", (company_id,)).fetchone()
    do_ramo = set(modulos_da_atividade(*(comp or (None, None))))
    instalados = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    atual = estado(conn, company_id)
    if atual is None:
        atual = {m: ligado_sem_configuracao(m, instalados) for m in OPCIONAIS}
    res = {"ligados": [], "desligados": [], "com_dados": [], "instalar": []}
    for m in OPCIONAIS:
        quer = m in ligados
        _gravar(conn, company_id, m, quer, "manual" if quer != (m in do_ramo) else "segmento")
        if quer and not atual.get(m):
            res["ligados"].append(m)
        if not quer and atual.get(m):
            res["desligados"].append(m)
            if tem_dados(conn, company_id, m):
                res["com_dados"].append(m)
        if quer and m not in instalados:
            res["instalar"].append(m)
    limpar_cache()
    return res


def rotulos(mods) -> str:
    return ", ".join(OPCIONAIS.get(m, {}).get("rotulo", m) for m in mods)


def texto_do_resultado(res: dict) -> str:
    partes = []
    if res.get("ligados"):
        partes.append("Ligados pelo ramo: " + rotulos(res["ligados"]) + ".")
    if res.get("desligados"):
        partes.append("Desligados (sem dados): " + rotulos(res["desligados"]) + ".")
    if res.get("mantidos"):
        partes.append("Continuam ligados porque a empresa tem dados neles: " + rotulos(res["mantidos"])
                      + ". Desligue em Configurações › Módulos por empresa se não usa mais.")
    return " ".join(partes)


# --------------------------------------------------------------------------- gancho do cadastro da empresa
_aviso: contextvars.ContextVar[str | None] = contextvars.ContextVar("mooduo_aviso_modulos", default=None)
pendentes_instalar: set[str] = set()


def pegar_aviso() -> str | None:
    """Texto do que a última gravação de empresa fez com os módulos (a tela mostra no aviso e esvazia)."""
    v = _aviso.get()
    _aviso.set(None)
    return v


def _vals_atividade(model, vals: dict, rec) -> dict:
    """Ramo e segmento andam juntos: o ramo define o segmento; trocar só o segmento volta o ramo para o geral dele."""
    from .models import SEGMENTOS

    validos = {c for c, _l in SEGMENTOS}
    reverso = {v: k for k, v in LEGADO.items()}
    cur = dict(rec._records[0]) if rec else {}
    if vals.get("atividade"):
        a = vals["atividade"]
        seg = reverso[a] if reverso.get(a) in validos else segmento_de(a)
        if seg in validos:
            vals["segmento"] = seg
    elif vals.get("segmento"):
        seg = vals["segmento"]
        novo = atividade_efetiva(None, seg)
        if segmento_de(atividade_efetiva(cur.get("atividade"), cur.get("segmento"))) != segmento_de(novo) or seg in LEGADO:
            vals["atividade"] = novo
    elif not rec:
        vals["atividade"] = atividade_efetiva(None, vals.get("segmento"))
    return vals


def _depois_de_gravar(records, action) -> None:
    if getattr(records, "_name", "") != "core.company":
        return
    touched = getattr(records, "_touched", None) or set()
    if action != "criado" and not ({"segmento", "atividade"} & set(touched)):
        return
    conn = records.env.conn
    textos = []
    for r in records._records:
        cid = r["id"]
        res = aplicar_ramo(conn, cid)
        pendentes_instalar.update(res["instalar"])
        ramo = ATIVIDADE[atividade_efetiva(r.get("atividade"), r.get("segmento"))]["ramo_servicos"]
        if ramo:
            try:
                from mooduo.addons.mooduo_settings.models import for_company, get_values_info, set_company_values

                with for_company(records.env, cid) as e2:
                    atual = get_values_info(e2, ["servicos.tipo_padrao"]).get("servicos.tipo_padrao", {}).get("value")
                if not atual:
                    set_company_values(records.env, cid, {"servicos.tipo_padrao": ramo})
            except Exception:  # noqa: BLE001 — o ramo de Serviços pode ser ajustado em Configurações
                log.warning("ramo de Serviços não definido para a empresa %s", cid, exc_info=True)
        t = texto_do_resultado(res)
        if t:
            textos.append(t)
    if textos:
        _aviso.set(" ".join(textos))


def instalar_gancho() -> None:
    from mooduo.orm.registry import post_write_hooks

    if _depois_de_gravar not in post_write_hooks:
        post_write_hooks.append(_depois_de_gravar)


# --------------------------------------------------------------------------- backfill das empresas atuais
def backfill(conn, *, aplicar: bool = False) -> list[dict]:
    """Configura as empresas que ainda não têm módulos por empresa, sem desligar nada que elas usam.

    Para cada opcional instalado: liga se o ramo pede **ou** se a empresa tem dados nele; senão desliga.
    Ramo vazio passa a ser o geral do segmento. ``aplicar=False`` só mostra o plano (nada é gravado).
    """
    instalados = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    feitos = {r[0] for r in conn.execute("SELECT DISTINCT company_id FROM core_company_module")}
    out = []
    for cid, nome, atividade, segmento in conn.execute(
            "SELECT id, coalesce(nome_fantasia, razao_social), atividade, segmento FROM core_company ORDER BY 2").fetchall():
        plano = {"empresa": nome, "id": str(cid), "ramo": atividade_efetiva(atividade, segmento),
                 "ja_configurada": cid in feitos, "ligar": [], "por_uso": [], "desligar": []}
        out.append(plano)
        if cid in feitos:
            continue
        # tudo numa transação: a contagem de uso precisa do contexto de empresa (RLS) e o plano sem --aplicar é desfeito
        with conn.transaction(force_rollback=not aplicar):
            querer = set(modulos_da_atividade(atividade, segmento))
            for m in OPCIONAIS:
                if m in querer:
                    plano["ligar"].append(m)
                elif m in instalados and tem_dados(conn, cid, m):
                    plano["por_uso"].append(m)
                else:
                    plano["desligar"].append(m)
            if not atividade:                     # o cadastro passa a mostrar o ramo (o geral do segmento)
                conn.execute("UPDATE core_company SET atividade = %s WHERE id = %s", (plano["ramo"], cid))
            for m in plano["ligar"]:
                _gravar(conn, cid, m, True, "segmento")
            for m in plano["por_uso"]:
                _gravar(conn, cid, m, True, "em_uso")
            for m in plano["desligar"]:
                _gravar(conn, cid, m, False, "backfill")
    limpar_cache()
    return out

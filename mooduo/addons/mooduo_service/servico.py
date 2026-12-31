"""Regras da OS: abertura, orçamento e recebimento.

Receber confirma um pedido de venda e lança a fatura de cliente. Peça vai para
a receita de mercadoria; mão de obra, para a receita de serviço. O estorno
desfaz a fatura e devolve o estoque.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import secrets
from decimal import ROUND_HALF_UP, Decimal

from mooduo import clock
from mooduo.orm import Filter

from ..mooduo_core.desconto import checar_limite_desconto
from ..mooduo_fatura.servico import (
    _desconto_efetivo, _hoje, _proximo, aviso_de_credito, confirmar_venda, estornar_movimento, faturar_venda, lancar,
)
from ..mooduo_settings.models import get_value
from .models import _COPIA_EQUIPAMENTO, _dinheiro

ZERO = Decimal("0")
CENT = Decimal("0.01")
ESPECIAIS = {"crediario", "cheque", "boleto", "cartao_credito"}
SITUACOES = (
    ("aberta", "Aberta", "aberta", "#245c9a", 10),
    ("execucao", "Em execução", "aberta", "#9a6b00", 20),
    ("fechada", "Fechada", "fechada", "#0b6b57", 30),
    ("cancelada", "Cancelada", "cancelada", "#5c6570", 40),
)
CONTA_SERVICO = ("3.1.01.002.001", "RECEITA COM PRESTAÇÃO DE SERVIÇOS", "income")

try:
    from ..mooduo_settings import sequencia as _seq

    _seq.registrar_padrao("svc.ordem", "Ordem de serviço", "OS/{ano}/", modelo="svc.ordem")
except Exception:  # noqa: BLE001 — sem configurações a numeração usa o formato fixo
    pass


class OsErro(ValueError):
    pass


def _cfg_bool(env, chave: str, padrao: bool) -> bool:
    try:
        v = get_value(env, chave)
    except Exception:  # noqa: BLE001 — configuração ainda não carregada
        return padrao
    if v is None:
        return padrao
    return bool(v)


def _teto(env, tipo: str) -> Decimal:
    chave = "servicos.desconto_max_peca" if tipo == "peca" else "servicos.desconto_max_servico"
    try:
        v = get_value(env, chave)
    except Exception:  # noqa: BLE001
        v = 100
    if v in (None, ""):
        v = 100
    return Decimal(str(v))


def _pct(v) -> Decimal:
    return Decimal(str(v or 0))


# ---------------------------------------------------------------------------- tipo de atendimento e ativo
# Os módulos de ramo acrescentam os seus (a oficina traz o tipo de ativo "veiculo" e o tipo de atendimento "oficina").
PRESETS_ATIVO = [
    ("aparelho", "Aparelho", "IMEI ou série", (
        ("acessorios", "Acessórios que acompanham", "texto", False, ""),
        ("estado_fisico", "Estado físico", "texto", False, ""),
        ("liga", "Liga", "sim_nao", False, ""),
    )),
    ("pet", "Pet", "Microchip", (
        ("especie", "Espécie", "selecao", True, "Cão, Gato, Outro"),
        ("raca", "Raça", "texto", False, ""),
        ("porte", "Porte", "selecao", False, "Pequeno, Médio, Grande"),
        ("nascimento", "Nascimento", "data", False, ""),
        ("alergias", "Alergias ou cuidados", "texto", False, ""),
    )),
]
# (código, nome, tipo de ativo, exige ativo, checklist, aprovação, validade, baixa estoque, comissão, prazo)
PRESETS_TIPO = [
    ("assistencia", "Assistência técnica", "aparelho", True, False, True, 7, True, True, 7),
    ("petshop", "Banho e tosa", "pet", True, False, False, None, True, True, 0),
]


# Situações de cada tipo e para onde cada uma pode ir. Flag: aguarda (espera o cliente), aprova/recusa (resposta dele).
PRESETS_FLUXO = {
    "salao": (),                                           # ramo do salão: os tipos (cabelo, unhas…) vêm do mooduo_salao
    "barbearia": (),                                       # ramo da barbearia: os tipos (corte, barba…) vêm do mooduo_barbearia
    # "oficina": vem do mooduo_oficina (sem o módulo instalado, o ramo oficina não existe)
    "assistencia": (
        (("recebido", "Recebido", "#245c9a", ""), ("diagnostico", "Em diagnóstico", "#245c9a", ""),
         ("aguardando", "Aguardando aprovação", "#9a6b00", "aguarda"), ("aprovada", "Aprovada", "#0b6b57", "aprova"),
         ("reparo", "Em reparo", "#245c9a", ""), ("pronta", "Pronta para retirada", "#0b6b57", ""),
         ("recusada", "Recusada", "#9b2c2c", "recusa")),
        (("recebido", "diagnostico"), ("diagnostico", "aguardando"), ("aguardando", "aprovada"),
         ("aguardando", "recusada"), ("recusada", "diagnostico"), ("aprovada", "reparo"), ("reparo", "pronta")),
    ),
    "petshop": (
        (("agendado", "Agendado", "#245c9a", ""), ("chegou", "Chegou", "#9a6b00", ""),
         ("atendimento", "Em atendimento", "#245c9a", ""), ("pronto", "Pronto", "#0b6b57", "")),
        (("agendado", "chegou"), ("chegou", "atendimento"), ("atendimento", "pronto")),
    ),
}


CONCLUI = {"assistencia_pronta", "petshop_pronto"}   # situações que concluem (se o tipo fatura sozinho)


def _criar_fluxo(env, tipo) -> None:
    situacoes, transicoes = PRESETS_FLUXO.get(tipo.codigo, ((), ()))
    S_, T_ = env["svc.situacao"], env["svc.transicao"]
    ids = {}
    for i, (curto, nome, cor, flag) in enumerate(situacoes, start=1):
        from .mensagens import MENSAGENS_PRESET

        codigo_sit = f"{tipo.codigo}_{curto}"
        sit = S_.create({"codigo": codigo_sit, "nome": nome, "fase": "aberta", "cor": cor, "sequencia": i * 10,
                         "tipo_id": tipo.id, "aguarda_aprovacao": flag == "aguarda", "ao_aprovar": flag == "aprova",
                         "ao_recusar": flag == "recusa", "ao_concluir": codigo_sit in CONCLUI,
                         "notifica_cliente": codigo_sit in MENSAGENS_PRESET,
                         "mensagem": MENSAGENS_PRESET.get(codigo_sit)})
        ids[curto] = sit.id
    for a, b in transicoes:
        T_.create({"origem_id": ids[a], "destino_id": ids[b]})


PRESET_AGENDA = {"assistencia": (False, None), "petshop": (True, 45)}
# vários técnicos, apontamento de horas, assinatura obrigatória, foto obrigatória
PRESET_EXECUCAO = {"assistencia": (False, True, True, False),
                   "petshop": (False, False, False, False)}


# Ramos de atendimento com agenda e comanda, sem veículo, equipamento nem ativo (cabelo, unhas, barba): o formulário não pede
# defeito nem veículo e os textos falam em "atendimento".
RAMOS_ATENDIMENTO = ("salao", "barbearia")

# Campos da OS que são de oficina, assistência ou pet: o salão e a barbearia não os usam, então ficam fora do
# "Agrupar por", do filtro personalizado, da busca por campo e da exportação da lista de atendimentos.
CAMPOS_FORA_ATENDIMENTO = frozenset({
    "veiculo_id", "atende", "ativo_id", "equipamento_id", "equipamento", "equipamento_inativado", "marca", "fabricante",
    "revenda", "numero_serie", "ano", "modelo", "placa", "renavam", "selo", "inmetro", "quilometragem", "horas",
    "tempo_gasto", "laudo", "solucao", "numero_industria", "servico_campo", "nf_numero", "nf_emissao", "dados_adicionais",
    "atributos", "observacoes_pet", "exame_clinico", "peso_consulta", "temperatura", "diagnostico", "prescricao",
    "retorno_em"})


# Ramo → funções que criam os tipos do ramo (cada módulo de segmento registra o seu, sem o Serviços conhecer o módulo).
GARANTIDORES_RAMO: dict[str, list] = {}

# Ganchos da OS para os módulos de ramo, chamados ao gravar a OS aberta:
# PREPARADORES_ORDEM(env, vals, rec) antes de conferir o cliente (ex.: copiar os dados do veículo e o dono dele);
# CONFERIDORES_ORDEM(env, vals, rec, atende) junto das outras conferências (ex.: "informe o veículo").
PREPARADORES_ORDEM: list = []
CONFERIDORES_ORDEM: list = []


def ramo(env) -> str:
    """Ramo de serviços da empresa (configuração Tipo de atendimento): oficina, assistencia, petshop ou vazio."""
    try:
        v = get_value(env, "servicos.tipo_padrao")
    except Exception:  # noqa: BLE001 — configuração ainda não carregada
        return ""
    v = (v or "").strip()
    return v if v in PRESETS_FLUXO else ""


# Pet shop: o texto que o sistema escreve (linha do tempo, avisos, mensagens ao tutor) fala em "atendimento", não em "OS".
_PET_TERMOS = (
    ("a sua OS", "o seu atendimento"), ("A sua OS", "O seu atendimento"), ("sua OS", "seu atendimento"),
    ("uma OS", "um atendimento"), ("Uma OS", "Um atendimento"), ("Esta OS", "Este atendimento"), ("Essa OS", "Esse atendimento"), ("esta OS", "este atendimento"),
    ("essa OS", "esse atendimento"), ("Da OS", "Do atendimento"), ("da OS", "do atendimento"),
    ("Na OS", "No atendimento"), ("na OS", "no atendimento"), ("Pela OS", "Pelo atendimento"),
    ("pela OS", "pelo atendimento"), ("à OS", "ao atendimento"), ("A OS", "O atendimento"), ("a OS", "o atendimento"),
    ("das OS", "dos atendimentos"), ("As OS", "Os atendimentos"), ("as OS", "os atendimentos"),
    ("Ordem de serviço", "Atendimento"), ("ordem de serviço", "atendimento"),
)
_PET_MASCULINO = {"fechada": "fechado", "cancelada": "cancelado", "aberta": "aberto", "reaberta": "reaberto",
                  "recebida": "recebido", "pronta": "pronto", "enviada": "enviado", "aprovada": "aprovado"}


def termos_do_ramo(texto: str, ramo_atual: str) -> str:
    """No pet shop, "OS" vira "atendimento" nos textos que o sistema gera (o número "OS/2026/…" não muda)."""
    if ramo_atual not in ("petshop", "salao", "barbearia") or not texto:
        return texto
    import re

    t = texto
    for de, para in _PET_TERMOS:
        t = re.sub(rf"(?<![\w/]){re.escape(de)}(?![\w/])", para, t)
    t = re.sub(r"(?<![\w/])OS(?![\w/])", "atendimento", t)
    if "tendimento" in t:                                  # "atendimento fechada" → "atendimento fechado"
        t = re.sub(r"\b(" + "|".join(_PET_MASCULINO) + r")\b", lambda m: _PET_MASCULINO[m.group(1)], t)
    t = t.replace("voltou a aberto", "voltou a ficar aberto")
    return t[0].upper() + t[1:] if texto[0].isupper() else t


def tipo_do_ramo(env):
    """O tipo de atendimento que o ramo da empresa usa por padrão, ou nada."""
    codigo = ramo(env)
    if not codigo:
        return None
    return env["svc.tipo"].search(Filter.and_(Filter.eq("codigo", codigo), Filter.eq("ativo", True)), limit=1) or None


# Menus que cada ramo não usa (o ramo vazio mostra tudo, como antes da configuração).
# A oficina (mooduo_oficina) registra o ramo dela aqui. Os veículos ficam no aplicativo Oficina; os rótulos de veículo
# continuam nas listas para menus antigos ou personalizados que ainda os tenham.
_VEICULOS = {"Veículos", "Modelos de veículo", "Marcas de veículo", "Fabricantes de veículo"}
MENUS_FORA = {
    "assistencia": _VEICULOS | {"Agenda", "Agendamentos", "Recursos da agenda"},
    "petshop": _VEICULOS | {"Equipamentos"},
    "salao": _VEICULOS | {"Equipamentos"},
    "barbearia": _VEICULOS | {"Equipamentos"},
}


def menus_do_ramo(menus: list, codigo: str) -> list:
    fora = MENUS_FORA.get(codigo)
    if not fora:
        return menus
    out = []
    for label, href in menus:
        if isinstance(href, (list, tuple)):
            sub = [m for m in href if m[0] not in fora]
            if sub:
                out.append((label, sub))
        elif label not in fora:
            out.append((label, href))
    return out


def _criar_preset(env, codigo: str) -> None:
    """Cria o tipo de ativo, o tipo de atendimento e o fluxo do ramo, se ainda não existirem."""
    Tipo, Ativo, Atr = env["svc.tipo"], env["svc.ativo_tipo"], env["svc.ativo_atributo"]
    linha = next((x for x in PRESETS_TIPO if x[0] == codigo), None)
    if linha is None or Tipo.search_count(Filter.eq("codigo", codigo)):
        return
    _cod, nome, ativo_cod, exige, check, aprov, validade, baixa, comis, prazo = linha
    ativo_tipo = Ativo.search(Filter.eq("codigo", ativo_cod), limit=1)
    if not ativo_tipo:
        _c, a_nome, rotulo, atributos = next(x for x in PRESETS_ATIVO if x[0] == ativo_cod)
        ativo_tipo = Ativo.create({"codigo": ativo_cod, "nome": a_nome, "identificador_rotulo": rotulo, "shared": True})
        for i, (chave, rot, tipo, obrig, opcoes) in enumerate(atributos, start=1):
            Atr.create({"tipo_id": ativo_tipo.id, "sequencia": i * 10, "chave": chave, "rotulo": rot, "tipo": tipo,
                        "obrigatorio": obrig, "opcoes": opcoes or None, "shared": True})
    tipo = Tipo.create({"codigo": codigo, "nome": nome, "tipo_ativo_id": ativo_tipo.id, "exige_ativo": exige,
                        "exige_checklist": check, "exige_aprovacao": aprov, "validade_orcamento_dias": validade,
                        "baixa_estoque": baixa, "usa_comissao": comis, "prazo_dias": prazo,
                        "usa_agenda": PRESET_AGENDA[codigo][0], "duracao_min": PRESET_AGENDA[codigo][1],
                        "multi_tecnico": PRESET_EXECUCAO[codigo][0], "usa_apontamento": PRESET_EXECUCAO[codigo][1],
                        "exige_assinatura": PRESET_EXECUCAO[codigo][2], "exige_anexo": PRESET_EXECUCAO[codigo][3]})
    _criar_fluxo(env, tipo)


def garantir_tipos(env) -> None:
    """Cria o tipo de atendimento do ramo da empresa (ou os três, enquanto o ramo não estiver definido).

    O usuário edita ou desativa depois. Quem já tinha tipo pronto sem as situações recebe o fluxo dele.
    """
    if env.company_id is None:
        return
    escolhido = ramo(env)
    # "Vazio" é a empresa sem cadastro próprio. Os tipos de ativo dos presets são compartilhados (company_id nulo):
    # os que outra empresa do banco já criou não contam, senão a empresa nova ficava sem nenhum tipo de atendimento.
    vazio = not env["svc.tipo"].search_count(Filter.TRUE) and not env["svc.ativo_tipo"].search_count(
        Filter.eq("company_id", env.company_id))
    if escolhido:
        _criar_preset(env, escolhido)                      # a escolha da empresa vale mesmo com outros cadastros
        for garantir in GARANTIDORES_RAMO.get(escolhido, ()):
            garantir(env)
    elif vazio:
        for codigo in PRESETS_FLUXO:
            _criar_preset(env, codigo)
    for codigo in PRESETS_FLUXO:                           # tipo pronto de antes do fluxo: traz as situações dele
        tipo = env["svc.tipo"].search(Filter.eq("codigo", codigo), limit=1)
        if tipo and not env["svc.situacao"].search_count(Filter.eq("tipo_id", tipo.id)):
            _criar_fluxo(env, tipo)


def definicoes_do_tipo(env, tipo_id) -> list[dict]:
    """Atributos do tipo de ativo, na ordem, prontos para a tela e para validar."""
    if not tipo_id:
        return []
    out = []
    for a in env["svc.ativo_atributo"].search(Filter.eq("tipo_id", tipo_id), order="sequencia, id", limit=200):
        opcoes = [x.strip() for x in (a.opcoes or "").split(",") if x.strip()] if a.tipo == "selecao" else []
        out.append({"chave": a.chave, "rotulo": a.rotulo, "tipo": a.tipo, "obrigatorio": bool(a.obrigatorio), "opcoes": opcoes})
    return out


def _valor_atributo(d: dict, bruto):
    """Valor do atributo conforme o tipo; vazio vira None. Erro de formato vira OsErro."""
    if bruto in (None, ""):
        return None
    if d["tipo"] == "sim_nao":
        return bool(bruto) and str(bruto).lower() not in ("0", "false", "nao", "não")
    texto = str(bruto).strip()
    if d["tipo"] == "numero":
        try:
            return str(Decimal(texto.replace(",", ".")))
        except Exception:  # noqa: BLE001
            raise OsErro(f"{d['rotulo']}: informe um número.") from None
    if d["tipo"] == "data":
        try:
            return dt.date.fromisoformat(texto).isoformat()
        except ValueError:
            raise OsErro(f"{d['rotulo']}: informe uma data válida.") from None
    if d["tipo"] == "selecao" and texto not in d["opcoes"]:
        raise OsErro(f"{d['rotulo']}: escolha uma das opções ({', '.join(d['opcoes'])}).")
    return texto


def validar_atributos(defs: list[dict], bruto: dict | None, exigir: bool = True) -> dict:
    """Só as chaves que o tipo declara, no formato certo. Obrigatórios faltando viram erro quando ``exigir``."""
    bruto = bruto or {}
    out = {}
    for d in defs:
        v = _valor_atributo(d, bruto.get(d["chave"]))
        if v is None or v is False and d["tipo"] != "sim_nao":
            if exigir and d["obrigatorio"]:
                raise OsErro(f"{d['rotulo']}: preencha este campo.")
            continue
        out[d["chave"]] = v
    return out


def preparar_ativo(model, vals, rec):
    """O identificador e os atributos seguem o tipo de ativo escolhido."""
    env = model.env
    tipo_id = vals.get("tipo_id", rec.tipo_id if rec else None)
    if "atributos" in vals or ("tipo_id" in vals and rec is None):
        defs = definicoes_do_tipo(env, tipo_id)
        bruto = vals.get("atributos") if isinstance(vals.get("atributos"), dict) else (rec.atributos if rec else None)
        # na criação pela tela os atributos só aparecem depois de salvar o tipo: obrigatório vale ao editar
        vals["atributos"] = validar_atributos(defs, bruto, exigir=bool(rec) or bool(bruto))
    return vals


def tipo_da_os(env, vals, rec):
    tid = vals.get("tipo_id", rec.tipo_id if rec else None)
    if not tid and not rec:                                # OS nova sem tipo: vale o ramo da empresa
        padrao = tipo_do_ramo(env)
        if padrao:
            vals["tipo_id"] = padrao.id
            return padrao
    return env["svc.tipo"].browse([tid]) if tid else None


_LIVRE = {"ligado": False}


@contextlib.contextmanager
def _transicao_livre():
    """Mudanças feitas pelo sistema (aprovação do cliente) não passam pela tabela de transições."""
    antes = _LIVRE["ligado"]
    _LIVRE["ligado"] = True
    try:
        yield
    finally:
        _LIVRE["ligado"] = antes


def registrar_evento(env, ordem_id, tipo: str, descricao: str) -> None:
    usuario = None
    try:
        if env.user_id:
            linha = env.conn.execute("SELECT nome FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
            usuario = linha[0] if linha else None
    except Exception:  # noqa: BLE001 — a linha do tempo nunca derruba a OS
        usuario = None
    descricao = termos_do_ramo(descricao, ramo(env))
    evento = env["svc.evento"]
    valores = {"ordem_id": ordem_id, "quando": clock.now(), "tipo": tipo, "descricao": descricao,
               "usuario": usuario}
    from mooduo.orm.operacoes import modo_lab

    if env.user_id is not None and modo_lab(env.conn):
        # Somente esta rotina interna fornece autor e horário e grava o histórico.
        # Mantém ACL, preparação ORM, RLS e os ganchos nativos de espelhamento.
        env.acesso.exigir("svc.evento", "create")
        evento._create_batch_vals([valores], evento_nativo=True)
    else:
        evento.create(valores)


def destinos(env, situacao_id) -> list:
    """Situações para onde a atual pode ir (vazio: sem restrição)."""
    if not situacao_id:
        return []
    ids = [t.destino_id for t in env["svc.transicao"].search(Filter.eq("origem_id", situacao_id), limit=100)]
    if not ids:
        return []
    return [x for x in env["svc.situacao"].search(Filter.in_("id", ids), order="sequencia, nome", limit=100) if x.ativo]


def _conferir_transicao(env, rec, nova_id) -> None:
    if _LIVRE["ligado"] or not rec or not rec.situacao_id or rec.situacao_id == nova_id:
        return
    destino_sit = env["svc.situacao"].browse([nova_id])
    if not destino_sit or not destino_sit.tipo_id:                 # situações gerais (receber, cancelar, reabrir) não têm trilho
        return
    permitidas = destinos(env, rec.situacao_id)
    if permitidas and nova_id not in {x.id for x in permitidas}:
        atual = env["svc.situacao"].browse([rec.situacao_id]).nome
        raise OsErro(f"Da situação {atual} a OS só pode ir para: {', '.join(x.nome for x in permitidas)}.")


def situacao_inicial(env, tipo):
    """Primeira situação do tipo (a de menor ordem), ou a "aberta" padrão."""
    if tipo:
        achou = env["svc.situacao"].search(Filter.and_(Filter.eq("tipo_id", tipo.id), Filter.eq("ativo", True)),
                                           order="sequencia, nome", limit=1)
        if achou:
            return achou
    return situacao(env, "aberta")


def _situacao_com_marca(env, tipo, marca: str):
    if not tipo:
        return None
    return env["svc.situacao"].search(
        Filter.and_(Filter.eq("tipo_id", tipo.id), Filter.eq("ativo", True), Filter.eq(marca, True)), limit=1) or None


def mudar_situacao(env, ordem, situacao_id):
    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    nova = env["svc.situacao"].browse([situacao_id])
    if not nova or not nova.ativo:
        raise OsErro("Situação não encontrada.")
    ordem.write({"situacao_id": nova.id})
    return env["svc.ordem"].browse([ordem.id])


def aprovada(env, ordem) -> bool:
    """O cliente aprovou o orçamento neste valor? Se a OS mudou de valor depois, precisa aprovar de novo."""
    for a in env["svc.aprovacao"].search(Filter.and_(Filter.eq("ordem_id", ordem.id), Filter.eq("estado", "aprovado")),
                                         limit=20):
        if a.total is None or Decimal(str(a.total)) == Decimal(str(ordem.total or 0)):
            return True
    return False


def pedir_aprovacao(env, ordem):
    """Gera o link do orçamento para o cliente aprovar e leva a OS para "Aguardando aprovação"."""
    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    tipo = _tipo_da_ordem(env, ordem)
    if not tipo or not tipo.exige_aprovacao:
        raise OsErro("Este tipo de atendimento não pede aprovação do cliente.")
    if not _itens(env, ordem):
        raise OsErro("Inclua peça ou serviço antes de pedir a aprovação.")
    for a in env["svc.aprovacao"].search(Filter.and_(Filter.eq("ordem_id", ordem.id), Filter.eq("estado", "pendente")),
                                         limit=50):
        a.write({"estado": "cancelado"})
    hoje = _hoje(env)
    validade = hoje + dt.timedelta(days=int(tipo.validade_orcamento_dias)) if tipo.validade_orcamento_dias else None
    ap = env["svc.aprovacao"].create({
        "ordem_id": ordem.id, "token": secrets.token_urlsafe(24), "estado": "pendente", "criada_em": clock.now(),
        "validade": validade, "total": ordem.total})
    vals = {"orcamento_enviado": True}
    sit = _situacao_com_marca(env, tipo, "aguarda_aprovacao")
    if sit:
        vals["situacao_id"] = sit.id
    with _transicao_livre():
        ordem.write(vals)
    registrar_evento(env, ordem.id, "aprovacao", "Orçamento enviado ao cliente para aprovação"
                     + (f" (vale até {validade:%d/%m/%Y})" if validade else ""))
    from .mensagens import avisar_aprovacao

    avisar_aprovacao(env, env["svc.ordem"].browse([ordem.id]), ap)
    return env["svc.aprovacao"].browse([ap.id])


def responder_aprovacao(env, token: str, aprovar: bool, nome: str = "", obs: str = ""):
    """Resposta do cliente pelo link público. Erros viram mensagem para ele."""
    ap = env["svc.aprovacao"].search(Filter.eq("token", token), limit=1)
    if not ap:
        raise OsErro("Este link não existe mais.")
    if ap.estado != "pendente":
        raise OsErro({"aprovado": "Este orçamento já foi aprovado.", "recusado": "Este orçamento já foi recusado.",
                      "cancelado": "Este link foi substituído por um mais novo. Peça o link atual ao atendente."}[ap.estado])
    ordem = env["svc.ordem"].browse([ap.ordem_id])
    if ap.validade and _hoje(env) > ap.validade:
        raise OsErro("O prazo para responder este orçamento terminou. Peça um novo ao atendente.")
    if ap.total is not None and Decimal(str(ap.total)) != Decimal(str(ordem.total or 0)):
        raise OsErro("O orçamento mudou depois do envio. Peça o link atualizado ao atendente.")
    nome = (nome or "").strip()
    if aprovar and not nome:
        raise OsErro("Informe o seu nome para aprovar.")
    ap.write({"estado": "aprovado" if aprovar else "recusado", "respondido_em": clock.now(),
              "resposta_nome": nome or None, "resposta_obs": (obs or "").strip() or None})
    tipo = _tipo_da_ordem(env, ordem)
    sit = _situacao_com_marca(env, tipo, "ao_aprovar" if aprovar else "ao_recusar")
    if sit and ordem.estado == "aberta":
        with _transicao_livre():
            ordem.write({"situacao_id": sit.id})
    registrar_evento(env, ordem.id, "aprovacao", ("Orçamento aprovado" if aprovar else "Orçamento recusado")
                     + (f" por {nome}" if nome else ""))
    return env["svc.aprovacao"].browse([ap.id])


def garantir_situacoes(env) -> None:
    """As quatro situações da consulta. A cor pode ser trocada no cadastro."""
    Situacao = env["svc.situacao"]
    for codigo, nome, fase, cor, seq in SITUACOES:
        achou = Situacao.search(Filter.eq("codigo", codigo), limit=1)
        if not achou:
            Situacao.create({"codigo": codigo, "nome": nome, "fase": fase, "cor": cor, "sequencia": seq})


def situacao(env, codigo: str):
    garantir_situacoes(env)
    rec = env["svc.situacao"].search(Filter.eq("codigo", codigo), limit=1)
    if not rec:
        raise OsErro("A situação da OS não está cadastrada.")
    return rec


def _documento(pessoa) -> str:
    for campo in ("cpf_cnpj", "cnpj", "cpf"):
        doc = getattr(pessoa, campo, None) or ""
        if str(doc).strip():
            return str(doc).strip()
    return ""


def _precadastro(pessoa) -> bool:
    return not _documento(pessoa)


def _conferir_cliente(env, pessoa) -> None:
    if not pessoa:
        raise OsErro("Informe o cliente.")
    if _precadastro(pessoa) and not _cfg_bool(env, "servicos.permite_precadastro", True):
        raise OsErro("Pré-cadastro não entra na OS. Complete o CPF ou o CNPJ, ou ligue essa opção em Serviços.")


def _conferir_forma(env, pessoa, forma_id) -> None:
    if not forma_id or not pessoa or not _precadastro(pessoa):
        return
    if _cfg_bool(env, "servicos.permite_precadastro", True):
        return
    forma = env["pgto.forma"].browse([forma_id])
    if forma and (forma.tipo or "") in ESPECIAIS:
        raise OsErro("Pré-cadastro não usa crediário, cheque, boleto nem cartão de crédito.")


def _endereco(pessoa) -> str:
    rua = " ".join(x for x in (getattr(pessoa, "logradouro", None), getattr(pessoa, "numero", None)) if x)
    return " · ".join(x for x in (rua, getattr(pessoa, "bairro", None), getattr(pessoa, "cidade", None),
                                  getattr(pessoa, "estado", None)) if x)


def _data(v):
    if v in (None, ""):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def periodo(request, env):
    """Período da consulta: data de entrada ou data da situação. env entra para a mesma assinatura dos outros domínios."""
    del env
    de = _data(request.query_params.get("de"))
    ate = _data(request.query_params.get("ate"))
    campo = "data_situacao" if request.query_params.get("qual") == "situacao" else "data_entrada"
    nodes = []
    if de:
        nodes.append(Filter.ge(campo, de))
    if ate:
        nodes.append(Filter.le(campo, ate))
    return Filter.and_(*nodes) if nodes else Filter.TRUE


def preparar_ordem(model, vals, rec):
    """Número, prazos, cliente, equipamento e o teto de desconto. OS fechada só muda pelo recebimento."""
    env = model.env
    if rec and rec.estado != "aberta" and not set(vals) <= {
            "estado", "situacao_id", "data_situacao", "venda_id", "movimento_id", "estoque_baixado",
            "equipamento_inativado", "orcamento_enviado", "tem_peca", "tem_servico"}:
        raise OsErro("Esta OS está fechada ou cancelada. Reabra para alterar.")
    if rec and rec.estado != "aberta":
        return vals

    hoje = _hoje(env)
    tipo = tipo_da_os(env, vals, rec)
    if not rec and ramo(env) in RAMOS_ATENDIMENTO and (vals.get("atende") or "veiculo") in ("veiculo", "equipamento"):
        # salão e barbearia não têm veículo nem equipamento: o formulário antigo mandava "veiculo" e a OS não abria
        vals["atende"] = "ativo" if (vals.get("ativo_id") or (tipo and tipo.tipo_ativo_id)) else "nenhum"
    elif tipo and not rec and "atende" not in vals:          # o tipo define o que a OS atende
        vals["atende"] = "ativo" if (tipo.tipo_ativo_id or vals.get("ativo_id")) else "nenhum"
    if not rec and not vals.get("nome"):
        vals["nome"] = _proximo(env, "svc.ordem", "OS", hoje, codigo="svc.ordem", empresa=vals.get("company_id"))
    if not vals.get("data_entrada") and not (rec and rec.data_entrada):
        vals["data_entrada"] = hoje
    entrada = _data(vals.get("data_entrada")) or (_data(rec.data_entrada) if rec else None) or hoje
    if "previsao_entrega" not in vals and not (rec and rec.previsao_entrega):
        try:
            dias = int(get_value(env, "servicos.prazo_padrao") or 0)
        except Exception:  # noqa: BLE001
            dias = 3
        if tipo and tipo.prazo_dias is not None:
            dias = int(tipo.prazo_dias)
        vals["previsao_entrega"] = entrada + dt.timedelta(days=max(dias, 0))
    if not rec and not vals.get("data_situacao"):
        vals["data_situacao"] = hoje

    equip_id = vals.get("equipamento_id", rec.equipamento_id if rec else None)
    for preparar in PREPARADORES_ORDEM:                    # módulos de ramo (a oficina copia os dados do veículo)
        preparar(env, vals, rec)
    if vals.get("ativo_id"):
        ativo = env["svc.ativo"].browse([vals["ativo_id"]])
        if ativo:
            for origem, destino in (("nome", "equipamento"), ("modelo", "modelo"), ("marca", "marca"), ("ano", "ano"),
                                    ("identificador", "numero_serie"), ("observacao", "dados_adicionais")):
                if not vals.get(destino) and not (rec and getattr(rec, destino, None)):
                    valor = getattr(ativo, origem, None)
                    if valor not in (None, ""):
                        vals[destino] = valor
            if "atributos" not in vals:
                vals["atributos"] = dict(ativo.atributos or {})
            if not vals.get("parceiro_id") and not (rec and rec.parceiro_id) and ativo.cliente_id:
                vals["parceiro_id"] = ativo.cliente_id
    if vals.get("equipamento_id"):
        equip = env["svc.equipamento"].browse([vals["equipamento_id"]])
        if equip:
            for origem, destino in _COPIA_EQUIPAMENTO:
                if not vals.get(destino) and not (rec and getattr(rec, destino, None)):
                    valor = getattr(equip, origem, None)
                    if valor not in (None, ""):
                        vals[destino] = valor
            if not vals.get("parceiro_id") and not (rec and rec.parceiro_id) and equip.cliente_id:
                vals["parceiro_id"] = equip.cliente_id

    parceiro_id = vals.get("parceiro_id", rec.parceiro_id if rec else None)
    if not rec and not parceiro_id:
        raise OsErro("Informe o cliente.")
    if not rec and not (vals.get("defeito") or "").strip():
        if ramo(env) not in RAMOS_ATENDIMENTO:
            raise OsErro("Informe o defeito reclamado.")
        vals["defeito"] = (tipo.nome if tipo else None) or "Atendimento"      # salão e barbearia: a observação é opcional
    if parceiro_id and ("parceiro_id" in vals or not rec):
        pessoa = env["core.parceiro"].browse([parceiro_id])
        _conferir_cliente(env, pessoa)
        if pessoa:
            vals["cliente_nome"] = pessoa.display_name
            vals["endereco"] = _endereco(pessoa) or None
    _conferir_forma(env, env["core.parceiro"].browse([parceiro_id]) if parceiro_id else None,
                    vals.get("forma_pagamento_id", rec.forma_pagamento_id if rec else None))

    if not vals.get("situacao_id") and not (rec and rec.situacao_id):
        vals["situacao_id"] = situacao_inicial(env, tipo).id
    if vals.get("situacao_id") and (not rec or rec.situacao_id != vals["situacao_id"]):
        _conferir_transicao(env, rec, vals["situacao_id"])
        sit = env["svc.situacao"].browse([vals["situacao_id"]])
        if sit and sit.fase != "aberta" and "estado" not in vals:
            raise OsErro("Fechar ou cancelar a OS é pelo recebimento ou pelo cancelamento.")
        if sit and "estado" not in vals:
            vals["estado"] = sit.fase
        vals["data_situacao"] = hoje

    atende = vals.get("atende", rec.atende if rec else None) or "nenhum"
    ativo_os = vals.get("ativo_id", rec.ativo_id if rec else None)
    if atende == "ativo" and tipo and tipo.exige_ativo and not ativo_os and (not rec or "ativo_id" in vals or "atende" in vals):
        nome_ativo = (tipo.tipo_ativo_id and env["svc.ativo_tipo"].browse([tipo.tipo_ativo_id]).nome) or "ativo"
        raise OsErro(f"Neste tipo de atendimento, informe o {nome_ativo.lower()}.")
    for conferir in CONFERIDORES_ORDEM:                    # módulos de ramo (a oficina exige o veículo na OS do veículo)
        conferir(env, vals, rec, atende)
    if _cfg_bool(env, "servicos.equipamento_do_cadastro", False) and atende == "equipamento" and not equip_id and (not rec or "equipamento_id" in vals):
        raise OsErro("Escolha o equipamento no cadastro da ordem de serviço.")
    if vals.get("funcionario_id"):
        func = env["core.parceiro"].browse([vals["funcionario_id"]])
        if not func or not func.ativo or not func.eh_funcionario:
            raise OsErro("O funcionário precisa estar ativo e com a marca de funcionário.")

    for tipo, campo in (("peca", "desconto_peca"), ("servico", "desconto_servico")):
        if campo in vals:
            pct = _pct(vals.get(campo))
            teto = _teto(env, tipo)
            if pct > teto:
                nome = "peça" if tipo == "peca" else "serviço"
                raise OsErro(f"O desconto de {nome} passa do máximo configurado ({teto}%).")
            # Limite do usuário, já somado ao desconto dos itens existentes da OS.
            desc_itens = [ZERO]
            if rec:
                desc_itens += [_pct(it.desconto) for it in _itens(env, rec)
                               if (it.tipo == "servico") == (tipo == "servico")]
            antigo = _pct(getattr(rec, campo, 0)) if rec else ZERO
            checar_limite_desconto(
                env, max(_desconto_efetivo(d, pct) for d in desc_itens),
                anterior=max(_desconto_efetivo(d, antigo) for d in desc_itens))
    return vals


def _produto_por_codigo(env, codigo):
    texto = (codigo or "").strip()
    if not texto or "core.produto" not in env:
        return None
    campos = [c for c in ("sku", "gtin", "codigo_empresa", "codigo_original", "codigo_fornecedor")
              if c in env["core.produto"]._fields]
    if not campos:
        return None
    dom = Filter.or_(*[Filter.ilike(c, texto) for c in campos])
    for prod in env["core.produto"].search(dom, limit=20):
        row = prod._records[0]
        if any(str(row.get(c) or "").casefold() == texto.casefold() for c in campos):
            return prod
    return None


def _tipo_do_produto(env, prod) -> str:
    """Tipo do item da OS conforme o tipo do cadastro do produto: 09 é serviço, 00 e os demais são peça."""
    if getattr(prod, "mao_de_obra", False):
        return "servico"
    tid = getattr(prod, "tipo_produto", None)
    if tid and "catalogo.tipo_produto" in env:
        t = env["catalogo.tipo_produto"].browse([tid])
        if t and t.codigo == "09":
            return "servico"
    return "peca"


def garantir_servico_padrao(env) -> None:
    """Cadastro padrão "Serviços" (tipo 09), pronto para usar nos itens de serviço da OS. Criado uma vez por empresa."""
    if env.company_id is None or "core.produto" not in env:
        return
    P = env["core.produto"]
    if P.search_count(Filter.eq("sku", "SERVICOS")) > 0:
        return
    vals = {"sku": "SERVICOS", "nome": "Serviços", "preco_base": 0}
    if "mao_de_obra" in P._fields:
        vals["mao_de_obra"] = True
    if "catalogo.tipo_produto" in env and "tipo_produto" in P._fields:
        t = env["catalogo.tipo_produto"].search(Filter.and_(Filter.eq("codigo", "09"), Filter.is_null("company_id")), limit=1)
        if t:
            vals["tipo_produto"] = t.id
    P.create(vals)


def _subtotal_item(quantidade, preco, desconto) -> Decimal:
    desc = _pct(desconto)
    bruto = _pct(quantidade) * _pct(preco) * (Decimal("1") - desc / Decimal("100"))
    return bruto.quantize(CENT, ROUND_HALF_UP)


def preparar_item(model, vals, rec):
    env = model.env
    ordem_id = vals.get("ordem_id") or (rec.ordem_id if rec else None)
    ordem = env["svc.ordem"].browse([ordem_id]) if ordem_id else None
    if ordem and ordem.estado != "aberta":
        raise OsErro("A OS fechada ou cancelada não aceita alteração de item. Reabra primeiro.")
    from .acesso import CAMPOS_COMISSAO_ITEM, conferir_comissao

    conferir_comissao(env, vals, rec, CAMPOS_COMISSAO_ITEM)       # salão: comissão só o gerente ou o administrador grava

    if not vals.get("produto_id") and vals.get("codigo"):
        achou = _produto_por_codigo(env, vals["codigo"])
        if achou:
            vals["produto_id"] = achou.id
    prod = None
    if vals.get("produto_id"):
        prod = env["core.produto"].browse([vals["produto_id"]])
    if prod:
        if not vals.get("descricao") and not (rec and rec.descricao):
            vals["descricao"] = prod.nome
        trocou = bool(vals.get("produto_id")) and (not rec or str(vals["produto_id"]) != str(rec.produto_id or ""))
        if trocou and "codigo" in vals and not str(vals.get("codigo") or "").strip():
            vals.pop("codigo")                                  # campo em branco vindo da tela: o produto preenche
        if not vals.get("codigo") and (trocou or not (rec and rec.codigo)):
            vals["codigo"] = getattr(prod, "gtin", None) or prod.sku    # código de barras; sem ele, o código do sistema
        if not vals.get("preco_unitario") and not (rec and rec.preco_unitario):
            vals["preco_unitario"] = getattr(prod, "preco_base", None) or 0
        if not vals.get("quantidade") and not (rec and rec.quantidade):
            vals["quantidade"] = 1
        if not vals.get("localizacao") and not (rec and rec.localizacao):
            vals["localizacao"] = getattr(prod, "localizacao", None)
        derivado = _tipo_do_produto(env, prod)
        # cadastro 09 (Serviço) ou mão de obra é serviço, mesmo que a tela mande o padrão "Peça" da linha nova
        if trocou or (not rec and ("tipo" not in vals or derivado == "servico")):
            vals["tipo"] = derivado
    if not vals.get("tipo") and not (rec and rec.tipo):
        vals["tipo"] = "peca"

    tipo = vals.get("tipo") or (rec.tipo if rec else "peca")
    qtd = vals.get("quantidade", rec.quantidade if rec else 0)
    preco = vals.get("preco_unitario", rec.preco_unitario if rec else 0)
    desc = vals.get("desconto", rec.desconto if rec else 0)
    header = _pct(getattr(ordem, "desconto_peca" if tipo != "servico" else "desconto_servico", 0) if ordem else 0)
    efetivo = _desconto_efetivo(desc, header)
    teto = _teto(env, "servico" if tipo == "servico" else "peca")
    if efetivo > teto:
        nome = "serviço" if tipo == "servico" else "peça"
        raise OsErro(f"O desconto de {nome} passa do máximo configurado ({teto}%).")
    # Limite do usuário sobre o desconto efetivo (item + cabeçalho); desconto antigo não trava.
    checar_limite_desconto(
        env, efetivo,
        anterior=_desconto_efetivo(rec.desconto if rec else 0, header))
    vals["subtotal"] = _subtotal_item(qtd, preco, desc)
    if "comissao_percentual" in vals or "subtotal" in vals:
        pct = _pct(vals.get("comissao_percentual", rec.comissao_percentual if rec else 0))
        vals["comissao_valor"] = _dinheiro(_pct(vals["subtotal"]) * pct / Decimal("100"))
    return vals


def _exigir_aberta(ordem) -> None:
    if not ordem:
        raise OsErro("OS não encontrada nesta empresa.")
    if ordem.estado != "aberta":
        raise OsErro("Esta OS já está fechada ou cancelada.")


def _itens(env, ordem):
    return list(env["svc.item"].search(Filter.eq("ordem_id", ordem.id), order="sequencia, id"))


def enviar(env, ordem):
    """Fecha a tela de orçamento: a OS segue aberta, em execução."""
    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    if not _itens(env, ordem):
        raise OsErro("Inclua peça ou serviço antes de enviar a OS.")
    if ordem.tipo_id:                                      # o fluxo do tipo manda na situação
        ordem.write({"orcamento_enviado": True})
        registrar_evento(env, ordem.id, "orcamento", "Orçamento enviado")
    else:
        ordem.write({"orcamento_enviado": True, "situacao_id": situacao(env, "execucao").id, "estado": "aberta"})
    return env["svc.ordem"].browse([ordem.id])


def abrir_checklist(env, ordem):
    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    from .checklist_dados import garantir_padroes

    garantir_padroes(env)                                  # empresa nova: traz o checklist padrão
    ja = {c.checklist_id for c in env["svc.ordem_check"].search(Filter.eq("ordem_id", ordem.id)) if c.checklist_id}
    novos = []
    from .checklist_dados import PADRAO_OFICINA, PADROES_DO_RAMO

    proprio = PADROES_DO_RAMO.get(ramo(env))           # pet shop, refrigeração…: sem os itens de veículo
    do_ramo = {d for itens in proprio.values() for d in itens} if proprio else set()
    for item in env["svc.checklist"].search(Filter.eq("ativo", True), order="grupo, descricao", limit=500):
        if item.id in ja or (proprio and item.descricao in PADRAO_OFICINA and item.descricao not in do_ramo):
            continue
        novos.append({"ordem_id": ordem.id, "checklist_id": item.id, "descricao": item.descricao, "grupo": item.grupo})
    if not novos:
        raise OsErro("Não há item de checklist ativo para incluir. Cadastre em Checklist.")
    env["svc.ordem_check"].create_batch(novos)
    return env["svc.ordem"].browse([ordem.id])


def _tipo_da_ordem(env, ordem):
    return env["svc.tipo"].browse([ordem.tipo_id]) if getattr(ordem, "tipo_id", None) else None


def item_padrao_do_servico(env, ordem) -> None:
    """Salão e barbearia: abre a comanda com a linha do serviço escolhido, no preço e na comissão do cadastro do serviço.
    Se a comanda já veio com itens (a tela mandou), não mexe."""
    if ramo(env) not in RAMOS_ATENDIMENTO or not ordem.tipo_id:
        return
    ordem = env["svc.ordem"].browse([ordem.id])
    if ordem.item_ids:
        return
    tipo = env["svc.tipo"].browse([ordem.tipo_id])
    if not tipo or not tipo.preco or tipo.preco <= 0:
        return
    garantir_servico_padrao(env)
    prod = env["core.produto"].search(Filter.eq("sku", "SERVICOS"), limit=1) if "core.produto" in env else None
    vals = {"ordem_id": ordem.id, "tipo": "servico", "descricao": tipo.nome, "quantidade": 1, "preco_unitario": tipo.preco}
    if prod:
        vals["produto_id"] = prod.id
    if tipo.usa_comissao and tipo.comissao_percentual and tipo.comissao_percentual > 0:
        vals["comissao_percentual"] = tipo.comissao_percentual
    from .acesso import comissao_do_sistema

    with comissao_do_sistema(env):
        env["svc.item"].create(vals)


def lancar_comissao(env, ordem):
    """Copia a comissão do funcionário: venda na peça, serviço na mão de obra."""
    from .acesso import comissao_do_sistema

    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    tipo = _tipo_da_ordem(env, ordem)
    if tipo and not tipo.usa_comissao:
        raise OsErro("Este tipo de atendimento não paga comissão ao técnico.")
    if not ordem.funcionario_id:
        raise OsErro("Informe o funcionário para lançar a comissão.")
    func = env["core.parceiro"].browse([ordem.funcionario_id])
    peca = _pct(getattr(func, "comissao_extra_venda", 0))
    serv = _pct(getattr(func, "comissao_extra_servico", 0))
    if peca <= 0 and serv <= 0:
        raise OsErro("Este funcionário não tem comissão de venda nem de serviço no cadastro.")
    linhas = _itens(env, ordem)
    if not linhas:
        raise OsErro("Inclua os itens antes de lançar a comissão.")
    for it in linhas:
        pct = serv if it.tipo == "servico" else peca
        if pct <= 0 or _pct(it.comissao_percentual) > 0:
            continue
        with comissao_do_sistema(env):
            it.write({"comissao_percentual": pct})
    return env["svc.ordem"].browse([ordem.id])


def _conta_servico(env):
    codigo, nome, tipo = CONTA_SERVICO
    achou = env["fin.conta"].search(Filter.eq("codigo", codigo), limit=10)
    for r in achou:
        if r.company_id == env.company_id or r.company_id is None:
            return r
    return env["fin.conta"].create({"codigo": codigo, "nome": nome, "tipo": tipo, "company_id": None})


def _conta_receita(env, produto_id):
    from ..mooduo_fatura.servico import conta_do_item

    return conta_do_item(env, "venda", produto_id)


def _desconto_da_linha(env, ordem, it) -> Decimal:
    header = ordem.desconto_servico if it.tipo == "servico" else ordem.desconto_peca
    return _desconto_efetivo(it.desconto, header)


def _comissao_percentual(itens, total: Decimal) -> Decimal:
    if total <= 0:
        return ZERO
    comissao = sum((_dinheiro(it.comissao_valor) for it in itens), ZERO)
    pct = (comissao / total * Decimal("100")).quantize(Decimal("0.0001"), ROUND_HALF_UP)
    return min(pct, Decimal("100"))


def _narracao(ordem) -> str:
    partes = []
    if _dinheiro(ordem.valor_entrada) > 0:
        partes.append(f"Entrada {_dinheiro(ordem.valor_entrada)}")
    if (ordem.recado_caixa or "").strip():
        partes.append(ordem.recado_caixa.strip())
    if (ordem.situacao_credito or "").strip():
        partes.append(ordem.situacao_credito.strip())
    return " · ".join(partes)


def _ponto_existente(env):
    if "estoque.ponto" not in env:
        return None
    p = env["estoque.ponto"].search(Filter.and_(Filter.eq("padrao", True), Filter.eq("ativo", True)), limit=1)
    return p or env["estoque.ponto"].search(Filter.eq("ativo", True), limit=1) or None


def _garantir_estoque(env):
    # O código da Entrada está sempre no disco (o import nunca falha): quem diz se ela existe neste banco é o ``env``.
    if "estoque.ponto" not in env:
        return None
    from ..mooduo_entrada.importacao import ponto_padrao

    return ponto_padrao(env)


def _nao_desconta(env, produto_id) -> bool:
    if not produto_id:
        return True
    prod = env["core.produto"].browse([produto_id])
    return bool(prod and getattr(prod, "nao_desconta_ordem_servico", False))


def _baixar_estoque(env, ordem) -> None:
    if ordem.estoque_baixado or "estoque.movimento" not in env:
        return
    tipo = _tipo_da_ordem(env, ordem)
    if tipo and not tipo.baixa_estoque:
        return                                             # este tipo de atendimento não mexe no estoque
    ponto = _ponto_existente(env)
    movs = []
    agora = clock.now()
    if ponto:
        for it in _itens(env, ordem):
            if it.tipo == "servico" or not it.produto_id or _pct(it.quantidade) <= 0:
                continue
            if _nao_desconta(env, it.produto_id):
                continue
            movs.append({"ponto_id": ponto.id, "produto_id": it.produto_id, "tipo": "saida",
                         "quantidade": -_pct(it.quantidade), "origem": "ordem_servico", "origem_id": ordem.id,
                         "criado_em": agora})
    if _cfg_bool(env, "servicos.baixar_estoque_equipamento", False) and ordem.equipamento_id:
        equip = env["svc.equipamento"].browse([ordem.equipamento_id])
        if equip and equip.produto_id and not _nao_desconta(env, equip.produto_id):
            deposito = ponto or _garantir_estoque(env)
            if deposito:
                movs.append({"ponto_id": deposito.id, "produto_id": equip.produto_id, "tipo": "saida",
                             "quantidade": Decimal("-1"), "origem": "ordem_servico", "origem_id": ordem.id,
                             "criado_em": agora})
    if movs:
        env["estoque.movimento"]._registrar_lote(movs)
    extra = {"estoque_baixado": True}
    if _cfg_bool(env, "servicos.equipamento_do_cadastro", False) and ordem.equipamento_id:
        env["svc.equipamento"].browse([ordem.equipamento_id]).write({"ativo": False})
        extra["equipamento_inativado"] = True
    from mooduo.orm.receber_servico_lab import escrita_da_acao

    with escrita_da_acao(env, ordem, extra):
        env["svc.ordem"].browse([ordem.id]).write(extra)


def _devolver_estoque(env, ordem) -> None:
    if "estoque.movimento" not in env:
        return
    originais = env["estoque.movimento"].search(Filter.and_(
        Filter.eq("origem_id", ordem.id), Filter.eq("origem", "ordem_servico"), Filter.eq("tipo", "saida")), limit=1000)
    if originais:
        agora = clock.now()
        env["estoque.movimento"]._registrar_lote([
            {"ponto_id": m.ponto_id, "produto_id": m.produto_id, "tipo": "estorno", "quantidade": -_pct(m.quantidade),
             "origem": "ordem_servico_estorno", "origem_id": ordem.id, "estornado_de": m.id, "criado_em": agora}
            for m in originais])
    if ordem.equipamento_inativado and ordem.equipamento_id:
        env["svc.equipamento"].browse([ordem.equipamento_id]).write({"ativo": True})


def falta_para_receber(env, ordem) -> dict | None:
    """O que o tipo de atendimento exige e a OS ainda não tem para receber (aprovação, assinatura, foto, checklist).

    ``None`` quando nada falta. Senão ``{"mensagem", "curto", "aba"}``: o texto do erro, um rótulo curto para o botão
    e a aba da ficha onde se resolve. É a mesma conferência do ``receber`` (a tela usa para não oferecer o botão)."""
    tipo = _tipo_da_ordem(env, ordem)
    if not tipo:
        return None
    if tipo.exige_aprovacao and not aprovada(env, ordem):
        return {"mensagem": "Este tipo de atendimento exige o orçamento aprovado pelo cliente antes de receber.",
                "curto": "falta a aprovação do cliente", "aba": "aprovacao"}
    from .execucao import conferir_para_receber

    try:
        conferir_para_receber(env, ordem)
    except OsErro as exc:
        texto = str(exc)
        curto = "falta a assinatura do cliente" if "assinatura" in texto else "falta a foto"
        return {"mensagem": texto, "curto": curto, "aba": "anexos"}
    if tipo.exige_checklist:
        marcas = list(env["svc.ordem_check"].search(Filter.eq("ordem_id", ordem.id), limit=500))
        if not marcas or any(not m.feito for m in marcas):
            return {"mensagem": "Este tipo de atendimento exige o checklist todo marcado antes de receber.",
                    "curto": "falta o checklist", "aba": None}
    return None


def _descontos_para_venda_lab(env, ordem, itens):
    from mooduo.orm.desconto_servico_lab import validar_copia_para_venda

    descontos = [_desconto_da_linha(env, ordem, it) for it in itens]
    validar_copia_para_venda(env, ordem, itens, descontos)
    return descontos


def prevalidar_descontos_balcao_lab(env, ordem):
    """Recusa uma cópia de desconto não autorizada antes de lançar comissão.

    Não autoriza o recebimento. Mantém o lock da origem na transação do
    balcão e a rotina receber revalida a cópia após calcular comissões.
    """
    from mooduo.orm.desconto_servico_lab import _pais
    from mooduo.orm.operacoes import modo_lab

    if not modo_lab(env.conn):
        return ordem
    ordem = _pais(env, {ordem.id})[ordem.id]
    _exigir_aberta(ordem)
    _descontos_para_venda_lab(env, ordem, _itens(env, ordem))
    return ordem


def receber(env, ordem, *, emitir_nfse: bool = True):
    """Gera o pedido, a fatura de cliente e lança. Peça e serviço saem em contas diferentes.

    ``emitir_nfse=False``: não tenta a NFS-e automática aqui; quem chamou emite depois (o balcão, só depois da baixa
    no caixa)."""
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        # O bloqueio tardio de uma escrita não pode deixar fatura ou estoque
        # parcial quando o chamador decide tratar a exceção.
        with env.conn.transaction():
            return _receber_impl(env, ordem, emitir_nfse=emitir_nfse)
    return _receber_impl(env, ordem, emitir_nfse=emitir_nfse)


def _receber_impl(env, ordem, *, emitir_nfse):
    from mooduo.orm.operacoes import modo_lab
    from mooduo.orm.receber_servico_lab import validar_entrada

    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    laboratorio = modo_lab(env.conn)
    if laboratorio:
        # Antes de buscar/criar conta, emitir fatura ou mover estoque.
        ordem = validar_entrada(env, ordem)
        _exigir_aberta(ordem)
    if not ordem.parceiro_id:
        raise OsErro("Informe o cliente.")
    pessoa = env["core.parceiro"].browse([ordem.parceiro_id])
    _conferir_cliente(env, pessoa)
    _conferir_forma(env, pessoa, ordem.forma_pagamento_id)
    itens = _itens(env, ordem)
    if not itens:
        raise OsErro("Inclua pelo menos uma peça ou um serviço.")
    falta = falta_para_receber(env, ordem)
    if falta:
        raise OsErro(falta["mensagem"])
    descontos = None
    if laboratorio:
        descontos = _descontos_para_venda_lab(env, ordem, itens)
    conta_serv = _conta_servico(env)
    linhas = []
    for i, it in enumerate(itens, start=1):
        if not it.produto_id and not (it.descricao or "").strip():
            raise OsErro(f"Item {i}: informe o produto ou a descrição.")
        if _pct(it.quantidade) <= 0 or _pct(it.preco_unitario) <= 0:
            raise OsErro(f"Item {i}: informe quantidade e valor.")
        desc = descontos[i - 1] if descontos is not None else _desconto_da_linha(env, ordem, it)
        linha = {
            "sequencia": it.sequencia or i * 10,
            "produto_id": it.produto_id,
            "descricao": it.descricao or it.codigo,
            "quantidade": it.quantidade,
            "preco_unitario": it.preco_unitario,
            "desconto": desc,
        }
        if it.tipo == "servico":
            linha["conta_id"] = (it.conta_id or conta_serv.id)
        elif it.conta_id:
            linha["conta_id"] = it.conta_id
        linhas.append(linha)
    total = sum((_subtotal_item(ln["quantidade"], ln["preco_unitario"], ln["desconto"]) for ln in linhas), ZERO)
    func = env["core.parceiro"].browse([ordem.funcionario_id]) if ordem.funcionario_id else None
    vendedor = func.id if func and func.ativo and func.eh_funcionario and func.eh_vendedor else None
    pedido = env["venda.pedido"].create({
        "parceiro_id": ordem.parceiro_id,
        "data": _hoje(env),
        "ref": ordem.nome,
        "vendedor_id": vendedor,
        "forma_pagamento_id": ordem.forma_pagamento_id,
        "condicao_id": ordem.condicao_id,
        "comissao_percentual": _comissao_percentual(itens, total),
        "item_ids": [("create", ln) for ln in linhas],
    })
    pedido = confirmar_venda(env, pedido)
    mov = faturar_venda(env, pedido)
    nota = _narracao(env["svc.ordem"].browse([ordem.id]))
    if nota:
        mov.write({"narracao": nota, "origem": ordem.nome, "ref": ordem.nome})
    else:
        mov.write({"origem": ordem.nome, "ref": ordem.nome})
    mov = lancar(env, mov)
    _baixar_estoque(env, ordem)
    from mooduo.orm.receber_servico_lab import escrita_da_acao

    efeitos = {
        "estado": "fechada", "situacao_id": situacao(env, "fechada").id,
        "venda_id": pedido.id, "movimento_id": mov.id, "orcamento_enviado": True,
    }
    with escrita_da_acao(env, ordem, efeitos, data_situacao=_hoje(env)):
        env["svc.ordem"].browse([ordem.id]).write(efeitos)
    registrar_evento(env, ordem.id, "recebimento", f"Recebimento lançado na fatura {getattr(mov, 'nome', '') or ''}".strip())
    if emitir_nfse:
        emitir_nfse_automatica(env, env["svc.ordem"].browse([ordem.id]), mov)
    return env["fin.movimento"].browse([mov.id])


def emitir_nfse_automatica(env, ordem, mov) -> str | None:
    """Se o tipo manda e a OS tem serviço, emite a NFS-e Nacional da fatura. Falha vira evento, nunca derruba o recebimento.

    A emissão automática é opcional (``svc.tipo.emite_nfse_automatica``, desligada por padrão). Roda num savepoint: um
    erro de banco no meio da emissão desfaz só a emissão, não a fatura nem a baixa no caixa. Rejeição e erro fiscal são
    tratados DENTRO do savepoint, para a tentativa rejeitada ficar gravada."""
    tipo = _tipo_da_ordem(env, ordem)
    if not tipo or not tipo.emite_nfse_automatica or not ordem.tem_servico:
        return None
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        # Receber a OS não concede emissão fiscal. O direito fiscal ainda não
        # tem guardas de ponta a ponta no laboratório; nem o administrador
        # pode transmitir por este caminho até essa validação independente.
        msg = "NFS-e automática não emitida: autorização fiscal ainda não validada no laboratório."
        if (env.company_id and ordem.company_id == env.company_id and mov
                and mov.company_id == env.company_id and ordem.movimento_id == mov.id):
            registrar_evento(env, ordem.id, "nfse", msg)
        return msg
    try:
        from ..mooduo_fiscal_br import faturamento
        from ..mooduo_fiscal_br import servico as fiscal
        from ..mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

        with env.conn.transaction():                       # savepoint
            try:
                resultado = faturamento.emitir_fatura(env, mov.id, documento="nfse_nacional",
                                                      permitir_producao=fiscal.ambiente_configurado(env) == 1)
                msg = f"NFS-e {getattr(resultado, 'situacao', 'enviada')}"
            except (ErroFiscal, NotImplementedError) as exc:   # rejeição/configuração: a tentativa fica gravada
                codigo = getattr(exc, "cstat", None)
                msg = (f"NFS-e automática não emitida{f' ({codigo})' if codigo else ''}: "
                       f"{getattr(exc, 'motivo', None) or exc}")[:300]
    except Exception as exc:  # noqa: BLE001 — certificado, banco ou módulo ausente: a OS já está recebida
        msg = f"NFS-e automática não emitida: {getattr(exc, 'motivo', None) or exc}"[:300]
    registrar_evento(env, ordem.id, "nfse", msg)
    return msg


_CONCLUINDO = {"ligado": False}


def concluir_automatico(env, ordem, situacao) -> None:
    """A OS entrou numa situação "Ao concluir" de um tipo que fatura sozinho: lança o recebimento."""
    if _CONCLUINDO["ligado"] or not situacao or not situacao.ao_concluir or ordem.estado != "aberta":
        return
    tipo = _tipo_da_ordem(env, ordem)
    if not tipo or not tipo.fatura_automatica:
        return
    _CONCLUINDO["ligado"] = True
    try:
        receber(env, ordem)
    except OsErro as exc:
        registrar_evento(env, ordem.id, "recebimento", f"Faturamento automático não feito: {exc}"[:300])
    finally:
        _CONCLUINDO["ligado"] = False


def aviso(env, ordem) -> str | None:
    ordem = env["svc.ordem"].browse([ordem.id])
    if not ordem.venda_id:
        return None
    ped = env["venda.pedido"].browse([ordem.venda_id])
    return aviso_de_credito(env, ped) if ped else None


def _justificativa_os(env, texto, *chaves):
    from mooduo.addons.mooduo_settings.justificativa import conferir_justificativa

    try:
        return conferir_justificativa(env, chaves, texto)
    except ValueError as exc:
        raise OsErro(str(exc)) from None


def cancelar(env, ordem, justificativa: str | None = None):
    from contextlib import nullcontext

    from mooduo.orm.cancelar_servico_lab import escrita_da_acao, validar_cancelamento
    from mooduo.orm.operacoes import modo_lab

    ordem = env["svc.ordem"].browse([ordem.id])
    ordem = validar_cancelamento(env, ordem)
    _exigir_aberta(ordem)
    if ordem.movimento_id:
        raise OsErro("Esta OS já tem fatura. Estorne o recebimento em vez de cancelar.")
    texto = _justificativa_os(env, justificativa, "servicos.exigir_justificativa")
    # Estado e justificativa devem permanecer atômicos no laboratório, mesmo
    # quando um chamador captura o erro de registro do histórico.
    with (env.conn.transaction() if modo_lab(env.conn) else nullcontext()):
        destino = situacao(env, "cancelada")
        with escrita_da_acao(env, ordem, destino, data_situacao=_hoje(env)):
            ordem.write({"estado": "cancelada", "situacao_id": destino.id})
        if texto:
            from mooduo.addons.mooduo_settings.justificativa import registrar_justificativa

            registrar_justificativa(env, modelo="svc.ordem", registro_id=ordem.id, acao="cancelar", texto=texto)
    return env["svc.ordem"].browse([ordem.id])


def estornar(env, ordem, justificativa: str | None = None):
    """Estorna a fatura lançada, devolve o estoque e reabre a OS."""
    from mooduo.orm.cancelar_servico_lab import exigir_estorno_revisado

    exigir_estorno_revisado(env)
    ordem = env["svc.ordem"].browse([ordem.id])
    if not ordem or ordem.estado != "fechada":
        raise OsErro("Só uma OS fechada pode ser estornada.")
    if not ordem.movimento_id:
        raise OsErro("Esta OS não tem fatura para estornar.")
    texto = _justificativa_os(env, justificativa, "servicos.exigir_justificativa", "financeiro.exigir_justificativa")
    mov = env["fin.movimento"].browse([ordem.movimento_id])
    if mov and mov.estado == "lancado" and not mov.estornado:
        estornar_movimento(env, mov, justificativa=texto or None)
    elif mov and mov.estado == "rascunho":
        mov.write({"estado": "cancelado"})
    if texto:
        from mooduo.addons.mooduo_settings.justificativa import registrar_justificativa

        registrar_justificativa(env, modelo="svc.ordem", registro_id=ordem.id, acao="estornar", texto=texto)
    _devolver_estoque(env, ordem)
    ordem.write({
        "estado": "aberta", "situacao_id": situacao(env, "aberta").id,
        "venda_id": None, "movimento_id": None, "estoque_baixado": False, "equipamento_inativado": False,
    })
    return env["svc.ordem"].browse([ordem.id])


def reabrir(env, ordem):
    from mooduo.orm.cancelar_servico_lab import escrita_da_reabertura, validar_reabertura

    ordem = env["svc.ordem"].browse([ordem.id])
    ordem = validar_reabertura(env, ordem)
    if not ordem or ordem.estado != "cancelada":
        raise OsErro("Só uma OS cancelada reabre por aqui. OS fechada se estorna.")
    destino = situacao(env, "aberta")
    with escrita_da_reabertura(env, ordem, destino):
        ordem.write({"estado": "aberta", "situacao_id": destino.id})
    return env["svc.ordem"].browse([ordem.id])

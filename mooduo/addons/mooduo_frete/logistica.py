"""Logística do frete: roteirização, tabela de frete, vale-pedágio e rastreamento da viagem.

A parte de cálculo é pura (sem banco), para ser testada isolada. As funções ``*_viagem``/``*_tabela`` no fim conversam
com o ORM e são usadas pelas telas e pela API.

Pontos que dependem de dado externo ficam explícitos:

* **Pedágio**: a tarifa de cada praça (2 eixos e por eixo extra) é cadastrada pelo usuário a partir da tabela oficial
  vigente. O Mooduo não traz tarifas embutidas.
* **Vale-pedágio**: a compra é feita por um *adaptador* de operadora. Nenhum adaptador real vem registrado; sem contrato
  e credenciais o botão responde que a operadora não está configurada.
* **Rastreamento**: o Mooduo guarda posições e eventos recebidos (pela API ou pelo app). Quem recebe o GPS do rastreador
  é um integrador externo que chama a API.
"""

from __future__ import annotations

import datetime as dt
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0")

# Código da categoria de eixos (como em ``models.EIXOS``) -> número de eixos da unidade.
# Conferir com a tabela de categorias do vale-pedágio antes de usar em produção (o último degrau é uma suposição).
EIXOS_DO_CODIGO = {"02": 2, "04": 3, "06": 4, "07": 5, "08": 6, "10": 7, "11": 8, "12": 9, "13": 10, "14": 11}


class LogisticaErro(ValueError):
    """Dado que falta ou impede a ação; a mensagem vai para a tela."""


class OperadoraNaoConfigurada(LogisticaErro):
    pass


def _q(v: Decimal) -> Decimal:
    return Decimal(v).quantize(CENT, ROUND_HALF_UP)


def _dec(v) -> Decimal:
    if v in (None, ""):
        return ZERO
    try:
        return Decimal(str(v))
    except ArithmeticError:   # InvalidOperation: texto que não é número
        raise LogisticaErro(f"Valor numérico inválido: {v!r}.") from None


# --------------------------------------------------------------------------- roteirização
@dataclass
class Rota:
    ordem: list[str]                      # ids na ordem de visita (a origem não entra na lista)
    km: Decimal                            # soma dos trechos conhecidos
    horas: Decimal
    faltantes: list[tuple[str, str]] = field(default_factory=list)  # pares sem trecho cadastrado

    @property
    def completa(self) -> bool:
        return not self.faltantes


def _trecho(trechos: dict, a: str, b: str):
    return trechos.get((a, b)) or trechos.get((b, a))


def roteirizar(origem: str, paradas: list[str], trechos: dict[tuple[str, str], tuple[Decimal, Decimal]]) -> Rota:
    """Ordena as paradas pelo vizinho mais próximo a partir da origem.

    ``trechos`` mapeia ``(id_a, id_b)`` -> ``(km, horas)``; o trecho vale nos dois sentidos. Quando não há trecho
    cadastrado para o próximo salto, a parada segue a ordem em que foi informada e o par vai para ``faltantes``, para a
    tela avisar que a rota precisa de conferência.
    """
    if not paradas:
        raise LogisticaErro("Informe pelo menos uma parada.")
    if len(set(paradas)) != len(paradas):
        raise LogisticaErro("Há paradas repetidas na roteirização.")
    if origem in paradas:
        raise LogisticaErro("A origem não entra na lista de paradas.")
    pendentes = list(paradas)
    atual, ordem, km, horas, faltantes = origem, [], ZERO, ZERO, []
    while pendentes:
        conhecidas = [(p, _trecho(trechos, atual, p)) for p in pendentes]
        conhecidas = [(p, t) for p, t in conhecidas if t is not None]
        if conhecidas:
            proxima, (d, h) = min(conhecidas, key=lambda item: (item[1][0], pendentes.index(item[0])))
        else:
            proxima = pendentes[0]
            faltantes.append((atual, proxima))
            d, h = None, None
        if d is not None:
            km += _dec(d)
            horas += _dec(h)
        ordem.append(proxima)
        pendentes.remove(proxima)
        atual = proxima
    return Rota(ordem=ordem, km=_q(km), horas=_q(horas), faltantes=faltantes)


# --------------------------------------------------------------------------- tabela de frete
@dataclass(frozen=True)
class Linha:
    origem_id: str | None        # None: qualquer origem
    destino_id: str | None       # None: qualquer cidade do estado
    destino_uf: str | None       # None: qualquer UF
    valor_fixo: Decimal = ZERO
    valor_kg: Decimal = ZERO
    valor_km: Decimal = ZERO
    minimo: Decimal = ZERO


def _pontuacao(linha: Linha, origem: str | None, destino: str | None, uf: str | None):
    """Quanto mais específica a linha, maior a pontuação; None quando a linha não se aplica."""
    pts = 0
    if linha.origem_id is not None:
        if linha.origem_id != origem:
            return None
        pts += 4
    if linha.destino_id is not None:
        if linha.destino_id != destino:
            return None
        pts += 2
    elif linha.destino_uf is not None:
        if linha.destino_uf != uf:
            return None
        pts += 1
    return pts


def escolher_linha(linhas: list[Linha], origem: str | None, destino: str | None, uf: str | None) -> Linha | None:
    melhor, nota = None, -1
    for linha in linhas:
        p = _pontuacao(linha, origem, destino, uf)
        if p is not None and p > nota:
            melhor, nota = linha, p
    return melhor


def precificar(linha: Linha, peso_kg, km) -> Decimal:
    """Valor do frete: fixo + peso × R$/kg + km × R$/km, nunca abaixo do mínimo da linha."""
    peso, distancia = _dec(peso_kg), _dec(km)
    if peso < 0 or distancia < 0:
        raise LogisticaErro("Peso e distância não podem ser negativos.")
    valor = linha.valor_fixo + peso * linha.valor_kg + distancia * linha.valor_km
    return _q(max(valor, linha.minimo))


# --------------------------------------------------------------------------- vale-pedágio
@dataclass(frozen=True)
class Praca:
    nome: str
    tarifa_2_eixos: Decimal
    tarifa_eixo_extra: Decimal


def pedagio(pracas: list[Praca], eixos: int) -> Decimal:
    """Soma das praças da rota para uma unidade de ``eixos`` eixos (eixos extras cobram ``tarifa_eixo_extra``)."""
    if eixos < 2:
        raise LogisticaErro("Pedágio: a unidade precisa de pelo menos 2 eixos.")
    total = ZERO
    for p in pracas:
        total += p.tarifa_2_eixos + (eixos - 2) * p.tarifa_eixo_extra
    return _q(total)


def eixos_da_combinacao(codigos: list[str]) -> int:
    """Soma de eixos de tração + reboques. Código fora da tabela vira erro, para não cobrar errado."""
    total = 0
    for c in codigos:
        if c not in EIXOS_DO_CODIGO:
            raise LogisticaErro(f"Eixos do veículo '{c}' não reconhecidos. Corrija o cadastro da frota.")
        total += EIXOS_DO_CODIGO[c]
    return total


# --------------------------------------------------------------------------- vale-pedágio: operadora
@dataclass(frozen=True)
class CompraVale:
    numero: str
    valor: Decimal
    fornecedor_cnpj: str          # CNPJ da operadora que vende o vale (vai ao MDF-e)


class ValePedagioAdapter(ABC):
    """Contrato de uma operadora de vale-pedágio. Cada operadora implementa o próprio cliente de API."""

    codigo: str = ""

    @abstractmethod
    def comprar(self, *, viagem: dict, valor: Decimal, eixos: int, pracas: list[str]) -> CompraVale:
        """Compra o vale. Levanta ``LogisticaErro`` com a mensagem da operadora se recusar."""

    def cancelar(self, numero: str) -> None:
        raise LogisticaErro("Esta operadora não permite cancelar o vale pela API. Cancele no portal dela.")


_ADAPTADORES: dict[str, ValePedagioAdapter] = {}


def registrar_operadora(adaptador: ValePedagioAdapter) -> None:
    if not adaptador.codigo:
        raise LogisticaErro("O adaptador precisa de um código.")
    _ADAPTADORES[adaptador.codigo] = adaptador


def operadora(codigo: str) -> ValePedagioAdapter:
    if codigo not in _ADAPTADORES:
        raise OperadoraNaoConfigurada(
            f"A operadora '{codigo}' não está configurada neste servidor. A compra do vale depende de contrato e "
            "credenciais com a operadora.")
    return _ADAPTADORES[codigo]


# --------------------------------------------------------------------------- rastreamento
def validar_posicao(latitude, longitude) -> tuple[Decimal, Decimal]:
    try:
        lat, lon = Decimal(str(latitude)), Decimal(str(longitude))
    except Exception as exc:  # noqa: BLE001
        raise LogisticaErro("Latitude e longitude precisam ser números.") from exc
    if not (Decimal("-90") <= lat <= Decimal("90")) or not (Decimal("-180") <= lon <= Decimal("180")):
        raise LogisticaErro("Coordenadas fora do intervalo válido.")
    return lat.quantize(Decimal("0.000001")), lon.quantize(Decimal("0.000001"))


EVENTOS = ("posicao", "saida", "parada", "chegada", "entrega", "incidente")


def validar_evento(evento: str | None) -> str:
    evento = (evento or "posicao").strip().lower()
    if evento not in EVENTOS:
        raise LogisticaErro(f"Evento desconhecido: '{evento}'. Use um de: {', '.join(EVENTOS)}.")
    return evento


def momento_ou_agora(valor, agora: dt.datetime) -> dt.datetime:
    """Data/hora informada pelo rastreador (ISO 8601). Sem fuso, assume o horário do servidor."""
    if not valor:
        return agora
    try:
        m = dt.datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError as exc:
        raise LogisticaErro("Data/hora da posição em formato inválido (use ISO 8601).") from exc
    if m.tzinfo is None:
        m = m.replace(tzinfo=agora.tzinfo)
    if m > agora + dt.timedelta(minutes=5):
        raise LogisticaErro("A posição está no futuro. Confira o relógio do rastreador.")
    return m


# --------------------------------------------------------------------------- ligação com o ORM
def linhas_da_tabela(env, tabela_id) -> list[Linha]:
    """Linhas da tabela de frete em memória (a tabela é pequena; a escolha é feita em Python)."""
    tabela = env["frete.tabela"].browse([tabela_id])
    if not tabela:
        raise LogisticaErro("Tabela de frete não encontrada nesta empresa.")
    out = []
    ids = list(tabela.linha_ids or [])
    for l in (env["frete.tabela_linha"].browse(ids) if ids else []):
        out.append(Linha(
            origem_id=str(l.origem_cidade_id) if l.origem_cidade_id else None,
            destino_id=str(l.destino_cidade_id) if l.destino_cidade_id else None,
            destino_uf=l.destino_uf or None,
            valor_fixo=_dec(l.valor_fixo), valor_kg=_dec(l.valor_kg),
            valor_km=_dec(l.valor_km), minimo=_dec(l.minimo)))
    return out


def trechos_da_empresa(env) -> dict[tuple[str, str], tuple[Decimal, Decimal]]:
    out = {}
    for t in env["frete.trecho"].search():
        out[(str(t.origem_cidade_id), str(t.destino_cidade_id))] = (_dec(t.km), _dec(t.horas))
    return out


def pracas_da_viagem(env, viagem_id) -> list[Praca]:
    ligacoes = env["frete.viagem_praca"].search(_filtro_viagem(viagem_id), order="sequencia")
    out = []
    for lig in ligacoes:
        p = env["frete.praca"].browse([lig.praca_id])
        out.append(Praca(p.nome, _dec(p.tarifa_2_eixos), _dec(p.tarifa_eixo_extra)))
    return out


def _filtro_viagem(viagem_id):
    from mooduo.orm import Filter

    return Filter.eq("viagem_id", uuid.UUID(str(viagem_id)))


def eixos_da_viagem(env, viagem_id) -> int:
    v = env["frete.viagem"].browse([viagem_id])
    if not v:
        raise LogisticaErro("Viagem não encontrada nesta empresa.")
    codigos = []
    for campo in ("veiculo_id", "reboque_id", "reboque2_id", "reboque3_id"):
        vid = getattr(v, campo, None)
        if vid:
            codigos.append(env["frete.veiculo"].browse([vid]).eixos or "")
    if not codigos or not codigos[0]:
        raise LogisticaErro("Informe o veículo de tração com a quantidade de eixos.")
    return eixos_da_combinacao([c for c in codigos if c])


def estimar_pedagio(env, viagem_id) -> dict:
    """Calcula o pedágio das praças da viagem para a combinação de eixos e guarda a estimativa."""
    pracas = pracas_da_viagem(env, viagem_id)
    if not pracas:
        raise LogisticaErro("Escolha as praças da rota antes de calcular o pedágio.")
    eixos = eixos_da_viagem(env, viagem_id)
    valor = pedagio(pracas, eixos)
    registro = env["frete.vale_pedagio"]
    atual = registro.search(_filtro_viagem(viagem_id), limit=1)
    vals = {"eixos": eixos, "valor_estimado": valor}
    if atual and atual.situacao == "comprado":
        raise LogisticaErro("Este vale já foi comprado. Para recalcular, cancele o vale primeiro.")
    if atual:
        atual.write({**vals, "situacao": "estimado", "erro": None})
    else:
        registro.create({**vals, "viagem_id": uuid.UUID(str(viagem_id)), "situacao": "estimado"})
    return {"eixos": eixos, "valor": str(valor), "pracas": [p.nome for p in pracas]}


def comprar_vale(env, viagem_id, codigo_operadora: str) -> dict:
    """Compra o vale na operadora escolhida e grava o comprovante na viagem (o MDF-e usa esses campos)."""
    registro = env["frete.vale_pedagio"].search(_filtro_viagem(viagem_id), limit=1)
    if not registro or not registro.valor_estimado:
        raise LogisticaErro("Calcule o pedágio antes de comprar o vale.")
    if registro.situacao == "comprado":
        raise LogisticaErro("Este vale já foi comprado.")
    viagem = env["frete.viagem"].browse([viagem_id])
    if not viagem or viagem.estado != "rascunho":   # depois do MDF-e emitido os campos do vale não podem mais ser gravados
        raise LogisticaErro("O vale-pedágio só pode ser comprado com a viagem em rascunho (antes do MDF-e).")
    adaptador = operadora(codigo_operadora)
    nomes = [p.nome for p in pracas_da_viagem(env, viagem_id)]
    try:
        compra = adaptador.comprar(viagem={"id": str(viagem_id), "nome": viagem.nome}, valor=_dec(registro.valor_estimado),
                                   eixos=registro.eixos, pracas=nomes)
    except LogisticaErro as exc:
        registro.write({"situacao": "erro", "erro": str(exc)[:500], "operadora": codigo_operadora})
        raise
    registro.write({"situacao": "comprado", "operadora": codigo_operadora, "numero": compra.numero,
                    "valor_comprado": compra.valor, "fornecedor_cnpj": compra.fornecedor_cnpj, "erro": None})
    viagem.write({"vale_fornecedor": compra.fornecedor_cnpj, "vale_valor": compra.valor,
                  "vale_numero": compra.numero, "vale_tipo": "01"})
    return {"numero": compra.numero, "valor": str(compra.valor)}


def registrar_posicao(env, viagem_id, *, latitude, longitude, momento=None, velocidade=None, evento=None,
                      descricao: str = "", origem: str = "app", agora: dt.datetime | None = None) -> dict:
    viagem = env["frete.viagem"].browse([viagem_id])
    if not viagem:
        raise LogisticaErro("Viagem não encontrada nesta empresa.")
    if viagem.estado != "emitida":
        raise LogisticaErro("Só uma viagem em andamento (MDF-e autorizado) recebe posições.")
    lat, lon = validar_posicao(latitude, longitude)
    agora = agora or dt.datetime.now(dt.timezone.utc)
    m = momento_ou_agora(momento, agora)
    vel = None if velocidade in (None, "") else _dec(velocidade)
    if vel is not None and (vel < 0 or vel > 300):
        raise LogisticaErro("Velocidade fora do intervalo (0 a 300 km/h).")
    env["frete.posicao"].create({"viagem_id": uuid.UUID(str(viagem_id)), "momento": m, "latitude": lat,
                                 "longitude": lon, "velocidade": vel, "evento": validar_evento(evento),
                                 "descricao": (descricao or "")[:300], "origem": origem[:30]})
    return {"momento": m.isoformat(), "latitude": str(lat), "longitude": str(lon)}


def viagem_em_andamento_da_placa(env, placa: str):
    from mooduo.orm import Filter

    veic = env["frete.veiculo"].search(Filter.eq("placa", placa.upper().replace("-", "")), limit=1)
    if not veic:
        return None
    return env["frete.viagem"].search(Filter.and_(Filter.eq("veiculo_id", veic.id), Filter.eq("estado", "emitida")),
                                      order="id desc", limit=1)

"""App Entregas: painel (``/entregas``) e a janela "Registrar entrega/recebimento" por item. Só existe com o módulo
``mooduo_entregas`` instalado (e ligado para a empresa: ``guarda_modulos``).

A lista e o formulário do carrinho são os genéricos (``records``, ``/carrinhos``); as ações de concluir, cancelar e
reabrir ficam em ``fatura_web``. O registro usa ``registrar_no_carrinho`` de ``mooduo_fatura.servico``: as validações
de quantidade (nem negativa, nem acima do pedido) e o recálculo da situação são as de lá.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..addons.mooduo_entregas import acesso as AC
from ..addons.mooduo_entregas import painel as PN
from ..addons.mooduo_fatura.servico import FaturaErro, registrar_no_carrinho
from ..orm import Filter
from .app import env_of, friendly_error, load_context, render, toast, url_with

router = APIRouter()


def _qtd(v) -> str:
    """2 → "2"; 2.5 → "2,5" (quantidade sem zeros sobrando)."""
    d = Decimal(str(v or 0)).normalize()
    if d == d.to_integral():
        d = d.quantize(Decimal(1))
    return f"{d:f}".replace(".", ",")


def _numero(txt) -> Decimal | None:
    """Quantidade digitada em pt-BR: 1,5 e 1.000,5 (ponto de milhar com vírgula decimal) ou 1.5. Só o ponto com grupos de
    três ("1.500") é ambíguo (mil e quinhentos ou um e meio?) e é recusado. Vazio é "nada a registrar neste item"."""
    t = (txt or "").strip().replace(" ", "")
    if not t:
        return None
    if not re.fullmatch(r"-?[\d.]*,?\d*", t) or not re.search(r"\d", t):
        raise FaturaErro(f"Quantidade inválida: {txt}.")
    if "," in t:
        # Com vírgula, o ponto só pode ser separador de milhar (1.000,5); "1.2,5" e "1.2.3,4" são erro de digitação.
        if not re.fullmatch(r"-?(\d{1,3}(\.\d{3})+|\d*),\d+", t):
            raise FaturaErro(f"Quantidade inválida: {txt}. Use vírgula só para decimais (1,5) e ponto só para milhar (1.000,5).")
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):
        raise FaturaErro(f"Quantidade ambígua: {txt}. Use vírgula para decimais (1,5) e escreva mil sem ponto (1000).")
    try:
        return Decimal(t)
    except Exception:  # noqa: BLE001
        raise FaturaErro(f"Quantidade inválida: {txt}.") from None


def _conferir_aberto(estado: str) -> None:
    if estado not in PN.EM_ABERTO:
        raise FaturaErro("Só dá para registrar em carrinho pendente ou parcial."
                         + (" Reabra antes." if estado == "cancelado" else ""))


@router.get("/entregas", response_class=HTMLResponse)
def painel(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
           view: str = "list", offset: int = Query(0, ge=0)):
    from .. import clock
    from .records import consulta_da_lista

    ctx = load_context(request)
    qp = request.query_params
    titulo = "Envios" if "entrega" in f and "recebimento" not in f else (
        "Recebimentos" if "recebimento" in f and "entrega" not in f else "Todos")
    painel_url = url_with(request, view="painel", offset=None, pd="1")
    with env_of(ctx) as env:
        if not AC.ligado_no_env(env) or not AC.pode_registrar(env):
            raise HTTPException(404, "Sem acesso ao app Entregas")
        if view == "painel":
            try:
                recorte = PN.ler(qp, clock.hoje(env))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            dom, _ = consulta_da_lista(request, env, "ped.carrinho", q, f)

            def link(recorte="", dia=None):
                recortes = list(dict.fromkeys([*qp.getlist("dpe_recorte"), *([recorte] if recorte else [])]))
                dias = list(dict.fromkeys([*qp.getlist("dpe_dia"), *([dia.isoformat()] if dia else [])]))
                return url_with(request, view="list", pd="1", offset=None, dpe_recorte=recortes, dpe_dia=dias)

            dados = PN.indicadores(env, dom, link)
            # A lista de transportadoras usa busca/ACL do recorte nativo, antes do filtro que está sendo editado.
            from starlette.datastructures import QueryParams

            base_qp = QueryParams([(k, v) for k, v in qp.multi_items() if k != "dpe_transp"])
            base_request = Request({**request.scope, "query_string": str(base_qp).encode()})
            dom_t, _ = consulta_da_lista(base_request, env, "ped.carrinho", q, f)
            filtros = [
                {"nome": "dpe_periodo", "rotulo": "Período", "valor": recorte["periodo"], "opcoes": PN.PERIODOS},
                {"nome": "dpe_estado", "rotulo": "Situação", "valor": recorte["estado"],
                 "opcoes": [("", "Todas"), *PN.ESTADOS_CARRINHO]},
                {"nome": "dpe_transp", "rotulo": "Transportadora", "valor": recorte["transp"],
                 "opcoes": PN.transportadoras(env, dom_t, recorte["transp"])},
            ]
            ocultos = [(k, v) for k, v in qp.multi_items() if k in {"q", "f", "g", "s", "c", "dpe_recorte", "dpe_dia"}]
            limpar = url_with(request, view="painel", q=None, g=None, s=None, c=None,
                              f=[v for v in f if v in ("entrega", "recebimento")], **dict.fromkeys(PN.PARAMS))
            return render(request, "entregas_painel.html", ctx, titulo=titulo, lista_url=link(),
                          kanban_url=url_with(request, view="kanban", offset=None, pd="1"), painel_url=painel_url,
                          limpar_url=limpar, filtros=filtros, filtros_ocultos=[("view", "painel"), ("pd", "1"), *ocultos],
                          lista_celular=True, **dados)
    return list_page(request, "ped.carrinho", q, f, g, "kanban" if view == "kanban" else "list", offset,
                     base_lista="/entregas",
                     cfg_extra={"title": titulo, "app": "entregas", "lista_no_celular": True, "painel_url": painel_url})


def _registrar_ctx(env, rid, **extra) -> dict | None:
    car = env["ped.carrinho"].browse([rid])
    if not car:
        return None
    entrega = car.tipo == "entrega"
    parceiro = env["core.parceiro"].browse([car.parceiro_id]) if car.parceiro_id else None
    itens = list(env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id), order="sequencia, id"))
    data = {
        "car": {"id": str(car.id), "nome": car.nome or "Carrinho", "estado": car.estado, "entrega": entrega,
                "parceiro": parceiro.display_name if parceiro else ""},
        "titulo": "Registrar entrega" if entrega else "Registrar recebimento",
        "feito": "Entregue" if entrega else "Recebido",
        "itens": [{"id": str(i.id), "descricao": i.descricao or "", "quantidade": _qtd(i.quantidade),
                   "feita": _qtd(i.quantidade_feita), "pendente": _qtd(i.pendente),
                   "aberto": Decimal(str(i.pendente or 0)) > 0} for i in itens],
        "valores": {}, "error": None, "fragment": False,
        "action": f"/entregas/carrinhos/{car.id}/registrar",
        "voltar": f"/carrinhos/{car.id}",
    }
    data.update(extra)
    return data


@router.get("/entregas/carrinhos/{rid}/registrar", response_class=HTMLResponse)
def registrar_form(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    with env_of(ctx) as env:
        data = _registrar_ctx(env, rid, fragment=modal)
        if data is None:
            toast(request, "error", "Carrinho não encontrado nesta empresa.")
            return RedirectResponse("/carrinhos", status_code=303)
        try:
            AC.conferir(env, "registrar")
            _conferir_aberto(data["car"]["estado"])
        except FaturaErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse(data["voltar"], status_code=303)
        if modal:
            data["action"] += "?modal=1"
        return render(request, "entregas_registrar.html", ctx, **data)


@router.post("/entregas/carrinhos/{rid}/registrar")
async def registrar_salvar(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    form = await request.form()
    valores = {k[2:]: str(v) for k, v in form.items() if k.startswith("q_")}
    try:
        with env_of(ctx) as env:
            car = env["ped.carrinho"].browse([rid])
            if not car:
                raise FaturaErro("Carrinho não encontrado nesta empresa.")
            AC.conferir(env, "registrar")
            _conferir_aberto(car.estado)
            do_carrinho = {str(i.id) for i in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id))}
            quantidades = {}
            for iid, txt in valores.items():
                if iid not in do_carrinho:
                    raise FaturaErro("Item que não é deste carrinho.")
                n = _numero(txt)
                if n is None or n == 0:
                    continue
                if n < 0:                    # desfazer o que foi registrado é correção: fica com o Administrador
                    raise FaturaErro("Informe quanto saiu ou chegou agora (maior que zero).")
                quantidades[uuid.UUID(iid)] = n
            if not quantidades:
                raise FaturaErro("Informe a quantidade de pelo menos um item.")
            registrar_no_carrinho(env, car, quantidades)
            situacao = env["ped.carrinho"].browse([rid]).estado
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc)
        with env_of(ctx) as env:
            data = _registrar_ctx(env, rid, error=erro, valores=valores, fragment=modal)
            if data is None:
                toast(request, "error", erro)
                return RedirectResponse("/carrinhos", status_code=303)
            if modal:
                data["action"] += "?modal=1"
            resp = render(request, "entregas_registrar.html", ctx, **data)
            resp.status_code = 422
            return resp
    toast(request, "success", {"concluido": "Tudo registrado: carrinho concluído.",
                               "parcial": "Registrado. Ainda falta parte dos itens."}.get(situacao, "Registrado."))
    return JSONResponse({"ok": True}) if modal else RedirectResponse(f"/carrinhos/{rid}", status_code=303)


# --------------------------------------------------------------------------- simulação de frete por CEP
from ..addons.mooduo_entregas import cotacao as COT  # noqa: E402
from .app import brl as _brl  # noqa: E402


def _fmt_num(d: Decimal) -> str:
    return f"{d.normalize():f}".replace(".", ",")


_CAMPOS_SIMULACAO = ("cep_destino", "logradouro", "numero", "bairro", "cidade", "uf",
                     "peso_kg", "comprimento_cm", "largura_cm", "altura_cm", "valor_declarado")


def _simular_ctx(env, pedido_id: str, valores: dict | None = None, resultados=None, error: str | None = None) -> dict:
    pedido = None
    if pedido_id:
        try:
            pedido = env["venda.pedido"].browse([uuid.UUID(pedido_id)])
        except (ValueError, AttributeError):
            pedido = None
    cliente = ""
    destino = COT.Endereco()
    total = Decimal("0")
    frete_atual = None
    if pedido:
        parceiro = env["core.parceiro"].browse([pedido.parceiro_id]) if pedido.parceiro_id else None
        cliente = parceiro.display_name if parceiro else ""
        destino = COT._endereco_do_parceiro(parceiro)
        total = Decimal(str(pedido.total or 0))
        if getattr(pedido, "frete_valor", None):
            frete_atual = {"servico": pedido.frete_servico or pedido.frete_transportadora or "Frete",
                           "valor_fmt": _brl(Decimal(str(pedido.frete_valor))),
                           "prazo": pedido.frete_prazo or "", "cep": pedido.frete_cep_destino or ""}
    pacote = COT.pacote_padrao(env)
    base = {"cep_destino": destino.cep, "logradouro": destino.logradouro, "numero": destino.numero,
            "bairro": destino.bairro, "cidade": destino.cidade, "uf": destino.uf,
            "peso_kg": _fmt_num(pacote.peso_kg),
            "comprimento_cm": _fmt_num(pacote.comprimento_cm), "largura_cm": _fmt_num(pacote.largura_cm),
            "altura_cm": _fmt_num(pacote.altura_cm), "valor_declarado": _fmt_num(total)}
    if valores:
        base.update(valores)
    return {"pedido_id": str(pedido.id) if pedido else "", "pedido_nome": pedido.nome if pedido else "",
            "cliente": cliente, "valores": base, "resultados": resultados, "error": error,
            "transportadoras": COT.situacao_transportadoras(env), "frete_atual": frete_atual,
            "total_fmt": _brl(total) if pedido else "",
            "voltar": f"/vendas/{pedido.id}" if pedido else "/entregas"}


def _cotacao_da_tela(env, pedido_id: str, valores: dict):
    """Monta a cotação a partir do formulário: CEP é o essencial; endereço completo entra quando informado
    (o Uber Direct exige; os Correios cotam só pelo CEP)."""
    cep = re.sub(r"\D", "", valores["cep_destino"])
    if len(cep) != 8:
        raise FaturaErro("Informe o CEP de destino com 8 números.")
    pacote = COT.Pacote(
        peso_kg=_numero(valores["peso_kg"]) or Decimal("1"),
        comprimento_cm=_numero(valores["comprimento_cm"]) or Decimal("20"),
        largura_cm=_numero(valores["largura_cm"]) or Decimal("15"),
        altura_cm=_numero(valores["altura_cm"]) or Decimal("10"),
        valor_declarado=_numero(valores["valor_declarado"]) or Decimal("0"))
    if pedido_id:
        cotacao = COT.do_pedido(env, uuid.UUID(pedido_id), cep_destino=cep, pacote=pacote)
    else:
        cotacao = COT.PedidoCotacao(origem=COT._endereco_da_empresa(env),
                                    destino=COT.Endereco(cep=cep), pacote=pacote)
    for campo in ("logradouro", "numero", "bairro", "cidade", "uf"):
        if valores.get(campo, "").strip():
            setattr(cotacao.destino, campo, valores[campo].strip())
    return cotacao


@router.get("/entregas/simular", response_class=HTMLResponse)
def simular_form(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        data = _simular_ctx(env, request.query_params.get("pedido", ""))
    return render(request, "entregas_simular.html", ctx, **data)


@router.post("/entregas/simular", response_class=HTMLResponse)
async def simular_cotar(request: Request):
    ctx = load_context(request)
    form = await request.form()
    pedido_id = str(form.get("pedido") or "")
    valores = {k: str(form.get(k) or "") for k in _CAMPOS_SIMULACAO}
    try:
        with env_of(ctx) as env:
            resultados = COT.simular(env, _cotacao_da_tela(env, pedido_id, valores))
            for r in resultados:
                for o in r.opcoes:
                    o.preco_fmt = _brl(o.preco)
            data = _simular_ctx(env, pedido_id, valores=valores, resultados=resultados)
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc)
        with env_of(ctx) as env:
            data = _simular_ctx(env, pedido_id, valores=valores, error=erro)
        resp = render(request, "entregas_simular.html", ctx, **data)
        resp.status_code = 422
        return resp
    return render(request, "entregas_simular.html", ctx, **data)


@router.post("/entregas/simular/escolher")
async def simular_escolher(request: Request):
    """Cliente/operador escolheu uma opção: re-cota no servidor (preço nunca vem da tela) e grava o frete
    no pedido, compondo o total da compra."""
    ctx = load_context(request)
    form = await request.form()
    pedido_id = str(form.get("pedido") or "")
    valores = {k: str(form.get(k) or "") for k in _CAMPOS_SIMULACAO}
    codigo, _, servico = str(form.get("escolha") or "").partition("|")
    try:
        if not pedido_id:
            raise FaturaErro("Abra a simulação a partir de um pedido de venda para aplicar o frete.")
        with env_of(ctx) as env:
            resultados = COT.simular(env, _cotacao_da_tela(env, pedido_id, valores))
            opcao = next((o for r in resultados if r.codigo == codigo
                          for o in r.opcoes if o.servico == servico), None)
            if opcao is None:
                raise FaturaErro("Essa opção de frete não está mais disponível. Simule de novo e escolha outra.")
            COT.aplicar_frete_no_pedido(env, uuid.UUID(pedido_id), opcao,
                                        cep_destino=valores["cep_destino"])
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, (FaturaErro, COT.CotacaoErro)) else friendly_error(exc))
        return RedirectResponse(f"/entregas/simular?pedido={pedido_id}", status_code=303)
    toast(request, "success", f"Frete aplicado ao pedido: {opcao.servico} por {_brl(opcao.preco)}. "
                              "O valor já compõe o total da compra.")
    return RedirectResponse(f"/vendas/{pedido_id}", status_code=303)


@router.post("/entregas/testar/{codigo}")
def testar_transportadora(request: Request, codigo: str):
    """Teste leve das credenciais salvas (só administrador, como quem altera as Configurações)."""
    ctx = load_context(request)
    pedido_id = request.query_params.get("pedido", "")
    volta = f"/entregas/simular?pedido={pedido_id}" if pedido_id else "/entregas/simular"
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores testam as credenciais das transportadoras.")
        return RedirectResponse(volta, status_code=303)
    try:
        with env_of(ctx) as env:
            cotador = next((c for c in COT.cotadores(env) if c.codigo == codigo), None)
            if cotador is None:
                raise COT.CotacaoErro("Transportadora não instalada.")
            mensagem = cotador.testar(env)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, COT.CotacaoErro) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", mensagem)
    return RedirectResponse(volta, status_code=303)


def _botao_simular_frete() -> None:
    """Botão "Simular frete" no pedido de venda, só quando alguma transportadora está instalada."""
    from .records import CONFIG

    cfg = CONFIG.get("venda.pedido") or {}
    original = cfg.get("flow_buttons")
    if original is None or getattr(original, "_com_simular_frete", False):
        return

    def botoes(rec) -> list[dict]:
        out = list(original(rec))
        try:
            instalados = COT.instalados(rec.env)
        except Exception:  # noqa: BLE001
            instalados = set()
        if instalados & set(COT.MODULOS.values()):
            out.append({"url": f"/entregas/simular?pedido={rec.id}", "label": "Simular frete", "method": "get"})
        out.append({"url": f"/entregas/fechamento/{rec.id}", "label": "Fechamento da compra", "method": "get"})
        return out

    botoes._com_simular_frete = True
    cfg["flow_buttons"] = botoes


_botao_simular_frete()


# --------------------------------------------------------------------------- métodos de entrega (admin)
from .records import CONFIG as _RECORDS_CONFIG  # noqa: E402
from .records import _admin_cfg, bulk_archive, form_create, form_new, form_open, form_save, list_page  # noqa: E402

if "entrega.metodo" not in _RECORDS_CONFIG:
    _cfg_metodo = _admin_cfg(
        "/entregas/metodos", "Métodos de entrega", "método de entrega", "métodos de entrega",
        "Cadastrar método",
        empty_text="Cadastre a entrega padrão com valores por cidade e bairro. "
                   "No fechamento, o endereço informado puxa o valor automaticamente.",
        archive_one="deixa de ser usado no fechamento; os pedidos antigos continuam iguais.",
        archive_many="Os métodos selecionados deixam de ser usados no fechamento.")
    _cfg_metodo.update({"app": "entregas", "breadcrumb_root": ("Entregas", "/entregas")})
    _RECORDS_CONFIG["entrega.metodo"] = _cfg_metodo


@router.get("/entregas/metodos", response_class=HTMLResponse)
def metodos_lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                  view: str | None = None, offset: int = 0):
    return list_page(request, "entrega.metodo", q, f, g, view, offset)


@router.get("/entregas/metodos/novo", response_class=HTMLResponse)
def metodos_novo(request: Request):
    return form_new(request, "entrega.metodo")


@router.post("/entregas/metodos")
async def metodos_criar(request: Request):
    return await form_create(request, "entrega.metodo")


@router.post("/entregas/metodos/arquivar")
async def metodos_arquivar_lote(request: Request):
    form = await request.form()
    return bulk_archive(request, "entrega.metodo", form.getlist("ids"),
                        form.get("back") or "/entregas/metodos")


@router.get("/entregas/metodos/{rid:uuid}", response_class=HTMLResponse)
def metodos_abrir(request: Request, rid: uuid.UUID):
    return form_open(request, "entrega.metodo", rid)


@router.post("/entregas/metodos/{rid:uuid}")
async def metodos_salvar(request: Request, rid: uuid.UUID):
    return await form_save(request, "entrega.metodo", rid)


@router.post("/entregas/metodos/{rid:uuid}/arquivar")
def metodos_arquivar(request: Request, rid: uuid.UUID):
    return bulk_archive(request, "entrega.metodo", [str(rid)], "/entregas/metodos")


# --------------------------------------------------------------------------- cupons (admin)
if "entrega.cupom" not in _RECORDS_CONFIG:
    _cfg_cupom = _admin_cfg(
        "/entregas/cupons", "Cupons de desconto", "cupom de desconto", "cupons de desconto",
        "Cadastrar cupom",
        empty_text="Cadastre cupons para o cliente aplicar no fechamento da compra, "
                   "em percentual ou valor fixo, com validade e limite de usos.",
        archive_one="deixa de valer no fechamento; os pedidos antigos continuam iguais.",
        archive_many="Os cupons selecionados deixam de valer no fechamento.")
    _cfg_cupom.update({"app": "entregas", "breadcrumb_root": ("Entregas", "/entregas")})
    _RECORDS_CONFIG["entrega.cupom"] = _cfg_cupom


@router.get("/entregas/cupons", response_class=HTMLResponse)
def cupons_lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                 view: str | None = None, offset: int = 0):
    return list_page(request, "entrega.cupom", q, f, g, view, offset)


@router.get("/entregas/cupons/novo", response_class=HTMLResponse)
def cupons_novo(request: Request):
    return form_new(request, "entrega.cupom")


@router.post("/entregas/cupons")
async def cupons_criar(request: Request):
    return await form_create(request, "entrega.cupom")


@router.post("/entregas/cupons/arquivar")
async def cupons_arquivar_lote(request: Request):
    form = await request.form()
    return bulk_archive(request, "entrega.cupom", form.getlist("ids"),
                        form.get("back") or "/entregas/cupons")


@router.get("/entregas/cupons/{rid:uuid}", response_class=HTMLResponse)
def cupons_abrir(request: Request, rid: uuid.UUID):
    return form_open(request, "entrega.cupom", rid)


@router.post("/entregas/cupons/{rid:uuid}")
async def cupons_salvar(request: Request, rid: uuid.UUID):
    return await form_save(request, "entrega.cupom", rid)


@router.post("/entregas/cupons/{rid:uuid}/arquivar")
def cupons_arquivar(request: Request, rid: uuid.UUID):
    return bulk_archive(request, "entrega.cupom", [str(rid)], "/entregas/cupons")


# --------------------------------------------------------------------------- fechamento da compra (portal)
from ..addons.mooduo_entregas import conta_cliente as CONTA  # noqa: E402
from ..addons.mooduo_entregas import fechamento as FEC  # noqa: E402

_CAMPOS_ENDERECO_FORM = ("cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf")


def _endereco_da_tela(form) -> dict:
    return {campo: str(form.get(campo) or "") for campo in _CAMPOS_ENDERECO_FORM}


def _fechamento_ctx(env, pedido_id, *, endereco=None, endereco_id="", entrega_resultado=None,
                    error=None, forma_id=None, condicao_id=None) -> dict | None:
    d = FEC.resumo(env, pedido_id, endereco=endereco, endereco_id=endereco_id,
                   entrega_resultado=entrega_resultado)
    if d is None:
        return None
    for it in d["itens"]:
        it["quantidade_fmt"] = _qtd(it["quantidade"])
        it["preco_fmt"] = _brl(it["preco_unitario"])
        it["subtotal_fmt"] = _brl(it["subtotal"])
    for campo in ("subtotal", "desconto", "frete", "total", "cupom_desconto"):
        d[campo + "_fmt"] = _brl(d[campo])
    if d.get("metodo_entrega") and d["metodo_entrega"].get("frete_gratis_acima") is not None:
        d["metodo_entrega"]["frete_gratis_acima_fmt"] = _brl(d["metodo_entrega"]["frete_gratis_acima"])
    if entrega_resultado and entrega_resultado.get("valor") is not None:
        entrega_resultado = {**entrega_resultado, "valor_fmt": _brl(entrega_resultado["valor"])}
        d["entrega_resultado"] = entrega_resultado
    d["infinitepay_disponivel"] = _infinitepay_disponivel(env)
    d["pedido_id"] = str(pedido_id)
    d["pedido_nome"] = d["pedido"].nome or "Pedido em aberto"
    d["estado"] = d["pedido"].estado
    d["error"] = error
    if forma_id is not None:
        d["forma_id"] = forma_id
    if condicao_id is not None:
        d["condicao_id"] = condicao_id
    return d


def _infinitepay_disponivel(env) -> bool:
    """Método só aparece com módulo instalado e conta configurada (handle+chave)."""
    try:
        from .app import installed_modules
        if "mooduo_infinitepay" not in installed_modules(env.conn):
            return False
        from ..addons.mooduo_infinitepay import servico as IP
        return IP.disponivel(env)
    except Exception:  # noqa: BLE001 - sem configuração, o método simplesmente não aparece
        return False


def _linha_a_receber(env, fatura_id):
    linhas = env["fin.movimento_linha"].search(Filter.and_(
        Filter.eq("movimento_id", fatura_id), Filter.eq("tipo_linha", "contrapartida")))
    abertas = [ln for ln in linhas if ln.parcela_id]
    if len(abertas) != 1:
        raise FEC.FechamentoErro(
            "O pagamento InfinitePay é de parcela única; esta fatura tem "
            f"{len(abertas)} parcelas. Cobre pelo título em Financeiro › InfinitePay.")
    return abertas[0]


@router.get("/entregas/fechamento/{pedido_id}", response_class=HTMLResponse)
def fechamento_form(request: Request, pedido_id: uuid.UUID):
    ctx = load_context(request)
    endereco_id = request.query_params.get("endereco_id", "")
    try:
        with env_of(ctx) as env:
            prep = FEC.preparar(env, pedido_id, endereco_id or None)
            if prep is None:
                toast(request, "error", "Pedido não encontrado nesta empresa.")
                return RedirectResponse("/vendas", status_code=303)
            d = _fechamento_ctx(env, pedido_id, endereco=prep["endereco"],
                                endereco_id=prep["endereco_id"],
                                entrega_resultado=prep["entrega_resultado"])
    except FEC.FechamentoErro as exc:
        toast(request, "error", str(exc))
        return RedirectResponse(f"/entregas/fechamento/{pedido_id}", status_code=303)
    return render(request, "entregas_fechamento.html", ctx, **d)


@router.post("/entregas/fechamento/{pedido_id}/calcular-entrega", response_class=HTMLResponse)
async def fechamento_calcular_entrega(request: Request, pedido_id: uuid.UUID):
    ctx = load_context(request)
    form = await request.form()
    endereco = _endereco_da_tela(form)
    endereco_id = str(form.get("endereco_id") or "")
    try:
        with env_of(ctx) as env:
            calculo = FEC.calcular_entrega(
                env, pedido_id, endereco, endereco_id=endereco_id or None,
                salvar_endereco=form.get("salvar_endereco") == "1",
                rotulo_endereco=str(form.get("rotulo_endereco") or "Casa"),
                opcao=str(form.get("opcao_entrega") or "entrega"),
                janela=str(form.get("janela") or ""))
            salvo = calculo["endereco_salvo"]
            d = _fechamento_ctx(
                env, pedido_id, endereco=calculo["endereco"],
                endereco_id=salvo["id"] if salvo else endereco_id,
                entrega_resultado=calculo["entrega_resultado"],
                forma_id=str(form.get("forma_pagamento_id") or ""),
                condicao_id=str(form.get("condicao_id") or ""))
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, (FEC.FechamentoErro, FaturaErro)) else friendly_error(exc)
        with env_of(ctx) as env:
            d = _fechamento_ctx(env, pedido_id, endereco=endereco, endereco_id=endereco_id,
                                error=erro,
                                forma_id=str(form.get("forma_pagamento_id") or ""),
                                condicao_id=str(form.get("condicao_id") or ""))
            if d is None:
                toast(request, "error", erro)
                return RedirectResponse("/vendas", status_code=303)
        resp = render(request, "entregas_fechamento.html", ctx, **d)
        resp.status_code = 422
        return resp
    return render(request, "entregas_fechamento.html", ctx, **d)


@router.post("/entregas/fechamento/{pedido_id}/cupom", response_class=HTMLResponse)
async def fechamento_cupom(request: Request, pedido_id: uuid.UUID):
    """Aplica ou remove o cupom e volta ao fechamento com o resumo atualizado."""
    ctx = load_context(request)
    form = await request.form()
    endereco = _endereco_da_tela(form)
    try:
        with env_of(ctx) as env:
            if form.get("remover_cupom") == "1":
                resultado = FEC.remover_cupom(env, pedido_id)["cupom_resultado"]
            else:
                resultado = FEC.aplicar_cupom(env, pedido_id, str(form.get("cupom") or ""))["cupom_resultado"]
            d = _fechamento_ctx(
                env, pedido_id, endereco=endereco,
                endereco_id=str(form.get("endereco_id") or ""),
                entrega_resultado={"situacao": "cupom", "mensagem": resultado["mensagem"]},
                forma_id=str(form.get("forma_pagamento_id") or ""),
                condicao_id=str(form.get("condicao_id") or ""))
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, (FEC.FechamentoErro, FaturaErro)) else friendly_error(exc)
        with env_of(ctx) as env:
            d = _fechamento_ctx(env, pedido_id, endereco=endereco,
                                endereco_id=str(form.get("endereco_id") or ""), error=erro,
                                forma_id=str(form.get("forma_pagamento_id") or ""),
                                condicao_id=str(form.get("condicao_id") or ""))
            if d is None:
                toast(request, "error", erro)
                return RedirectResponse("/vendas", status_code=303)
        resp = render(request, "entregas_fechamento.html", ctx, **d)
        resp.status_code = 422
        return resp
    return render(request, "entregas_fechamento.html", ctx, **d)


@router.post("/entregas/fechamento/{pedido_id}/finalizar")
async def fechamento_finalizar(request: Request, pedido_id: uuid.UUID):
    ctx = load_context(request)
    form = await request.form()
    endereco = _endereco_da_tela(form)
    via_infinitepay = str(form.get("forma_pagamento_id") or "") == "infinitepay"
    try:
        cobranca_id = company_id = None
        with env_of(ctx) as env:
            pedido = env["venda.pedido"].browse([pedido_id])
            if via_infinitepay and not _infinitepay_disponivel(env):
                raise FEC.FechamentoErro(
                    "O pagamento InfinitePay não está configurado nesta empresa. "
                    "Escolha outra forma de pagamento.")
            resultado = FEC.finalizar(
                env, pedido_id,
                pagamento_externo=via_infinitepay,
                forma_pagamento_id="" if via_infinitepay else str(form.get("forma_pagamento_id") or ""),
                condicao_id=str(form.get("condicao_id") or ""),
                endereco=endereco if pedido and pedido.estado == "rascunho" else None,
                endereco_id=str(form.get("endereco_id") or ""),
                salvar_endereco=form.get("salvar_endereco") == "1",
                rotulo_endereco=str(form.get("rotulo_endereco") or "Casa"),
                opcao=str(form.get("opcao_entrega") or "entrega"),
                janela=str(form.get("janela") or ""),
                cupom=str(form.get("cupom") or ""))
            nome = resultado["pedido"].nome or ""
            total_fmt = _brl(resultado["total"])
            if via_infinitepay:
                from ..addons.mooduo_infinitepay import servico as IP
                linha = _linha_a_receber(env, resultado["fatura"].id)
                cobranca_id = IP.reservar(env, linha.id, exigir_acesso=False)
                company_id = env.company_id
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, (FEC.FechamentoErro, FaturaErro)) else friendly_error(exc)
        with env_of(ctx) as env:
            d = _fechamento_ctx(env, pedido_id, endereco=endereco,
                                endereco_id=str(form.get("endereco_id") or ""), error=erro,
                                forma_id=str(form.get("forma_pagamento_id") or ""),
                                condicao_id=str(form.get("condicao_id") or ""))
            if d is None:
                toast(request, "error", erro)
                return RedirectResponse("/vendas", status_code=303)
        resp = render(request, "entregas_fechamento.html", ctx, **d)
        resp.status_code = 422
        return resp
    if via_infinitepay:
        # Link criado server-side (chave/handle nunca vão ao navegador);
        # o pedido só é baixado após payment_check confirmar o pagamento.
        from ..addons.mooduo_infinitepay import servico as IP
        from ..addons.mooduo_infinitepay.cliente import InfinitePayErro
        try:
            url = IP.enviar_cobranca_agora(company_id, cobranca_id)
        except InfinitePayErro as exc:
            toast(request, "error", f"Compra registrada, mas o link InfinitePay não foi gerado: {exc}")
            return RedirectResponse(f"/entregas/fechamento/{pedido_id}/confirmacao", status_code=303)
        return RedirectResponse(url, status_code=303)
    toast(request, "success", f"Compra confirmada: pedido {nome}, total {total_fmt}.")
    return RedirectResponse(f"/entregas/fechamento/{pedido_id}/confirmacao", status_code=303)


@router.post("/entregas/fechamento/{pedido_id}/infinitepay")
async def fechamento_infinitepay(request: Request, pedido_id: uuid.UUID):
    """Pagar (ou retomar o pagamento) de compra já confirmada via InfinitePay."""
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            if not _infinitepay_disponivel(env):
                raise FEC.FechamentoErro("O pagamento InfinitePay não está configurado nesta empresa.")
            d = FEC.resumo(env, pedido_id)
            if d is None:
                raise FEC.FechamentoErro("Pedido não encontrado.")
            from ..addons.mooduo_fatura import servico as FAT
            fatura = FAT._fatura_aberta(env, "venda_id", pedido_id)
            if not fatura or fatura.estado != "lancado":
                raise FEC.FechamentoErro("Confirme a compra antes de pagar com InfinitePay.")
            linha = _linha_a_receber(env, fatura.id)
            from ..addons.mooduo_infinitepay import servico as IP
            cobranca_id, company_id = IP.reservar(env, linha.id, exigir_acesso=False), env.company_id
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, (FEC.FechamentoErro, FaturaErro)) else friendly_error(exc)
        toast(request, "error", erro)
        return RedirectResponse(f"/entregas/fechamento/{pedido_id}", status_code=303)
    from ..addons.mooduo_infinitepay import servico as IP
    from ..addons.mooduo_infinitepay.cliente import InfinitePayErro
    try:
        url = IP.enviar_cobranca_agora(company_id, cobranca_id)
    except InfinitePayErro as exc:
        toast(request, "error", str(exc))
        return RedirectResponse(f"/entregas/fechamento/{pedido_id}/confirmacao", status_code=303)
    return RedirectResponse(url, status_code=303)


@router.get("/entregas/fechamento/{pedido_id}/confirmacao", response_class=HTMLResponse)
def fechamento_confirmacao(request: Request, pedido_id: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        d = _fechamento_ctx(env, pedido_id)
        if d is None:
            toast(request, "error", "Pedido não encontrado nesta empresa.")
            return RedirectResponse("/vendas", status_code=303)
        if d["estado"] != "faturado":
            toast(request, "error", "Esta compra ainda não foi confirmada.")
            return RedirectResponse(f"/entregas/fechamento/{pedido_id}", status_code=303)
        parceiro = CONTA.parceiro_do_usuario(env)
        d["eh_minha_compra"] = bool(parceiro and d["pedido"].parceiro_id == parceiro.id)
        forma = next((f["nome"] for f in d["formas"] if f["id"] == d["forma_id"]), "")
        d["forma_nome"] = forma
    return render(request, "entregas_confirmacao.html", ctx, **d)


# --------------------------------------------------------------------------- área do cliente (minha conta)
def _fmt_data(valor) -> str:
    return valor.strftime("%d/%m/%Y") if hasattr(valor, "strftime") else (str(valor) if valor else "")


def _compra_para_tela(compra: dict) -> dict:
    compra = dict(compra)
    compra["data_fmt"] = _fmt_data(compra.get("data"))
    compra["previsao_fmt"] = _fmt_data(compra.get("previsao"))
    compra["total_fmt"] = _brl(compra["total"])
    compra["subtotal_fmt"] = _brl(compra["subtotal"])
    compra["desconto_fmt"] = _brl(compra["desconto"])
    compra["cupom_desconto_fmt"] = _brl(compra.get("cupom_desconto") or Decimal("0"))
    compra["linha_do_tempo"] = [{**e, "data_fmt": _fmt_data(e.get("data"))}
                                for e in compra.get("linha_do_tempo", [])]
    compra["entrega_fmt"] = _brl(compra["entrega"])
    compra["itens"] = [{**it, "quantidade_fmt": _qtd(it["quantidade"]),
                        "preco_fmt": _brl(it["preco_unitario"]),
                        "subtotal_fmt": _brl(it["subtotal"])} for it in compra["itens"]]
    if "faturas" in compra:
        compra["faturas"] = [{
            **f, "total_fmt": _brl(f["total"]),
            "parcelas": [{**p, "vencimento_fmt": _fmt_data(p["vencimento"]),
                          "valor_fmt": _brl(p["valor"])} for p in f["parcelas"]],
        } for f in compra["faturas"]]
    return compra


def _conta_ctx(env) -> dict:
    parceiro = CONTA.parceiro_do_usuario(env)
    if not parceiro:
        return {"sem_parceiro": True, "cliente": "", "compras": [], "a_caminho": [],
                "para_avaliar": [], "avaliadas": [], "enderecos": [], "formas_aceitas": [],
                "preferencias": [], "formas_usadas": [], "endereco_cadastro": {},
                "endereco_cadastro_texto": ""}
    d = CONTA.resumo(env, parceiro)
    for chave in ("compras", "a_caminho", "para_avaliar", "avaliadas"):
        d[chave] = [_compra_para_tela(c) for c in d[chave]]
    d["sem_parceiro"] = False
    return d


@router.get("/entregas/minha-conta", response_class=HTMLResponse)
def minha_conta(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        d = _conta_ctx(env)
    return render(request, "entregas_minha_conta.html", ctx, **d)


@router.get("/entregas/minha-conta/compras/{pedido_id}", response_class=HTMLResponse)
def minha_compra(request: Request, pedido_id: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        parceiro = CONTA.parceiro_do_usuario(env)
        compra = CONTA.compra(env, parceiro, pedido_id) if parceiro else None
        if compra is None:
            toast(request, "error", "Compra não encontrada na sua conta.")
            return RedirectResponse("/entregas/minha-conta", status_code=303)
        d = {"compra": _compra_para_tela(compra), "cliente": parceiro.display_name}
    return render(request, "entregas_minha_compra.html", ctx, **d)


async def _conta_post(request: Request, acao, sucesso: str, volta: str = "/entregas/minha-conta"):
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            parceiro = CONTA.parceiro_do_usuario(env)
            if not parceiro:
                raise CONTA.ContaClienteErro(
                    "Sua conta ainda não está ligada a um cliente nesta empresa.")
            acao(env, parceiro, form)
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, CONTA.ContaClienteErro) else friendly_error(exc)
        toast(request, "error", erro)
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", sucesso)
    return RedirectResponse(volta, status_code=303)


@router.post("/entregas/minha-conta/enderecos")
async def minha_conta_endereco_salvar(request: Request):
    def acao(env, parceiro, form):
        CONTA.salvar_endereco(
            env, parceiro, _endereco_da_tela(form),
            rotulo=str(form.get("rotulo") or "Casa"),
            padrao=form.get("padrao") == "1",
            endereco_id=str(form.get("endereco_id") or "") or None)
    return await _conta_post(request, acao, "Endereço salvo.", "/entregas/minha-conta#enderecos")


@router.post("/entregas/minha-conta/enderecos/{endereco_id}/padrao")
async def minha_conta_endereco_padrao(request: Request, endereco_id: uuid.UUID):
    return await _conta_post(
        request, lambda env, p, form: CONTA.definir_endereco_padrao(env, p, endereco_id),
        "Endereço padrão atualizado.", "/entregas/minha-conta#enderecos")


@router.post("/entregas/minha-conta/enderecos/{endereco_id}/remover")
async def minha_conta_endereco_remover(request: Request, endereco_id: uuid.UUID):
    return await _conta_post(
        request, lambda env, p, form: CONTA.remover_endereco(env, p, endereco_id),
        "Endereço removido.", "/entregas/minha-conta#enderecos")


@router.post("/entregas/minha-conta/formas-pagamento")
async def minha_conta_forma_salvar(request: Request):
    def acao(env, parceiro, form):
        CONTA.salvar_preferencia_pagamento(
            env, parceiro, str(form.get("forma_id") or ""),
            apelido=str(form.get("apelido") or ""), padrao=form.get("padrao") == "1")
    return await _conta_post(request, acao, "Forma de pagamento preferida salva.",
                             "/entregas/minha-conta#pagamento")


@router.post("/entregas/minha-conta/formas-pagamento/{preferencia_id}/padrao")
async def minha_conta_forma_padrao(request: Request, preferencia_id: uuid.UUID):
    return await _conta_post(
        request, lambda env, p, form: CONTA.definir_preferencia_padrao(env, p, preferencia_id),
        "Forma de pagamento preferida atualizada.", "/entregas/minha-conta#pagamento")


@router.post("/entregas/minha-conta/formas-pagamento/{preferencia_id}/remover")
async def minha_conta_forma_remover(request: Request, preferencia_id: uuid.UUID):
    return await _conta_post(
        request, lambda env, p, form: CONTA.remover_preferencia_pagamento(env, p, preferencia_id),
        "Forma de pagamento removida da sua conta.", "/entregas/minha-conta#pagamento")


@router.post("/entregas/minha-conta/compras/{pedido_id}/avaliar")
async def minha_conta_avaliar(request: Request, pedido_id: uuid.UUID):
    def acao(env, parceiro, form):
        CONTA.avaliar(env, parceiro, pedido_id, form.get("nota"),
                      str(form.get("comentario") or ""))
    return await _conta_post(request, acao, "Obrigado pela avaliação.",
                             f"/entregas/minha-conta/compras/{pedido_id}")


@router.post("/entregas/minha-conta/compras/{pedido_id}/itens/{item_id}/avaliar")
async def minha_conta_avaliar_item(request: Request, pedido_id: uuid.UUID, item_id: uuid.UUID):
    def acao(env, parceiro, form):
        CONTA.avaliar_item(env, parceiro, pedido_id, item_id, form.get("nota"),
                           str(form.get("comentario") or ""))
    return await _conta_post(request, acao, "Obrigado pela avaliação do item.",
                             f"/entregas/minha-conta/compras/{pedido_id}")

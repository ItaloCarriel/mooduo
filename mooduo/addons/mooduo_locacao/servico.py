"""Locação (Fase 1): assinatura, retirada e devolução com estoque, disponibilidade, medidor e fotos.

Quem garante a reserva é o banco (trigger ``loc_item_trava``, com trava por bem): aqui fica a checagem com mensagem clara
e a ordem das operações. Retirada e devolução lançam no estoque pela mesma função das telas de Estoque (``lancar``), com
origem ``locacao``: o bem locado sai da prateleira e volta, não é vendido nem baixado. Não há cobrança nesta fase.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

import psycopg

from mooduo import clock
from mooduo.addons.mooduo_estoque import servico as E
from mooduo.orm import Filter

from .models import SITUACOES_BEM, preco_do_bem

LIMITE_FOTO = 5 * 1024 * 1024
VARIAVEIS = ("cliente", "bem", "inicio", "fim", "numero")
# Itens do checklist simples da retirada e da devolução, por tipo de bem (o que a pessoa confere e marca).
CHECKLIST_PADRAO = {
    "impressora": ["Equipamento limpo e sem avarias", "Cabo de força e de rede", "Bandeja e cartuchos ou toner", "Funcionando"],
    "veiculo": ["Lataria sem avarias", "Pneus e estepe", "Nível de combustível", "Documentos e chave"],
    "equipamento": ["Sem avarias visíveis", "Acessórios completos", "Funcionando"],
}


class LocacaoErro(ValueError):
    pass


def numero_txt(numero) -> str:
    return f"LOC-{int(numero or 0):06d}"


def data_txt(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def leitura_informada(texto) -> int | None:
    """Leitura do medidor digitada (só dígitos). Vazio é ``None``: quem decide se ela é obrigatória é o serviço."""
    s = str(texto or "").strip()
    if not s:
        return None
    if not re.fullmatch(r"\d{1,10}", s):
        raise LocacaoErro("Leitura do medidor inválida: use só números inteiros, sem ponto nem vírgula.")
    return int(s)


def validar_leitura(anterior, nova, referencia: str) -> None:
    """A leitura nova nunca é menor que a anterior: o medidor de páginas só anda para frente."""
    if anterior is not None and nova < anterior:
        raise LocacaoErro(f"A leitura nova ({nova}) é menor que a {referencia} ({anterior}). "
                          "O medidor não volta: confira o número lido na impressora.")


def checklist_padrao(tipo: str) -> list[str]:
    return list(CHECKLIST_PADRAO.get(tipo) or CHECKLIST_PADRAO["equipamento"])


def checklist_marcado(itens: list[str], marcados) -> list[dict]:
    """Checklist gravado: cada item com o que foi marcado (``marcados`` é a lista de posições marcadas)."""
    feitos = {int(i) for i in marcados if str(i).isdigit()}
    return [{"item": texto, "ok": n in feitos} for n, texto in enumerate(itens)]


def renderizar(texto: str, variaveis: dict) -> str:
    """Troca as variáveis conhecidas ({cliente}, {bem}, {inicio}, {fim}, {numero}); o resto do texto fica como está."""
    return re.sub(r"\{(%s)\}" % "|".join(VARIAVEIS), lambda m: str(variaveis[m.group(1)]), texto)


def _contrato(env, contrato_id):
    c = env["loc.contrato"].browse([contrato_id])
    if not c:
        raise LocacaoErro("Contrato não encontrado nesta empresa.")
    return c


def _item(env, item_id):
    it = env["loc.contrato_item"].browse([item_id])
    if not it:
        raise LocacaoErro("Bem do contrato não encontrado nesta empresa.")
    return it


def _bem(env, bem_id):
    bem = env["loc.bem"].browse([bem_id])
    if not bem:
        raise LocacaoErro("Bem não encontrado nesta empresa.")
    return bem


def _itens(env, contrato) -> list:
    return list(env["loc.contrato_item"].search(Filter.eq("contrato_id", contrato.id), order="id"))


itens_do_contrato = _itens  # a tela usa este nome público


def bem_txt(env, bem) -> str:
    produto = env["core.produto"].browse([bem.produto_id])
    return f"{produto.nome} ({bem.identificacao})" if produto else bem.identificacao


def conflito(env, bem_id, inicio, fim, excluir=()) -> str | None:
    """Número do contrato que já reserva o bem nessas datas (``None`` se o bem está livre)."""
    row = env.conn.execute(
        """SELECT 'LOC-' || lpad(c.numero::text, 6, '0')
             FROM loc_contrato_item i JOIN loc_contrato c ON c.id = i.contrato_id
            WHERE i.bem_id = %s AND i.travado AND i.inicio <= %s AND %s <= i.fim
              AND NOT (i.id = ANY(%s::uuid[]))
            LIMIT 1""",
        (bem_id, fim, inicio, [str(i) for i in excluir])).fetchone()
    return row[0] if row else None


def disponibilidade(env, inicio: dt.date, fim: dt.date, tipo: str | None = None, produto_id=None) -> list[dict]:
    """Bens ativos com a situação no período: livre, reservado (com o contrato) ou em manutenção."""
    if fim < inicio:
        raise LocacaoErro("O fim do período é antes do início.")
    rows = env.conn.execute(
        """SELECT b.id, b.identificacao, b.tipo, b.situacao, p.nome, p.sku,
                  (SELECT 'LOC-' || lpad(c.numero::text, 6, '0')
                     FROM loc_contrato_item i JOIN loc_contrato c ON c.id = i.contrato_id
                    WHERE i.bem_id = b.id AND i.travado AND i.inicio <= %(fim)s AND %(inicio)s <= i.fim
                    LIMIT 1) AS reservado_em
             FROM loc_bem b JOIN core_produto p ON p.id = b.produto_id
            WHERE b.company_id = %(cid)s AND b.ativo
              AND (%(tipo)s::text IS NULL OR b.tipo = %(tipo)s::text)
              AND (%(produto)s::uuid IS NULL OR b.produto_id = %(produto)s::uuid)
            ORDER BY p.nome, b.identificacao""",
        {"fim": fim, "inicio": inicio, "cid": env.company_id, "tipo": tipo or None,
         "produto": str(produto_id) if produto_id else None}).fetchall()
    out = []
    for bem_id, ident, tp, sit, produto, sku, reservado in rows:
        if sit == "manutencao":
            status, situacao = "manutencao", "Em manutenção"
        elif reservado:
            status, situacao = "reservado", f"Reservado ({reservado})"
        else:
            status, situacao = "livre", "Livre"
        out.append({"id": bem_id, "identificacao": ident, "tipo": tp, "produto": produto, "sku": sku,
                    "livre": status == "livre", "status": status, "situacao": situacao,
                    "sit_bem": dict(SITUACOES_BEM).get(sit, sit)})
    return out


def clausulas_do_modelo(env, modelo_id) -> list[tuple[str, str, str]]:
    """(seção, título, texto) das cláusulas do modelo, na ordem das seções e das cláusulas. Só o que está ativo."""
    rows = env.conn.execute(
        """SELECT s.nome, cl.titulo, cl.texto
             FROM loc_modelo_secao ms
             JOIN loc_secao s ON s.id = ms.secao_id AND s.ativo
             JOIN loc_secao_clausula sc ON sc.secao_id = s.id
             JOIN loc_clausula cl ON cl.id = sc.clausula_id AND cl.ativo
            WHERE ms.modelo_id = %s
            ORDER BY ms.ordem, ms.id, sc.ordem, sc.id""",
        (modelo_id,)).fetchall()
    return [(s, t, x) for s, t, x in rows]


def assinar(env, contrato) -> None:
    """Rascunho → assinado: copia as cláusulas do modelo (já com as variáveis), fixa quantidade, valor e periodicidade
    de cada bem (se a linha ficou sem valor, pega o da tabela agora) e reserva os bens nas datas.

    Antes de gravar, confere tudo (modelo, período, bens livres, datas dentro do contrato). Se a trava do banco recusar
    mesmo assim (outro usuário reservou ao mesmo tempo), a mensagem vem dela e nada do contrato é gravado."""
    c = _contrato(env, contrato.id)
    if c.estado != "rascunho":
        raise LocacaoErro("Só se assina contrato em rascunho.")
    if not c.modelo_id:
        raise LocacaoErro("Escolha o modelo de contrato antes de assinar.")
    if not c.inicio or not c.fim or c.fim < c.inicio:
        raise LocacaoErro("O período está errado: o fim tem de ser igual ou depois do início.")
    cliente = env["core.parceiro"].browse([c.cliente_id])
    if not cliente:
        raise LocacaoErro("Cliente não encontrado ou sem acesso.")
    itens = _itens(env, c)
    if not itens:
        raise LocacaoErro("Inclua pelo menos um bem no contrato.")
    ids = [i.id for i in itens]
    bens_txt = []
    for it in itens:
        bem = _bem(env, it.bem_id)
        txt = bem_txt(env, bem)
        bens_txt.append(txt)
        if not bem.ativo:
            raise LocacaoErro(f"{txt} está inativo: tire do contrato ou reative o bem.")
        if bem.situacao == "manutencao":
            raise LocacaoErro(f"{txt} está em manutenção e não pode ser reservado.")
        if not it.inicio or not it.fim or it.fim < it.inicio:
            raise LocacaoErro(f"As datas de {txt} estão erradas: o fim tem de ser igual ou depois do início.")
        if not (c.inicio <= it.inicio and it.fim <= c.fim):
            raise LocacaoErro(f"As datas de {txt} têm de ficar dentro do período do contrato "
                              f"({data_txt(c.inicio)} a {data_txt(c.fim)}).")
        outro = conflito(env, it.bem_id, it.inicio, it.fim, excluir=ids)
        if outro:
            raise LocacaoErro(f"{txt} já está reservado no contrato {outro} nessas datas.")
    modelo = env["loc.modelo"].browse([c.modelo_id])
    if not modelo:
        raise LocacaoErro("O modelo de contrato não está disponível nesta empresa.")
    linhas = [] if modelo.xml_relatorio else clausulas_do_modelo(env, c.modelo_id)
    variaveis = {"cliente": cliente.nome, "bem": "; ".join(bens_txt), "inicio": data_txt(c.inicio),
                 "fim": data_txt(c.fim), "numero": numero_txt(c.numero)}
    try:
        with env.conn.transaction():                     # savepoint: a recusa do banco desfaz só o que é deste assinar
            for ordem, (secao, titulo, texto) in enumerate(linhas, 1):
                env["loc.contrato_clausula"].create({
                    "contrato_id": c.id, "ordem": ordem, "secao_nome": secao, "titulo": titulo,
                    "texto": renderizar(texto, variaveis)})
            for it in itens:
                bem = _bem(env, it.bem_id)
                snap = {"travado": True, "produto_id": bem.produto_id}
                if it.valor_unitario is None:
                    preco = preco_do_bem(env, it.bem_id, it.periodicidade)
                    if preco:
                        snap.update(valor_unitario=preco[0], periodicidade=it.periodicidade or preco[1])
                env["loc.contrato_item"].browse([it.id]).write(snap)
            from . import contrato_relatorio as CR
            from .models import CONGELAR_RELATORIO

            c = _contrato(env, c.id)
            doc = CR.congelar(CR.documento(env, c))
            token = CONGELAR_RELATORIO.set(True)
            try:
                c.write({"estado": "assinado", "assinado_em": clock.now(), "relatorio_congelado": doc})
            finally:
                CONGELAR_RELATORIO.reset(token)
    except psycopg.errors.CheckViolation as exc:
        raise LocacaoErro(exc.diag.message_primary or "Bem reservado nessas datas.") from exc


def cancelar(env, contrato) -> None:
    """Cancela o contrato e solta os bens. Com bem já retirado, a devolução vem antes."""
    c = _contrato(env, contrato.id)
    if c.estado not in ("rascunho", "assinado"):
        raise LocacaoErro("Só se cancela contrato em rascunho ou assinado. Com bem retirado, faça a devolução antes.")
    itens = _itens(env, c)
    if any(i.estado == "retirado" for i in itens):
        raise LocacaoErro("Há bem retirado neste contrato. Faça a devolução antes de cancelar.")
    for it in itens:
        env["loc.contrato_item"].browse([it.id]).write({"estado": "cancelado", "travado": False})
    c.write({"estado": "cancelado"})


def validar_fotos(arquivos) -> list[tuple[str, bytes, str]]:
    """Confere cada foto antes de qualquer gravação: tamanho e formato (pelos bytes, não pelo nome)."""
    out = []
    for nome, dados in arquivos:
        if not dados:
            continue
        nome = nome or "arquivo"
        if len(dados) > LIMITE_FOTO:
            raise LocacaoErro(f"Foto grande demais: {nome} (máximo 5 MB).")
        mime = _formato_foto(dados)
        if not mime:
            raise LocacaoErro(f"{nome} não é foto aceita: use JPG, PNG, WEBP ou GIF.")
        out.append((nome, dados, mime))
    return out


def _formato_foto(dados: bytes) -> str | None:
    if dados[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if dados[:4] == b"GIF8":
        return "image/gif"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    return None


def _gravar_fotos(env, item, tipo: str, fotos: list[tuple[str, bytes, str]]) -> None:
    for nome, dados, mime in fotos:
        env["loc.foto"].create({"item_id": item.id, "tipo": tipo, "nome": nome[:120], "mime": mime,
                                "tamanho": len(dados), "dados": dados, "criado_em": clock.now()})


def retirar(env, item, *, leitura=None, checklist=None, fotos=()) -> None:
    """Retirada: saída de 1 unidade no estoque, medidor inicial (impressora), checklist e fotos. O bem vira locado."""
    it = _item(env, item.id)
    c = _contrato(env, it.contrato_id)
    if c.estado not in ("assinado", "em_andamento"):
        raise LocacaoErro("Assine o contrato antes de retirar o bem.")
    if it.estado != "pendente":
        raise LocacaoErro("Este bem já foi retirado ou não está mais no contrato.")
    fotos_ok = validar_fotos(fotos)
    bem = _bem(env, it.bem_id)
    txt = bem_txt(env, bem)
    if not bem.ativo or bem.situacao != "disponivel":
        situacao = dict(SITUACOES_BEM).get(bem.situacao, bem.situacao) if bem.ativo else "inativo"
        raise LocacaoErro(f"{txt} não está disponível para retirada ({situacao.lower()}).")
    impressora = bem.tipo == "impressora"
    if impressora:
        if leitura is None:
            raise LocacaoErro("Informe a leitura do medidor da impressora na retirada.")
        validar_leitura(bem.medidor, leitura, "última leitura registrada no bem")
    else:
        leitura = None
    E.lancar(env, produto_id=bem.produto_id, tipo="saida", quantidade_=Decimal(1), parceiro_id=c.cliente_id,
             motivo="locacao", origem="locacao", origem_id=c.id,
             observacao=f"Retirada do contrato {numero_txt(c.numero)}: {bem.identificacao}")
    it.write({"estado": "retirado", "retirada_em": clock.now(), "retirada_por": env.user_id,
              "leitura_inicial": leitura, "checklist_retirada": checklist or []})
    vals_bem = {"situacao": "locado"}
    if impressora:
        vals_bem["medidor"] = leitura
    bem.write(vals_bem)
    if c.estado == "assinado":
        c.write({"estado": "em_andamento"})
    _gravar_fotos(env, it, "retirada", fotos_ok)


def devolver(env, item, *, leitura=None, checklist=None, fotos=()) -> None:
    """Devolução: entrada de 1 unidade no estoque, medidor final (impressora), checklist e fotos. Solta a reserva."""
    it = _item(env, item.id)
    if it.estado != "retirado":
        raise LocacaoErro("Este bem não está retirado.")
    c = _contrato(env, it.contrato_id)
    fotos_ok = validar_fotos(fotos)
    bem = _bem(env, it.bem_id)
    impressora = bem.tipo == "impressora"
    if impressora:
        if leitura is None:
            raise LocacaoErro("Informe a leitura final do medidor da impressora na devolução.")
        validar_leitura(it.leitura_inicial, leitura, "leitura da retirada")
    else:
        leitura = None
    E.lancar(env, produto_id=bem.produto_id, tipo="entrada", quantidade_=Decimal(1), parceiro_id=c.cliente_id,
             motivo="devolucao_locacao", origem="locacao", origem_id=c.id,
             observacao=f"Devolução do contrato {numero_txt(c.numero)}: {bem.identificacao}")
    it.write({"estado": "devolvido", "travado": False, "devolucao_em": clock.now(), "devolucao_por": env.user_id,
              "leitura_final": leitura, "checklist_devolucao": checklist or []})
    vals_bem = {"situacao": "disponivel"}
    if impressora:
        vals_bem["medidor"] = leitura
    bem.write(vals_bem)
    if not any(i.estado in ("pendente", "retirado") for i in _itens(env, c)):
        c.write({"estado": "encerrado"})
    _gravar_fotos(env, it, "devolucao", fotos_ok)

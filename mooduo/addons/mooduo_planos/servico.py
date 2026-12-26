"""Planos: publicar, encerrar e criar versão nova; o resumo da versão vigente na lista de planos.

Publicar confere o que a especificação pede (preço presente, ao menos um módulo, módulos que existem e podem ser
instalados, vigência sem sobreposição) e só então grava. O banco repete as travas (``0001_planos.sql``): versão
publicada não muda e vigências publicadas do mesmo plano não se sobrepõem.
"""

from __future__ import annotations

import datetime as dt

from mooduo import clock
from mooduo.orm import Filter

from .models import PlanoErro, modulos_conhecidos

# Copiados da versão de origem para a versão nova (os ids nos gateways não: preço novo, id novo).
CAMPOS_COPIADOS = (
    "trial_dias", "visivel_site", "ordem", "destaque", "selo", "botao_rotulo", "botao_link", "item_lc116",
    "codigo_trib_nacional", "nbs", "descricao_fiscal", "conta_receita", "conta_receita_diferida",
    "taxa_implantacao_centavos", "reajuste_indice", "reajuste_data_base", "desconto_tipo", "desconto_percentual",
    "desconto_valor_centavos", "desconto_prazo_meses",
)
LINHAS = {"pln.preco": ("periodicidade", "valor_centavos", "moeda"),
          "pln.limite": ("chave", "tipo", "valor", "ilimitado", "rotulo_site", "ordem"),
          "pln.item": ("tipo", "modulo", "rotulo", "incluido", "valor_addon_centavos", "periodicidade_addon", "ramo",
                       "ordem")}


def centavos_txt(valor) -> str | None:
    """9990 → 'R$ 99,90'; None → None."""
    if valor is None:
        return None
    reais, cent = divmod(int(valor), 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{cent:02d}"


def data_txt(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def _intervalo_txt(v) -> str:
    return f"{data_txt(v.valido_de)} a {data_txt(v.valido_ate) or 'sem fim'}"


def _sobrepoe(a_de, a_ate, b_de, b_ate) -> bool:
    fim = dt.date.max
    return a_de <= (b_ate or fim) and b_de <= (a_ate or fim)


def pendencias_para_publicar(env, versao) -> list[str]:
    """O que impede a publicação, em frases curtas (lista vazia: pode publicar)."""
    erros: list[str] = []
    if versao.estado != "rascunho":
        return ["Só a versão em rascunho é publicada."]
    precos = env["pln.preco"].search(Filter.eq("versao_id", versao.id))
    if not precos:
        erros.append("Cadastre ao menos um preço (mensal ou anual) na aba Preços.")
    itens = env["pln.item"].search(Filter.eq("versao_id", versao.id))
    if not any(i.tipo == "modulo" for i in itens):
        erros.append("Inclua ao menos um módulo na aba Módulos e add-ons.")
    conhecidos = modulos_conhecidos()
    faltam = sorted({i.modulo for i in itens if i.modulo not in conhecidos})
    if faltam:
        erros.append(f"Módulos que não existem ou não podem ser instalados: {', '.join(faltam)}.")
    outras = env["pln.versao"].search(Filter.and_(Filter.eq("plano_id", versao.plano_id),
                                                   Filter.ne("estado", "rascunho"), Filter.ne("id", versao.id)))
    for o in outras:
        if _sobrepoe(versao.valido_de, versao.valido_ate, o.valido_de, o.valido_ate):
            erros.append(f"A vigência se sobrepõe à versão {o.numero} ({_intervalo_txt(o)}). Ajuste o Válido até "
                         f"da versão {o.numero} ou o Válido de desta.")
    return erros


def publicar(env, versao) -> None:
    env.acesso.exigir("pln.versao", "write")
    env.conn.execute("SELECT 1 FROM pln_versao WHERE id = %s FOR UPDATE", (versao.id,))
    versao = env["pln.versao"].browse([versao.id])             # relida com a trava: outra publicação já pode ter passado
    erros = pendencias_para_publicar(env, versao)
    if erros:
        raise PlanoErro(" ".join(erros))
    cur = env.conn.execute("""UPDATE pln_versao SET estado = 'publicada', publicado_em = %s, publicado_por = %s
                               WHERE id = %s AND estado = 'rascunho'""", (clock.now(), env.user_id, versao.id))
    if cur.rowcount != 1:
        raise PlanoErro("Esta versão já foi publicada por outra pessoa. Recarregue a tela.")
    atualizar_resumo(env, versao.plano_id)


def encerrar(env, versao) -> None:
    """A versão fica válida até hoje (inclusive) e deixa de ser vendida a partir de amanhã; as assinaturas que já
    existem continuam nela. Uma versão que ainda não começou termina no próprio dia de início."""
    env.acesso.exigir("pln.versao", "write")
    env.conn.execute("SELECT 1 FROM pln_versao WHERE id = %s FOR UPDATE", (versao.id,))
    versao = env["pln.versao"].browse([versao.id])
    if versao.estado != "publicada":
        raise PlanoErro("Só a versão publicada é encerrada.")
    hoje = clock.hoje(env)
    fim = max(versao.valido_de, min(versao.valido_ate or hoje, hoje))
    cur = env.conn.execute("""UPDATE pln_versao SET estado = 'encerrada', valido_ate = %s, encerrado_em = %s
                               WHERE id = %s AND estado = 'publicada'""", (fim, clock.now(), versao.id))
    if cur.rowcount != 1:
        raise PlanoErro("Esta versão já foi encerrada por outra pessoa. Recarregue a tela.")
    atualizar_resumo(env, versao.plano_id)


def nova_versao(env, plano, origem=None):
    """Versão nova em rascunho, copiada da origem (ou da última versão do plano): preços, limites, módulos, vitrine
    e fiscal. Começa no dia seguinte ao fim da origem, ou hoje se a origem não tem fim."""
    env.acesso.exigir("pln.versao", "create")
    if origem is None:
        origem = env["pln.versao"].search(Filter.eq("plano_id", plano.id), order="numero desc", limit=1)
        origem = origem if origem else None
    hoje = clock.hoje(env)
    vals: dict = {"plano_id": plano.id}
    if origem is not None:
        vals.update({c: getattr(origem, c) for c in CAMPOS_COPIADOS})
        vals["valido_de"] = max(hoje, origem.valido_ate + dt.timedelta(days=1)) if origem.valido_ate else hoje
    else:
        vals["valido_de"] = hoje
    nova = env["pln.versao"].create(vals)
    if origem is not None:
        for modelo, campos in LINHAS.items():
            linhas = env[modelo].search(Filter.eq("versao_id", origem.id))
            if linhas:
                env[modelo].create_batch([{"versao_id": nova.id, **{c: getattr(linha, c) for c in campos}}
                                          for linha in linhas])
    atualizar_resumo(env, plano.id)
    return nova


def _vigente(versoes, hoje):
    """A versão em vigor hoje; sem ela, a próxima a entrar; sem ela, a última encerrada."""
    valendo = [v for v in versoes if v.estado != "rascunho" and _sobrepoe(v.valido_de, v.valido_ate, hoje, hoje)]
    if valendo:
        return valendo[0]
    futuras = sorted((v for v in versoes if v.estado == "publicada" and v.valido_de > hoje), key=lambda v: v.valido_de)
    if futuras:
        return futuras[0]
    passadas = sorted((v for v in versoes if v.estado != "rascunho"), key=lambda v: v.valido_de, reverse=True)
    return passadas[0] if passadas else None


def atualizar_resumo(env, plano_id) -> None:
    """Grava na linha do plano o resumo da versão vigente (situação, preços, vitrine) que a lista mostra."""
    with env.acesso.sistema():
        versoes = list(env["pln.versao"].search(Filter.eq("plano_id", plano_id)))
        v = _vigente(versoes, clock.hoje(env))
        if v is None:
            env.conn.execute("""UPDATE pln_plano SET situacao = 'rascunho', versao_vigente_id = NULL,
                                       preco_mensal_txt = NULL, preco_anual_txt = NULL, visivel_site = false
                                 WHERE id = %s""", (plano_id,))
            return
        ativo = bool(env.conn.execute("SELECT ativo FROM pln_plano WHERE id = %s", (plano_id,)).fetchone()[0])
        precos = {p.periodicidade: p.valor_centavos for p in env["pln.preco"].search(Filter.eq("versao_id", v.id))}
        situacao = "publicada" if v.estado == "publicada" else "encerrada"
        env.conn.execute("""UPDATE pln_plano SET situacao = %s, versao_vigente_id = %s, preco_mensal_txt = %s,
                                   preco_anual_txt = %s, visivel_site = %s, ordem = %s
                             WHERE id = %s""",
                         (situacao, v.id, centavos_txt(precos.get("mensal")), centavos_txt(precos.get("anual")),
                          bool(ativo and v.visivel_site and v.estado == "publicada"), v.ordem, plano_id))

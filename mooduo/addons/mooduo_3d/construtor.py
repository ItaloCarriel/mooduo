"""Personalizador 3D, etapa E5a: construtor de modelos da empresa (design-e5.md e revisão do Arquiteto, Q1 a Q6).

* Q1: o trabalho em andamento mora na versão ainda não publicada (``m3d_modelo_versao`` com ``publicado_em`` nulo, no
  máximo uma por modelo). A migração 0003 só adiciona ``rascunho jsonb`` e o índice. ``receita`` guarda sempre a última
  receita válida; ``rascunho`` guarda o que está sendo editado e pode estar inválido. Publicar valida no servidor, copia
  para ``receita``, projeta os parâmetros em ``m3d_parametro``, grava ``publicado_em``/``publicado_por`` e limpa o
  rascunho, numa transação. Quem alterou e quando voltam na resposta do salvar, sem coluna extra.
* Q2: modelo da empresa: quem cria, edita, valida, publica e arquiva é o Administrador do Personalizador 3D. O Usuário
  não entra no construtor. Modelo global (empresa vazia) é só leitura aqui: gravar global exige o caminho do Curador na
  central, que depende do núcleo (RLS e papéis) e não faz parte da E5a.
* Q5: nada global por migração. O pacote JSON importa como rascunho da empresa (licença e autor preservados).
* Q6: variantes mínimas (nome, valores, padrão, ordem), do modelo e não da versão, revalidadas ao publicar.
* A5 do #362: editar um modelo publicado não muda ``m3d_modelo.estado`` (os projetos dele não trocam de aba).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from mooduo.orm import AccessError, DomainError

from . import acesso as A3
from . import exemplos as X3
from . import receitas as R3

RASCUNHO_BYTES_MAX = 256 * 1024
PACOTE_BYTES_MAX = 2 * 1024 * 1024
PACOTE_MODELOS_MAX = 50
FORMATO_PACOTE = "mooduo-3d-pacote"
EXTREMOS_MAX = 30
VARIANTES_MAX = 30
RE_CODIGO = re.compile(r"^[a-z0-9][a-z0-9-]{1,59}$")
ABAS = (("rascunho", "Rascunho"), ("publicado", "Publicado"), ("arquivado", "Arquivado"))
SECOES_PARAMETRO = ("essencial", "cores", "forma", "avancado")
UNIDADES_PARAMETRO = ("mm", "graus", "%", "—")
NOME_MAX = 80

# Formas-base do "Novo modelo" (design-e5 §3.1): as receitas de exemplo que vêm com o módulo, mais uma placa vazia.
FORMAS_BASE = (
    ("placa_nome", "Placa com nome", "Placa retangular com um nome em relevo."),
    ("medalhao_texto", "Medalhão", "Disco com texto no centro."),
    ("chaveiro_nome", "Chaveiro", "Chaveiro com nome e argola."),
    ("tag_pet", "Tag de pet", "Tag com nome e telefone."),
    ("enfeite_natal", "Enfeite", "Enfeite para pendurar."),
)


def _agora():
    return datetime.now(timezone.utc)


def exigir_administrador(env) -> None:
    """Q2: só o Administrador do Personalizador 3D (e o sistema) entra no construtor da empresa. O Curador Mooduo não:
    publicar global pede o RLS do núcleo e fica fora da E5a."""
    env.acesso.exigir("m3d.modelo", "read")
    if env.user_id is not None and not A3.e_admin_empresa(env.acesso):
        raise AccessError("Só o Administrador do Personalizador 3D cria e publica modelos.")


def formas_base() -> list[dict]:
    exemplos = {cod.removeprefix(X3.PREFIXO).replace("-", "_"): rec for cod, (_n, rec) in X3.receitas_exemplo().items()}
    return [{"codigo": c, "nome": n, "descricao": d, "receita": exemplos[c]} for c, n, d in FORMAS_BASE if c in exemplos]


def _receita_base(forma: str) -> dict:
    for f in formas_base():
        if f["codigo"] == forma:
            return json.loads(json.dumps(f["receita"]))
    raise DomainError("Escolha uma forma-base.")


# --------------------------------------------------------------------------- leitura
def _linha_modelo(env, modelo_id, travar: bool = False) -> dict:
    """O modelo da empresa (nunca o global: Q2), com a versão publicada e a versão em preparo. LookupError se não houver;
    AccessError se for global."""
    exigir_administrador(env)
    row = env.conn.execute(
        "SELECT id, company_id, codigo, nome, estado, versao_publicada_id, ativo, licenca, autor_nome, descricao, tags"
        " FROM m3d_modelo WHERE id = %s", (str(modelo_id),)).fetchone()
    if not row or not row[6]:
        raise LookupError("Modelo não encontrado.")
    if row[1] is None:
        raise AccessError("Modelo Mooduo só se grava na central.")
    if str(row[1]) != str(env.company_id):
        raise LookupError("Modelo não encontrado.")
    if travar:   # depois de saber que é da empresa (o FOR UPDATE esconderia o global, que é só leitura)
        env.conn.execute("SELECT 1 FROM m3d_modelo WHERE id = %s FOR UPDATE", (str(modelo_id),))
        row = env.conn.execute(
            "SELECT id, company_id, codigo, nome, estado, versao_publicada_id, ativo, licenca, autor_nome, descricao, tags"
            " FROM m3d_modelo WHERE id = %s", (str(modelo_id),)).fetchone()
    m = dict(zip(("id", "company_id", "codigo", "nome", "estado", "versao_publicada_id", "ativo", "licenca", "autor_nome",
                  "descricao", "tags"), row, strict=True))
    m["id"] = str(m["id"])
    pub = env.conn.execute("SELECT id, numero, receita FROM m3d_modelo_versao WHERE id = %s",
                           (str(m["versao_publicada_id"]),)).fetchone() if m["versao_publicada_id"] else None
    prep = env.conn.execute(
        """SELECT id, numero, receita, rascunho FROM m3d_modelo_versao
            WHERE modelo_id = %s AND publicado_em IS NULL""", (m["id"],)).fetchone()
    m["publicada"] = {"id": str(pub[0]), "numero": pub[1], "receita": pub[2]} if pub else None
    m["preparo"] = ({"id": str(prep[0]), "numero": prep[1], "receita": prep[2], "rascunho": prep[3]} if prep else None)
    return m


def abrir(env, modelo_id) -> dict:
    """Dados do construtor: o rascunho em andamento (ou a receita da versão em preparo, ou a publicada) e a versão base
    (número publicado de onde o rascunho saiu, para detectar publicação concorrente)."""
    m = _linha_modelo(env, modelo_id)
    prep, pub = m["preparo"], m["publicada"]
    if prep:
        rascunho = prep["rascunho"] if prep["rascunho"] is not None else prep["receita"]
    else:
        rascunho = pub["receita"] if pub else {"schema": 1, "unidade": "mm", "parametros": [], "partes": []}
    m["rascunho"] = rascunho
    m["base"] = pub["numero"] if pub else 0
    m["tem_rascunho"] = bool(prep and prep["rascunho"] is not None)
    m["variantes"] = variantes(env, m["id"])
    return m


def lista(env, aba: str = "", q: str = "") -> list[dict]:
    """Modelos da empresa para a administração (nunca os globais), com a situação e se há rascunho em andamento."""
    exigir_administrador(env)
    termo = "%" + (q or "").strip() + "%"
    rows = env.conn.execute(
        """SELECT m.id, m.codigo, m.nome, m.estado, v.numero, p.rascunho IS NOT NULL OR (p.id IS NOT NULL AND v.id IS NULL),
                  coalesce(v.publicado_em, m.criado_em)
             FROM m3d_modelo m
             LEFT JOIN m3d_modelo_versao v ON v.id = m.versao_publicada_id
             LEFT JOIN m3d_modelo_versao p ON p.modelo_id = m.id AND p.publicado_em IS NULL
            WHERE m.ativo AND m.company_id = %s AND (m.nome ILIKE %s OR m.codigo ILIKE %s)
            ORDER BY m.nome, m.id""", (env.company_id, termo, termo)).fetchall()
    out = [{"id": str(r[0]), "codigo": r[1], "nome": r[2], "estado": r[3], "versao": r[4], "em_edicao": bool(r[5]),
            "alterado_em": r[6]} for r in rows]
    return [x for x in out if x["estado"] == aba] if aba in dict(ABAS) else out


def contagem(env, q: str = "") -> dict:
    todos = lista(env, "", q)
    return {a: sum(1 for x in todos if x["estado"] == a) for a, _r in ABAS}


# --------------------------------------------------------------------------- criar, salvar, descartar
def _codigo_livre(env, codigo: str) -> bool:
    return not env.conn.execute(
        "SELECT 1 FROM m3d_modelo WHERE ativo AND company_id = %s AND lower(btrim(codigo)) = lower(btrim(%s))",
        (env.company_id, codigo)).fetchone()


def _codigo_de(nome: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:50]
    return s if len(s) >= 2 else "modelo"


def _proximo_codigo(env, base: str) -> str:
    cod, n = base, 2
    while not _codigo_livre(env, cod):
        cod, n = f"{base[:50]}-{n}", n + 1
    return cod


def criar(env, dados: dict) -> dict:
    """Novo modelo a partir de uma forma-base: modelo em rascunho e a versão 1 em preparo (receita = forma-base)."""
    exigir_administrador(env)
    nome = str(dados.get("nome") or "").strip()[:NOME_MAX]
    erros = []
    if not nome:
        erros.append(R3.erro("valor_obrigatorio", chave="nome", campo="nome"))
    codigo = str(dados.get("codigo") or "").strip().lower()
    if codigo and not RE_CODIGO.match(codigo):
        erros.append(R3.erro("valor_invalido", chave="codigo", campo="codigo"))
    elif codigo and not _codigo_livre(env, codigo):
        erros.append(R3.erro("valor_invalido", chave="codigo", campo="codigo") | {"mensagem": "Já existe um modelo com este código."})
    if erros:
        from .editor import ValoresInvalidos

        raise ValoresInvalidos(erros)
    receita = _receita_base(str(dados.get("forma") or ""))
    return _criar_rascunho(env, nome, codigo or _proximo_codigo(env, _codigo_de(nome)), receita)


def _criar_rascunho(env, nome: str, codigo: str, receita: dict, extra: dict | None = None) -> dict:
    m = env["m3d.modelo"].create({"codigo": codigo, "nome": nome, "estado": "rascunho", "criado_por": env.user_id,
                                  "criado_em": _agora(), **(extra or {})})
    env["m3d.modelo_versao"].create({"modelo_id": m.id, "numero": 1, "receita": receita, "rascunho": receita})
    return {"id": str(m.id), "codigo": codigo}


def _tamanho(obj) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def salvar_rascunho(env, modelo_id, rascunho, base: int | None = None, nome: str | None = None) -> dict:
    """Grava o rascunho (sem validar: a pessoa salva no meio do caminho). Cria a versão em preparo se o modelo publicado
    ainda não tem uma (número = publicada + 1, receita = a publicada). Recusa se outra pessoa publicou depois que o
    rascunho foi aberto (``base`` diferente da versão publicada). Não muda a situação do modelo (A5)."""
    if not isinstance(rascunho, dict):
        raise DomainError("O rascunho precisa ser um objeto JSON.")
    if _tamanho(rascunho) > RASCUNHO_BYTES_MAX:
        raise DomainError(f"Rascunho grande demais (máximo {RASCUNHO_BYTES_MAX // 1024} KB).")
    m = _linha_modelo(env, modelo_id, travar=True)
    _conferir_base(m, base)
    agora = _agora()
    if m["preparo"]:
        env["m3d.modelo_versao"].browse([m["preparo"]["id"]]).write({"rascunho": rascunho})
    else:
        if not m["publicada"]:   # pragma: no cover - modelo sem versão nenhuma (só por SQL)
            raise DomainError("Modelo sem versão: crie de novo pelo construtor.")
        env["m3d.modelo_versao"].create({"modelo_id": m["id"], "numero": m["publicada"]["numero"] + 1,
                                         "receita": m["publicada"]["receita"], "rascunho": rascunho})
    if nome is not None:
        nome = str(nome).strip()[:NOME_MAX]
        if nome and nome != m["nome"]:
            env["m3d.modelo"].browse([m["id"]]).write({"nome": nome})
    return {"salvo_em": agora.isoformat(), "bytes": _tamanho(rascunho)}


def _conferir_base(m: dict, base) -> None:
    atual = m["publicada"]["numero"] if m["publicada"] else 0
    if base is not None and int(base) != atual:
        raise DomainError("Há uma versão mais nova publicada. Recarregue o construtor.")


def descartar(env, modelo_id) -> None:
    """Descarta o rascunho. Modelo já publicado: apaga a versão em preparo (o gatilho da 0001 permite). Nunca
    publicado: o rascunho volta para a última receita válida da versão 1."""
    m = _linha_modelo(env, modelo_id, travar=True)
    if not m["preparo"]:
        return
    if m["publicada"]:
        env.conn.execute("DELETE FROM m3d_modelo_versao WHERE id = %s AND publicado_em IS NULL", (m["preparo"]["id"],))
    else:
        env["m3d.modelo_versao"].browse([m["preparo"]["id"]]).write({"rascunho": None})


# --------------------------------------------------------------------------- validar e publicar
def _limites(env):
    from .editor import limites_empresa

    return limites_empresa(env)


def erros_variantes(env, modelo_id, receita: dict) -> list[dict]:
    """Q6: cada variante ativa conferida contra os parâmetros da receita nova. Chave que sumiu ou valor fora do limite
    vira erro ``variante_invalida`` com o nome da variante (mesmo formato do validador)."""
    chaves = {p.get("chave") for p in receita.get("parametros") or [] if isinstance(p, dict)}
    out = []
    for v in variantes(env, modelo_id):
        valores = v["valores"] if isinstance(v["valores"], dict) else {}
        sobra = sorted(k for k in valores if k not in chaves)
        _vals, erros = R3.normalizar_valores(receita, valores)
        if sobra or erros:
            detalhe = [f"o campo {k} não existe mais" for k in sobra] + [f"{e.get('chave')}: {e.get('mensagem')}" for e in erros]
            out.append({"codigo": "variante_invalida", "chave": "variante", "variante": v["id"], "variante_nome": v["nome"],
                        "mensagem": f"A variante “{v['nome']}” não serve na versão nova: " + "; ".join(detalhe) + ".",
                        "dica": "Corrija os valores da variante ou desative-a antes de publicar."})
    return out


def casos_extremos(receita: dict) -> list[dict]:
    """Valores para a geração de conferência no navegador (revisão do Arquiteto §7): os padrões, cada número no mínimo e
    no máximo (um de cada vez), todos no mínimo, todos no máximo e o texto mais longo. Teto de EXTREMOS_MAX casos."""
    params = [p for p in receita.get("parametros") or [] if isinstance(p, dict) and isinstance(p.get("chave"), str)]
    base = {p["chave"]: p.get("padrao") for p in params}
    nums = [p for p in params if p.get("tipo") in ("numero", "inteiro") and R3._num(p.get("min")) and R3._num(p.get("max"))]
    casos = [{"nome": "Padrões", "valores": dict(base)}]
    if nums:
        casos.append({"nome": "Todos no mínimo", "valores": base | {p["chave"]: p["min"] for p in nums}})
        casos.append({"nome": "Todos no máximo", "valores": base | {p["chave"]: p["max"] for p in nums}})
    textos = [p for p in params if p.get("tipo") == "texto" and isinstance(p.get("max_len"), int) and p["max_len"] > 0]
    if textos:
        casos.append({"nome": "Texto mais longo", "valores": base | {p["chave"]: "W" * p["max_len"] for p in textos}})
    for p in nums:
        rot = p.get("rotulo") or p["chave"]
        casos.append({"nome": f"{rot} no mínimo", "valores": base | {p["chave"]: p["min"]}})
        casos.append({"nome": f"{rot} no máximo", "valores": base | {p["chave"]: p["max"]}})
    return casos[:EXTREMOS_MAX]


def validar(env, modelo_id) -> dict:
    """Validação do servidor (mesmo validador de receitas.py) e a lista de casos para a geração no navegador."""
    m = abrir(env, modelo_id)
    erros = R3.validar_receita(m["rascunho"], _limites(env))
    if not erros:
        erros = erros_variantes(env, m["id"], m["rascunho"])
    return {"ok": not erros, "erros": erros, "casos": casos_extremos(m["rascunho"]) if not erros else []}


def _parametros(receita: dict) -> list[dict]:
    out = []
    for i, p in enumerate(receita.get("parametros") or []):
        tipo = p["tipo"]
        numerico = tipo in ("numero", "inteiro")
        unidade = p.get("unidade") if p.get("unidade") in UNIDADES_PARAMETRO else ("—" if numerico else None)
        out.append({"chave": p["chave"], "rotulo": p["rotulo"], "tipo": tipo, "unidade": unidade,
                    "minimo": p.get("min") if numerico else None, "maximo": p.get("max") if numerico else None,
                    "passo": p.get("passo") if numerico and R3._num(p.get("passo")) and p["passo"] > 0 else None,
                    "padrao": p.get("padrao"), "opcoes": p.get("opcoes"),
                    "ajuda": (p.get("ajuda") or p["rotulo"]).strip() or p["rotulo"],
                    "plano_exigido": p.get("plano") or None,
                    "secao": p.get("secao") if p.get("secao") in SECOES_PARAMETRO else "essencial",
                    "ordem": (i + 1) * 10, "obrigatorio": bool(p.get("obrigatorio"))})
    return out


def publicar(env, modelo_id, base: int | None = None) -> dict:
    """Publica o rascunho como versão N+1, numa transação, com o modelo travado (FOR UPDATE): duas publicações ao mesmo
    tempo não passam juntas (a segunda espera e encontra a base mudada ou nada em preparo). Valida de novo no servidor,
    revalida as variantes (Q6), projeta os parâmetros e só então grava publicado_em (o gatilho da 0001 tranca a versão).
    Modelo arquivado não publica (desarquive antes). Modelo publicado continua publicado (A5)."""
    from .editor import ValoresInvalidos

    m = _linha_modelo(env, modelo_id, travar=True)
    _conferir_base(m, base)
    if m["estado"] == "arquivado":
        raise DomainError("Modelo arquivado: desarquive antes de publicar.")
    prep = m["preparo"]
    if not prep:
        raise DomainError("Nada para publicar: não há rascunho em andamento.")
    receita = prep["rascunho"] if prep["rascunho"] is not None else prep["receita"]
    erros = R3.validar_receita(receita, _limites(env)) or erros_variantes(env, m["id"], receita)
    if erros:
        raise ValoresInvalidos(erros)
    numero_max = env.conn.execute("SELECT max(numero) FROM m3d_modelo_versao WHERE modelo_id = %s",
                                  (m["id"],)).fetchone()[0]
    if prep["numero"] != numero_max or (m["publicada"] and prep["numero"] != m["publicada"]["numero"] + 1):
        raise DomainError("Há uma versão mais nova publicada. Recarregue o construtor.")
    V = env["m3d.modelo_versao"].browse([prep["id"]])
    V.write({"receita": receita})
    env.conn.execute("DELETE FROM m3d_parametro WHERE versao_id = %s", (prep["id"],))   # versão ainda em preparo
    P = env["m3d.parametro"]
    for row in _parametros(receita):
        P.create({"versao_id": prep["id"], **row})
    V.write({"publicado_em": _agora(), "publicado_por": env.user_id, "rascunho": None})
    env["m3d.modelo"].browse([m["id"]]).write({"estado": "publicado", "versao_publicada_id": prep["id"]})
    return {"numero": prep["numero"], "versao_id": prep["id"]}


def arquivar(env, modelo_id, arquivado: bool = True) -> str:
    """Arquivar: nada novo nasce do modelo; os projetos seguem com o dono (E4b). Desarquivar volta a publicado se já
    houve versão publicada; senão, a rascunho."""
    m = _linha_modelo(env, modelo_id, travar=True)
    estado = "arquivado" if arquivado else ("publicado" if m["publicada"] else "rascunho")
    env["m3d.modelo"].browse([m["id"]]).write({"estado": estado})
    return estado


# --------------------------------------------------------------------------- variantes (Q6, mínimas)
def variantes(env, modelo_id) -> list[dict]:
    rows = env.conn.execute(
        """SELECT id, nome, valores, padrao, ordem FROM m3d_variante WHERE modelo_id = %s AND ativo AND company_id = %s
            ORDER BY ordem, nome, id""", (str(modelo_id), env.company_id)).fetchall()
    return [{"id": str(r[0]), "nome": r[1], "valores": r[2] or {}, "padrao": r[3], "ordem": r[4]} for r in rows]


def salvar_variante(env, modelo_id, dados: dict) -> dict:
    """Cria ou altera uma variante. Os valores são conferidos contra o rascunho atual (o "ver como cliente" do
    construtor); ao publicar, todas são conferidas de novo contra a receita nova."""
    from .editor import ValoresInvalidos

    m = abrir(env, modelo_id)
    nome = str(dados.get("nome") or "").strip()[:NOME_MAX]
    if not nome:
        raise ValoresInvalidos([R3.erro("valor_obrigatorio", chave="nome_variante", campo="nome_variante")])
    receita = m["rascunho"]
    if R3.validar_receita(receita, _limites(env)):
        raise DomainError("Corrija a receita antes de salvar uma variante.")
    vals, erros = R3.normalizar_valores(receita, dados.get("valores"))
    if erros:
        raise ValoresInvalidos(erros)
    V = env["m3d.variante"]
    padrao = bool(dados.get("padrao"))
    if padrao:
        for v in m["variantes"]:
            if v["padrao"] and v["id"] != dados.get("id"):
                V.browse([v["id"]]).write({"padrao": False})
    row = {"nome": nome, "valores": vals, "padrao": padrao}
    if isinstance(dados.get("ordem"), int):
        row["ordem"] = dados["ordem"]
    if dados.get("id"):
        if str(dados["id"]) not in {v["id"] for v in m["variantes"]}:
            raise LookupError("Variante não encontrada.")
        V.browse([str(dados["id"])]).write(row)
        vid = str(dados["id"])
    else:
        if len(m["variantes"]) >= VARIANTES_MAX:
            raise DomainError(f"No máximo {VARIANTES_MAX} variantes por modelo.")
        row.setdefault("ordem", (max([v["ordem"] for v in m["variantes"]] or [0]) + 10))
        vid = str(V.create({"modelo_id": m["id"], **row}).id)
    return {"id": vid, "nome": nome, "valores": vals, "padrao": padrao}


def desativar_variante(env, modelo_id, variante_id) -> None:
    m = _linha_modelo(env, modelo_id)
    if str(variante_id) not in {v["id"] for v in variantes(env, m["id"])}:
        raise LookupError("Variante não encontrada.")
    env["m3d.variante"].browse([str(variante_id)]).write({"ativo": False, "padrao": False})


# --------------------------------------------------------------------------- miniatura do modelo
def salvar_miniatura_modelo(env, modelo_id, dados: bytes) -> dict:
    """Miniatura do modelo (catálogo), tirada pelo construtor depois de publicar, com a mesma função do visor. A linha
    antiga sai como a do projeto (A7/A17). ``_apagar`` é (armazenamento, chave) para a rota apagar o arquivo do disco
    depois do commit (A18); não vai para o JSON."""
    from mooduo.addons.mooduo_mensagens import armazenamento

    from .editor import _apagar_miniatura_orfa, recodificar_miniatura

    m = _linha_modelo(env, modelo_id)
    webp = recodificar_miniatura(dados)
    arquivo_id = armazenamento.guardar(env, env.company_id, webp, "miniatura.webp")[0]
    anterior = env.conn.execute("SELECT miniatura_arquivo_id FROM m3d_modelo WHERE id = %s", (m["id"],)).fetchone()[0]
    env["m3d.modelo"].browse([m["id"]]).write({"miniatura_arquivo_id": arquivo_id})
    apagar = _apagar_miniatura_orfa(env, anterior) if anterior and str(anterior) != str(arquivo_id) else None
    return {"miniatura": True, "bytes": len(webp), "_apagar": tuple(apagar) if apagar else None}


def miniatura_modelo(env, modelo_id) -> tuple[bytes, str] | None:
    """(conteúdo, mime) da miniatura de um modelo que a empresa enxerga (o da empresa ou o global). None sem miniatura."""
    env.acesso.exigir("m3d.modelo", "read")
    row = env.conn.execute(
        """SELECT miniatura_arquivo_id FROM m3d_modelo WHERE id = %s AND ativo
              AND (company_id IS NULL OR company_id = %s)""", (str(modelo_id), env.company_id)).fetchone()
    if not row or not row[0]:
        return None
    from mooduo.addons.mooduo_mensagens import armazenamento

    achado = armazenamento.ler(env, str(row[0]))
    return (achado[0], achado[1] or "image/webp") if achado else None


# --------------------------------------------------------------------------- pacote JSON (D3, Q5)
def exportar_pacote(env, ids: list[str]) -> dict:
    """Pacote com a receita publicada de cada modelo da empresa (ou o rascunho válido, se ainda não publicou) e as
    variantes. Sem ativo binário (fonte, malha): a malha entra pela E5b."""
    exigir_administrador(env)
    modelos = []
    for mid in ids[:PACOTE_MODELOS_MAX]:
        m = abrir(env, mid)
        receita = m["publicada"]["receita"] if m["publicada"] else m["rascunho"]
        if R3.validar_receita(receita):
            continue
        modelos.append({"codigo": m["codigo"], "nome": m["nome"], "descricao": m["descricao"], "tags": m["tags"] or [],
                        "licenca": m["licenca"], "autor": m["autor_nome"], "hash_receita": R3.hash_receita(receita),
                        "receita": receita,
                        "variantes": [{"nome": v["nome"], "valores": v["valores"], "padrao": v["padrao"], "ordem": v["ordem"]}
                                      for v in m["variantes"]]})
    return {"formato": FORMATO_PACOTE, "versao": 1, "modelos": modelos}


def ler_pacote(dados: bytes) -> dict:
    if len(dados) > PACOTE_BYTES_MAX:
        raise DomainError(f"Pacote grande demais (máximo {PACOTE_BYTES_MAX // (1024 * 1024)} MB).")
    try:
        pacote = json.loads(dados.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise DomainError("O arquivo não é um pacote JSON do Personalizador 3D.") from None
    if not isinstance(pacote, dict) or pacote.get("formato") != FORMATO_PACOTE or pacote.get("versao") != 1:
        raise DomainError("O arquivo não é um pacote JSON do Personalizador 3D (formato ou versão desconhecidos).")
    if not isinstance(pacote.get("modelos"), list) or not pacote["modelos"]:
        raise DomainError("O pacote não tem modelos.")
    if len(pacote["modelos"]) > PACOTE_MODELOS_MAX:
        raise DomainError(f"No máximo {PACOTE_MODELOS_MAX} modelos por pacote.")
    return pacote


def importar_pacote(env, pacote: dict, como_copia: bool = False) -> dict:
    """Importa cada modelo como RASCUNHO da empresa (nunca publica, nunca grava global: Q5). Recusa o pacote inteiro se
    alguma receita for inválida. Código já cadastrado ou repetido no arquivo: recusa, salvo se ``como_copia``."""
    from .editor import ValoresInvalidos

    exigir_administrador(env)
    env.acesso.exigir("m3d.modelo", "create")
    erros, repetidos = [], []
    vistos = set()
    for i, item in enumerate(pacote["modelos"]):
        if not isinstance(item, dict):
            erros.append({"codigo": "receita_invalida", "chave": f"modelo_{i + 1}", "mensagem": f"Modelo {i + 1} malformado."})
            continue
        cod = str(item.get("codigo") or "").strip().lower()
        nome = str(item.get("nome") or "").strip()
        if not RE_CODIGO.match(cod) or not nome:
            erros.append({"codigo": "valor_invalido", "chave": f"modelo_{i + 1}",
                          "mensagem": f"Modelo {i + 1}: código ou nome inválido."})
            continue
        for e in R3.validar_receita(item.get("receita")):
            erros.append(e | {"modelo": cod, "mensagem": f"{cod}: {e.get('mensagem')}"})
        if cod in vistos or not _codigo_livre(env, cod):
            repetidos.append(cod)
        vistos.add(cod)
    if erros:
        raise ValoresInvalidos(erros[:50])
    if repetidos and not como_copia:
        raise DomainError("Códigos já cadastrados ou repetidos no pacote: " + ", ".join(dict.fromkeys(repetidos))
                          + ". Importe como cópia para criar com outro código.")
    criados = []
    for item in pacote["modelos"]:
        cod = str(item["codigo"]).strip().lower()
        if not _codigo_livre(env, cod):
            if not como_copia:
                raise DomainError(f"O código {cod} já existe. Nenhuma cópia foi criada.")
            cod = _proximo_codigo(env, cod[:50] + "-copia")
        licenca = item.get("licenca") if item.get("licenca") in ("mooduo", "empresa", "cc_by", "cc_by_sa", "outra") else "outra"
        extra = {"licenca": licenca, "autor_nome": (str(item.get("autor") or "").strip()[:NOME_MAX] or None),
                 "descricao": (str(item.get("descricao") or "")[:2000] or None),
                 "tags": [str(t)[:40] for t in item.get("tags") or [] if isinstance(t, str)][:20]}
        novo = _criar_rascunho(env, str(item["nome"]).strip()[:NOME_MAX], cod, item["receita"], extra)
        receita = item["receita"]
        for v in (item.get("variantes") or [])[:VARIANTES_MAX]:
            if not isinstance(v, dict) or not str(v.get("nome") or "").strip():
                continue
            vals, verr = R3.normalizar_valores(receita, v.get("valores"))
            if verr:
                continue
            env["m3d.variante"].create({"modelo_id": novo["id"], "nome": str(v["nome"]).strip()[:NOME_MAX], "valores": vals,
                                        "padrao": bool(v.get("padrao")),
                                        "ordem": v["ordem"] if isinstance(v.get("ordem"), int) else 10})
        criados.append(novo)
    return {"criados": criados}

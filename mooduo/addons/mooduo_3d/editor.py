"""Editor e projetos do Personalizador 3D (etapa E3; plano do Arquiteto §5.3 a §5.5 e §6).

* O navegador gera a peça (motor em ``motor/``, num Web Worker com tempo-limite); o servidor guarda receita, valores e
  projetos.
* Os arquivos do motor e da tela saem por rotas do módulo com a "chave" no caminho (versão do motor + resumo do
  conteúdo): cache longo (immutable) sem servir arquivo velho depois de uma atualização.
* Valores salvos passam por ``receitas.normalizar_valores`` com o plano da empresa (D21: campo bloqueado volta ao padrão).
* Ajustes salvos seguem a D22 (``acesso.conferir_preset``, no próprio modelo); excluir = arquivar.
* Projeto: o Usuário mexe nos seus; o Administrador do Personalizador 3D vê e mexe em todos da empresa. Editar um
  projeto "Baixado" o devolve a "Salvo" (Design, rev. 1.1).
* Exportação (E4a): o worker gera de novo e escreve STL/OBJ/3MF no navegador; o servidor só registra os metadados
  (m3d_exportacao, D5: sem guardar o arquivo), confere formato, partes, triângulos e a caixa efetiva (D26) e passa o
  projeto a "Baixado".
* Os arquivos do motor e da tela também saem pré-comprimidos (.br/.gz gerados na primeira requisição e guardados em
  disco por chave), escolhidos pelo Accept-Encoding, com Content-Encoding e Vary (ressalva do Arquiteto, sem app.py).
"""

from __future__ import annotations

import functools
import gzip
import hashlib
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mooduo.orm import AccessError, DomainError
from mooduo.orm.domain import Filter, Raw

try:   # brotli vem como dependência do servidor web; sem ele, só gzip
    import brotli
except ImportError:   # pragma: no cover
    brotli = None

from . import acesso as A3
from . import planos as P3
from . import receitas as R

AQUI = Path(__file__).resolve().parent
MOTOR = AQUI / "motor"
ESTATICOS = AQUI / "static"

# Só estes tipos e pastas saem pelas rotas (os testes do motor, motor/testes/, ficam de fora).
TIPOS = {".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".wasm": "application/wasm",
         ".ttf": "font/ttf", ".json": "application/json", ".css": "text/css; charset=utf-8"}
PASTAS_MOTOR = ("", "vendor", "fontes")
EXT_MOTOR = (".js", ".mjs", ".wasm", ".ttf", ".json")
EXT_ESTATICO = (".js", ".css")
RE_NOME_ARQUIVO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")

# Paleta fixa do MVP (Design, respostas rev. 1.1). A empresa pode trocar pela configuração "personalizador_3d.paleta"
# (lista de {"nome", "cor"}); o editor mostra também a cor atual e a padrão do modelo, se estiverem fora dela.
CHAVE_PALETA = "personalizador_3d.paleta"
PALETA_PADRAO = [("Branco", "#FFFFFF"), ("Preto", "#1D1D1F"), ("Cinza", "#A1A1A6"), ("Vermelho", "#B42318"),
                 ("Azul", "#0062CC"), ("Verde", "#0B6B57"), ("Dourado", "#C9A227")]
# As 8 fontes OFL da resposta 7 ao Design (arquivos em motor/fontes/, origem em ORIGEM.txt).
ROTULOS_FONTE = {"Inter-Bold": "Inter Negrito", "Nunito-Bold": "Nunito Arredondada", "Fredoka-Bold": "Fredoka",
                 "Montserrat-Bold": "Montserrat", "Poppins-Bold": "Poppins", "Oswald-Bold": "Oswald Condensada",
                 "BebasNeue-Regular": "Bebas Neue Letreiro", "Pacifico-Regular": "Pacifico Cursiva"}
ROTULOS_FORMA = {"estrela": "Estrela", "esfera": "Bola", "coracao": "Coração", "placa_arredondada": "Placa",
                 "caixa": "Caixa", "cilindro": "Cilindro", "poligono_regular": "Polígono"}
SECOES = [("essencial", "Essencial"), ("cores", "Cores"), ("forma", "Forma"), ("avancado", "Avançado")]
ESTADOS = {"rascunho": "Rascunho", "salvo": "Salvo", "baixado": "Baixado", "modelo_arquivado": "Modelo arquivado",
           "encomendado": "Encomendado"}
NOME_MAX = 120
TEMPO_LIMITE_MS = 20000      # o editor encerra o worker que passar disto (parecer A5)
LIMITE_AUTO_MS = 1500        # prévia automática acima disto duas vezes seguidas -> modo botão (adendo rev. 1.2)


class ValoresInvalidos(DomainError):
    """Valores recusados ao salvar; "erros" no formato comum ({chave, parte, operacao, codigo, mensagem, valores})."""

    def __init__(self, erros: list[dict]):
        self.erros = erros
        super().__init__("Corrija os campos marcados: " + ", ".join(sorted({str(e.get("chave")) for e in erros})))


# --------------------------------------------------------------------------- arquivos do motor e da tela
def _arquivos_servidos() -> list[Path]:
    out = [p for pasta in PASTAS_MOTOR for p in sorted((MOTOR / pasta).glob("*")) if p.is_file() and p.suffix in EXT_MOTOR]
    out += [p for p in sorted(ESTATICOS.glob("*")) if p.is_file() and p.suffix in EXT_ESTATICO]
    return out


@functools.lru_cache(maxsize=1)
def chave_arquivos() -> str:
    """"1.0.0-<12 hex>": versão do motor + resumo de todos os arquivos servidos (muda a cada atualização deles)."""
    h = hashlib.sha256()
    for p in _arquivos_servidos():
        h.update(p.relative_to(AQUI).as_posix().encode())
        h.update(p.read_bytes())
    return f"{R.motor_versao()}-{h.hexdigest()[:12]}"


def _arquivo(raiz: Path, caminho: str, pastas: tuple[str, ...], exts: tuple[str, ...]) -> tuple[Path, str] | None:
    partes = (caminho or "").split("/")
    if not 1 <= len(partes) <= 2 or not all(RE_NOME_ARQUIVO.match(p) for p in partes) or ".." in caminho:
        return None
    pasta = "/".join(partes[:-1])
    ext = Path(partes[-1]).suffix
    if pasta not in pastas or ext not in exts:
        return None
    alvo = (raiz / caminho).resolve()
    if not alvo.is_relative_to(raiz) or not alvo.is_file():
        return None
    return alvo, TIPOS[ext]


def arquivo_motor(chave: str, caminho: str) -> tuple[Path, str] | None:
    """Arquivo do motor pedido pelo navegador, ou None (chave velha, pasta/tipo fora da lista, caminho com "..")."""
    if chave != chave_arquivos():
        return None
    return _arquivo(MOTOR, caminho, PASTAS_MOTOR, EXT_MOTOR)


def arquivo_estatico(chave: str, nome: str) -> tuple[Path, str] | None:
    if chave != chave_arquivos():
        return None
    return _arquivo(ESTATICOS, nome, ("",), EXT_ESTATICO)


# --------------------------------------------------------------------------- pré-compressão (.br / .gz)
COMPRIMIVEIS = (".js", ".mjs", ".wasm", ".ttf", ".json", ".css")
_NAO_COMPENSA: set[str] = set()


def pasta_comprimidos() -> Path:
    """Pasta do próprio serviço (parecer A2 do #361): MOODUO_3D_COMPRIMIDOS ou <dados do nó>/mooduo_3d/comprimidos
    (/app/data no Docker, volume que sobrevive ao restart). Nunca o /tmp compartilhado: o arquivo comprimido que já
    existe é servido sem conferir o conteúdo. Criada com permissão 0700."""
    from mooduo.config import _diretorio_de_dados

    pasta = Path(os.environ.get("MOODUO_3D_COMPRIMIDOS") or _diretorio_de_dados() / "mooduo_3d" / "comprimidos")
    if not pasta.is_dir():
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    return pasta


def codificacoes_aceitas(accept_encoding: str) -> list[str]:
    """"br" e/ou "gzip", na ordem de preferência do servidor (br primeiro), que o cabeçalho Accept-Encoding aceita (q > 0)."""
    q = {}
    for item in (accept_encoding or "").lower().split(","):
        nome, _, resto = item.strip().partition(";")
        valor = 1.0
        if resto.strip().startswith("q="):
            try:
                valor = float(resto.strip()[2:])
            except ValueError:
                valor = 0.0
        if nome:
            q[nome.strip()] = valor
    estrela = q.get("*", 0.0)
    return [c for c in ("br", "gzip") if q.get(c, estrela) > 0 and (c != "br" or brotli is not None)]


def _comprimir(dados: bytes, cod: str) -> bytes:
    if cod == "br":
        return brotli.compress(dados, quality=11)
    return gzip.compress(dados, compresslevel=9, mtime=0)


def versao_comprimida(alvo: Path, accept_encoding: str) -> tuple[Path, str | None]:
    """(arquivo a servir, Content-Encoding ou None). A versão comprimida é gerada na primeira requisição e fica em
    disco em <pasta>/<chave>/<caminho>.br|.gz (troca de chave = arquivos novos); se não ficar menor, serve o original."""
    if alvo.suffix not in COMPRIMIVEIS:
        return alvo, None
    rel = alvo.relative_to(AQUI).as_posix()
    for cod in codificacoes_aceitas(accept_encoding):
        marca = f"{chave_arquivos()}/{rel}.{cod}"
        if marca in _NAO_COMPENSA:
            continue
        try:
            destino = pasta_comprimidos() / chave_arquivos() / (rel + (".br" if cod == "br" else ".gz"))
            if not destino.is_file():
                dados = alvo.read_bytes()
                comp = _comprimir(dados, cod)
                if len(comp) >= len(dados) * 0.95:
                    _NAO_COMPENSA.add(marca)
                    continue
                destino.parent.mkdir(parents=True, exist_ok=True)
                _gravar_atomico(destino, comp)
        except OSError:
            # A13 do #361: disco cheio, sem permissão ou volume só leitura não derrubam o motor; serve sem compressão.
            import logging

            logging.getLogger("mooduo.3d").warning("cache de compressão indisponível; servindo %s sem compressão", rel,
                                                   exc_info=True)
            return alvo, None
        return destino, cod
    return alvo, None


def _gravar_atomico(destino: Path, dados: bytes) -> None:
    """B1 do #361: nome temporário único por processo, thread e uuid (rotas síncronas rodam em várias threads do mesmo
    processo) e os.replace atômico. Se a troca falhar mas outra requisição já deixou o arquivo pronto, vale o dela."""
    tmp = destino.with_name(f"{destino.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(dados)
        os.replace(tmp, destino)
    except OSError:
        if not destino.is_file():
            raise
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def pre_comprimir_tudo() -> dict[str, int]:
    """Gera de uma vez as versões .br/.gz de todos os arquivos servidos. Chamado em segundo plano quando as rotas do
    módulo carregam (A4 do #361: o primeiro usuário depois do deploy não paga o brotli 11 do .wasm) e por
    `python -m mooduo.addons.mooduo_3d.editor --pre-comprimir` na implantação."""
    feitos = {"br": 0, "gzip": 0}
    for p in _arquivos_servidos():
        for cod in ("br", "gzip"):
            if versao_comprimida(p, cod)[1] == cod:
                feitos[cod] += 1
    feitos["chaves_apagadas"] = limpar_chaves_antigas()
    return feitos


RE_CHAVE = re.compile(r"^\d+\.\d+\.\d+-[0-9a-f]{12}$")


def limpar_chaves_antigas() -> int:
    """A12 do #361: apaga, dentro de pasta_comprimidos(), só as pastas de chave (formato "1.0.0-<12 hex>") diferentes
    da atual. Nada fora dessa pasta nem com outro nome é tocado. Falha de disco só vai para o log."""
    import shutil

    atual, apagadas = chave_arquivos(), 0
    try:
        for d in pasta_comprimidos().iterdir():
            if d.is_dir() and not d.is_symlink() and d.name != atual and RE_CHAVE.match(d.name):
                shutil.rmtree(d, ignore_errors=True)
                apagadas += 1
    except OSError:
        return apagadas
    return apagadas


_PRE_COMPRESSAO = {"iniciada": False}


def pre_comprimir_em_segundo_plano() -> None:
    """Uma vez por processo, numa thread daemon; erro só vai para o log (a rota continua comprimindo sob demanda)."""
    if _PRE_COMPRESSAO["iniciada"] or os.environ.get("MOODUO_3D_SEM_PRE_COMPRESSAO"):
        return
    _PRE_COMPRESSAO["iniciada"] = True

    def rodar():
        import logging

        try:
            logging.getLogger("mooduo.3d").info("pré-compressão do motor 3D: %s", pre_comprimir_tudo())
        except Exception:   # noqa: BLE001 - fundo: não derruba nada, a rota comprime sob demanda
            logging.getLogger("mooduo.3d").exception("pré-compressão do motor 3D falhou")

    threading.Thread(target=rodar, name="m3d-pre-compressao", daemon=True).start()


def fontes_disponiveis() -> dict[str, str]:
    """Fontes que o motor tem no servidor: {id: rótulo}."""
    return {p.stem: ROTULOS_FONTE.get(p.stem, p.stem) for p in sorted((MOTOR / "fontes").glob("*.ttf"))}


# --------------------------------------------------------------------------- modelo, paleta e campos
def _dict(row, nomes):
    return dict(zip(nomes, row, strict=True))


def modelo_editor(env, modelo_id) -> dict:
    """Modelo publicado e visível no catálogo da empresa, com a versão publicada. LookupError se não houver."""
    env.acesso.exigir("m3d.modelo", "read")
    row = env.conn.execute(
        """SELECT m.id, m.nome, m.company_id IS NULL, c.nome, v.id, v.numero, v.receita
             FROM m3d_modelo m
             JOIN m3d_modelo_versao v ON v.id = m.versao_publicada_id
             LEFT JOIN m3d_categoria c ON c.id = m.categoria_id
            WHERE m.id = %(id)s AND m.ativo AND m.estado = 'publicado'
              AND (m.company_id IS NULL OR m.company_id = %(cid)s)
              AND NOT EXISTS (SELECT 1 FROM m3d_modelo_oculto o
                               WHERE o.modelo_id = m.id AND o.company_id = %(cid)s AND o.ativo)""",
        {"id": str(modelo_id), "cid": env.company_id}).fetchone()
    if not row:
        raise LookupError("Modelo não encontrado no catálogo.")
    return _dict(row, ("id", "nome", "global", "categoria", "versao_id", "versao", "receita")) | {"arquivado": False}


def _modelo_da_versao(env, versao_id) -> dict:
    row = env.conn.execute(
        """SELECT m.id, m.nome, m.company_id IS NULL, c.nome, v.id, v.numero, v.receita,
                  NOT (m.ativo AND m.estado = 'publicado')
             FROM m3d_modelo_versao v JOIN m3d_modelo m ON m.id = v.modelo_id
             LEFT JOIN m3d_categoria c ON c.id = m.categoria_id
            WHERE v.id = %s""", (str(versao_id),)).fetchone()
    if not row:
        raise LookupError("Modelo do projeto não encontrado.")
    return _dict(row, ("id", "nome", "global", "categoria", "versao_id", "versao", "receita", "arquivado"))


def receita_da_versao(env, modelo_id, numero: int) -> dict:
    """Receita de uma versão: de modelo da empresa, a publicada de um global ou a usada por um projeto da empresa."""
    env.acesso.exigir("m3d.modelo", "read")
    row = env.conn.execute(
        """SELECT v.receita FROM m3d_modelo_versao v JOIN m3d_modelo m ON m.id = v.modelo_id
            WHERE m.id = %(id)s AND v.numero = %(n)s
              AND (m.company_id = %(cid)s OR v.id = m.versao_publicada_id
                   OR EXISTS (SELECT 1 FROM m3d_projeto p WHERE p.versao_id = v.id AND p.company_id = %(cid)s))""",
        {"id": str(modelo_id), "n": int(numero), "cid": env.company_id}).fetchone()
    if not row:
        raise LookupError("Versão não encontrada.")
    return row[0]


def variantes(env, modelo_id) -> list[dict]:
    rows = env.conn.execute(
        """SELECT id, nome, valores, padrao FROM m3d_variante
            WHERE modelo_id = %s AND ativo AND (company_id IS NULL OR company_id = %s)
            ORDER BY ordem, nome, id""", (str(modelo_id), env.company_id)).fetchall()
    return [_dict(r, ("id", "nome", "valores", "padrao")) | {"id": str(r[0])} for r in rows]


def paleta(env) -> list[tuple[str, str]]:
    # settings_value existe em todo banco (mooduo_settings): sem try, para um erro não abortar a transação da tela (A12)
    row = env.conn.execute(
        """SELECT value FROM settings_value WHERE key = %s AND (company_id = %s OR company_id IS NULL)
             AND deleted_at IS NULL AND value IS NOT NULL ORDER BY company_id NULLS LAST LIMIT 1""",
        (CHAVE_PALETA, env.company_id)).fetchone()
    if row and isinstance(row[0], list):
        cores = [(str(c.get("nome") or c.get("cor")), str(c["cor"]).upper()) for c in row[0]
                 if isinstance(c, dict) and R.RE_COR.match(str(c.get("cor", "")))]
        if cores:
            return cores
    return list(PALETA_PADRAO)


CHAVE_CAIXA = "personalizador_3d.caixa_max_mm"


def limites_empresa(env) -> dict | None:
    """Limite de tamanho da empresa (D26), na configuração "personalizador_3d.caixa_max_mm": um número (mm, vale para
    x, y e z) ou [x, y, z]. Sem configuração: None (vale o padrão de 250 mm). O motor nunca passa de 350."""
    row = env.conn.execute(
        """SELECT value FROM settings_value WHERE key = %s AND (company_id = %s OR company_id IS NULL)
             AND deleted_at IS NULL AND value IS NOT NULL ORDER BY company_id NULLS LAST LIMIT 1""",
        (CHAVE_CAIXA, env.company_id)).fetchone()
    v = row[0] if row else None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = [v, v, v]
    if isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0
                                                   for x in v):
        return {"caixa_max_mm": [float(x) for x in v]}
    return None


def _num_br(v) -> str:
    if isinstance(v, bool) or v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).replace(".", ",")


def bloqueados(env, receita: dict) -> list[str]:
    """Códigos de plano que a empresa não tem, entre os que a receita cita (MVP: nenhum, D10/D21)."""
    codigos = {p.get("plano") for p in receita.get("parametros") or [] if p.get("plano")}
    return sorted(c for c in codigos if not P3.campo_liberado(env, c))


def secoes(env, receita: dict, valores: dict, *, imagem=False) -> list[dict]:
    """Os campos da receita agrupados como na tela (Essencial, Cores, Forma, Avançado), já com o valor atual."""
    cores = paleta(env)
    nomes_cor = {h: n for n, h in cores}
    fontes = fontes_disponiveis()
    grupos: dict[str, list[dict]] = {k: [] for k, _ in SECOES}
    for p in receita.get("parametros") or []:
        if p["tipo"] == "imagem" and not imagem:
            continue
        plano = p.get("plano")
        travado = bool(plano) and not P3.campo_liberado(env, plano)
        v = valores.get(p["chave"], p.get("padrao"))
        c = {"chave": p["chave"], "rotulo": p.get("rotulo") or p["chave"], "tipo": p["tipo"], "ajuda": p.get("ajuda") or "",
             "valor": v, "padrao": p.get("padrao"), "bloqueado": travado,
             "selo": P3.selo(env.conn, plano) if travado else None}
        if p["tipo"] in ("numero", "inteiro"):
            un = p.get("unidade") or ""
            c |= {"min": p["min"], "max": p["max"], "passo": p.get("passo") or (1 if p["tipo"] == "inteiro" else 0.1),
                  "unidade": "" if un == "—" else un, "valor_txt": _num_br(v), "min_txt": _num_br(p["min"]),
                  "max_txt": _num_br(p["max"])}
        elif p["tipo"] == "texto":
            c |= {"max_len": p.get("max_len") or 64}
        elif p["tipo"] == "cor":
            lista = [(n, h.upper()) for n, h in cores]
            if isinstance(p.get("paleta"), list):
                lista = [(nomes_cor.get(str(h).upper(), str(h).upper()), str(h).upper()) for h in p["paleta"]
                         if R.RE_COR.match(str(h))] or lista
            for extra, rot in ((str(p.get("padrao") or "").upper(), "Padrão do modelo"), (str(v or "").upper(), "Cor atual")):
                if R.RE_COR.match(extra) and extra not in {h for _, h in lista}:
                    lista.append((rot, extra))
            c |= {"cores": lista, "valor": str(v or "").upper()}
        elif p["tipo"] == "escolha":
            c |= {"opcoes": [(json.dumps(o["valor"]), o.get("rotulo") or str(o["valor"]), o["valor"] == v)
                             for o in p.get("opcoes") or []]}
        elif p["tipo"] == "fonte":
            ids = p.get("opcoes") if isinstance(p.get("opcoes"), list) else list(fontes)
            c |= {"opcoes": [(i, ROTULOS_FONTE.get(i, i), i in fontes) for i in ids]}
        elif p["tipo"] == "forma":
            c |= {"opcoes": [(f, ROTULOS_FORMA.get(f, f.replace("_", " ").capitalize())) for f in p.get("opcoes") or []]}
        secao = "essencial" if p["tipo"] == "imagem" else (p.get("secao") or "essencial")
        grupos.setdefault(secao, []).append(c)
    out = []
    for chave, titulo in SECOES:
        campos = grupos.get(chave) or []
        if campos:
            travado = all(c["bloqueado"] for c in campos)
            out.append({"chave": chave, "titulo": titulo, "campos": campos, "aberta": chave in ("essencial", "cores"),
                        "resumo": ", ".join(c["rotulo"].lower() for c in campos[:3]),
                        "selo": campos[0]["selo"] if travado else None})
    return out


def normalizar(env, receita: dict, valores) -> dict:
    """Valores conferidos (D21: campo bloqueado volta ao padrão). ValoresInvalidos se algum campo não serve."""
    vals, erros = R.normalizar_valores(receita, valores if isinstance(valores, dict) else {},
                                       liberado=lambda c: P3.campo_liberado(env, c))
    ruins = [e for e in erros if e["codigo"] != "imagem_obrigatoria"]
    if ruins:
        raise ValoresInvalidos(ruins)
    return vals


def padroes_da_receita(receita: dict) -> dict:
    return {p["chave"]: p.get("padrao") for p in receita.get("parametros") or []}


def valores_iniciais(env, modelo: dict, variante_id=None) -> tuple[dict, dict | None]:
    """Receita -> Padrão da empresa -> variante (a escolhida ou a padrão). Devolve (valores, variante)."""
    receita = modelo["receita"]
    vals = padroes_da_receita(receita)
    casa = padrao_da_empresa(env, modelo["id"])
    if casa:
        vals |= casa.get("valores") or {}
    vs = variantes(env, modelo["id"])
    escolhida = next((v for v in vs if v["id"] == str(variante_id)), None) if variante_id else None
    escolhida = escolhida or next((v for v in vs if v["padrao"]), None)
    if escolhida:
        vals |= escolhida.get("valores") or {}
    out, _erros = R.normalizar_valores(receita, vals, liberado=lambda c: P3.campo_liberado(env, c))
    return _valores_relevo(receita, out, {}), escolhida


# --------------------------------------------------------------------------- ajustes salvos (D22)
def padrao_da_empresa(env, modelo_id) -> dict | None:
    return next((a for a in ajustes(env, modelo_id) if a["padrao_da_casa"]), None)


def ajustes(env, modelo_id) -> list[dict]:
    """Padrão da empresa, ajustes da empresa (sem dono) e os meus."""
    env.acesso.exigir("m3d.preset", "read")
    admin = env.user_id is None or A3.e_administrador(env.acesso)
    rows = env.conn.execute(
        """SELECT id, nome, valores, usuario_id, padrao_da_casa, bloqueado FROM m3d_preset
            WHERE modelo_id = %s AND company_id = %s AND ativo
              AND (usuario_id IS NULL OR usuario_id = %s)
            ORDER BY padrao_da_casa DESC, usuario_id NULLS FIRST, nome, id""",
        (str(modelo_id), env.company_id, str(env.user_id) if env.user_id else None)).fetchall()
    out = []
    for r in rows:
        a = _dict(r, ("id", "nome", "valores", "usuario_id", "padrao_da_casa", "bloqueado"))
        meu = a["usuario_id"] is not None and str(a["usuario_id"]) == str(env.user_id)
        a |= {"id": str(a["id"]), "usuario_id": str(a["usuario_id"]) if a["usuario_id"] else None, "meu": meu,
              "pode_editar": admin or (meu and not a["bloqueado"])}
        out.append(a)
    return out


def salvar_ajuste(env, modelo: dict, dados: dict) -> dict:
    """Cria ou altera um ajuste salvo. ``dados``: {id?, nome, valores, escopo: meu|empresa|padrao, bloqueado}.
    Escopo empresa ou padrão: só o Administrador do 3D, e o cadeado é forçado (``bloqueado`` do corpo é ignorado);
    escopo meu: ``bloqueado`` vale como veio (o modelo recusa cadeado de quem não é Administrador)."""
    nome = str(dados.get("nome") or "").strip()[:NOME_MAX]
    if not nome:
        raise ValoresInvalidos([R.erro("valor_obrigatorio", chave="nome_ajuste", campo="nome_ajuste")])
    vals = normalizar(env, modelo["receita"], dados.get("valores"))
    vals = _valores_relevo(modelo["receita"], vals, {})
    escopo = dados.get("escopo") if dados.get("escopo") in ("meu", "empresa", "padrao") else "meu"
    # A21 do #364 (parecer E3 e D22): o servidor não confia no corpo. Ajuste da empresa ("Para a empresa" ou "Padrão
    # da empresa") só o Administrador do 3D grava, e sempre com cadeado; o "meu" segue com o cadeado que vier (só o
    # Administrador põe cadeado, regra do modelo).
    if escopo != "meu" and env.user_id is not None and not A3.e_administrador(env.acesso):
        raise AccessError("Só o Administrador do Personalizador 3D salva ajuste para a empresa.")
    bloqueado = True if escopo != "meu" else bool(dados.get("bloqueado"))
    row = {"modelo_id": modelo["id"], "nome": nome, "valores": vals, "bloqueado": bloqueado,
           "padrao_da_casa": escopo == "padrao", "usuario_id": env.user_id if escopo == "meu" else None}
    Preset = env["m3d.preset"]
    if dados.get("id"):
        rec = _ajuste(env, dados["id"])
        if str(_id(rec.modelo_id)) != str(modelo["id"]):
            raise LookupError("Ajuste de outro modelo.")
        rec.write({k: v for k, v in row.items() if k != "modelo_id"})
    else:
        if escopo == "padrao":
            for velho in ajustes(env, modelo["id"]):
                if velho["padrao_da_casa"]:
                    Preset.browse([velho["id"]]).write({"padrao_da_casa": False})
        rec = Preset.create(row)
    return {"id": str(rec.id), "nome": nome, "valores": vals}


def _ajuste(env, ajuste_id):
    row = env.conn.execute("SELECT id FROM m3d_preset WHERE id = %s AND ativo", (str(ajuste_id),)).fetchone()
    if not row:
        raise LookupError("Ajuste salvo não encontrado.")
    return env["m3d.preset"].browse([row[0]])


def arquivar_ajuste(env, ajuste_id) -> None:
    """Excluir um ajuste salvo = arquivar (regra D22 conferida pelo próprio modelo)."""
    _ajuste(env, ajuste_id).archive()


# --------------------------------------------------------------------------- projetos
def _agora():
    return datetime.now(timezone.utc)


def _id(v):
    return getattr(v, "id", v)


def projeto(env, projeto_id):
    """O registro do projeto, ativo e visível pela regra do próprio modelo (D27: o Usuário só os seus; o Administrador
    todos da empresa). LookupError se não."""
    p = env["m3d.projeto"].browse([projeto_id])
    if len(p) != 1 or not p.ativo:
        raise LookupError("Projeto não encontrado.")
    return p


def _campos_relevo(receita):
    return {p["chave"]: p for p in receita.get("parametros", []) if p["tipo"] == "imagem"}


def _projeto_interno(env, p):
    return (env.user_id is not None and env.company_id is not None and p.dono_tipo == "usuario"
            and str(_id(p.company_id)) == str(env.company_id))


def permite_relevo(env, modelo, projeto_dados=None):
    if not env.user_id or not env.company_id or not _campos_relevo(modelo["receita"]):
        return False
    if not env.acesso.pode("m3d.projeto", "write"):
        return False
    if projeto_dados is None:
        return env.acesso.pode("m3d.projeto", "create")
    return projeto_dados.get("relevo_interno", False) and projeto_dados["estado"] != "encomendado"


def _ativos_relevo(env, receita, p, dados=None):
    if not _projeto_interno(env, p):
        return {}
    if dados is None:
        dados = p.ativos
    # 0001 define ativos como array; não há migração nem alteração de itens legados.
    mapa = {item.get("campo"): item for item in dados
            if isinstance(item, dict) and item.get("tipo") == "relevo"} if isinstance(dados, list) else {}
    return {k: {campo: v[campo] for campo in ("id", "nome", "versao", "contornos")} for k, v in mapa.items()
            if k in _campos_relevo(receita) and isinstance(v, dict) and v.get("versao") == 1
            and RE_SHA256.fullmatch(str(v.get("id", ""))) and isinstance(v.get("contornos"), list)
            and isinstance(v.get("nome"), str)}


def _valores_relevo(receita, valores, mapa, *, estrito=False):
    out = dict(valores) if isinstance(valores, dict) else {}
    for k in _campos_relevo(receita):
        ref = mapa.get(k, {}).get("id")
        if estrito and out.get(k) != ref:
            raise ValoresInvalidos([R.erro("imagem_ausente", chave=k, campo=k)])
        out[k] = ref
    return out


def projeto_relevo(env, projeto_id, chave):
    env.acesso.exigir("m3d.projeto", "write")
    p = projeto(env, projeto_id)
    if not _projeto_interno(env, p):
        raise AccessError("Imagens são permitidas apenas em projetos internos da empresa.")
    if p.estado == "encomendado":
        raise DomainError("Projeto já encomendado: duplique para fazer outro.")
    modelo = _modelo_da_versao(env, _id(p.versao_id))
    campo = _campos_relevo(modelo["receita"]).get(chave)
    if not campo:
        raise LookupError("Este modelo não aceita imagem neste campo.")
    if campo.get("plano") and not P3.campo_liberado(env, campo["plano"]):
        raise AccessError("A imagem não está liberada no plano da empresa.")
    return p, modelo["receita"]


def _travar_projeto(env, p):
    # Os chamadores já conferiram a ACL/visibilidade ORM, e a transação usa RLS.
    env.acesso.exigir("m3d.projeto", "write")
    linha = env.conn.execute(
        "SELECT ativos, valores, estado FROM m3d_projeto WHERE id = %s AND company_id = %s AND ativo FOR UPDATE",
        (str(p.id), env.company_id)).fetchone()
    if not linha:
        raise LookupError("Projeto não encontrado.")
    return linha


def alterar_relevo(env, projeto_id, chave, ativo, anterior):
    p, receita = projeto_relevo(env, projeto_id, chave)
    linha = _travar_projeto(env, p)
    dados, valores, estado_atual = linha
    if estado_atual == "encomendado":
        raise DomainError("Projeto já encomendado: duplique para fazer outro.")
    dados = dados if isinstance(dados, list) else []
    mapa = _ativos_relevo(env, receita, p, dados)
    if mapa.get(chave, {}).get("id", "") != anterior:
        raise DomainError("A imagem foi alterada em outra aba. Recarregue o projeto.")
    if ativo is None:
        mapa.pop(chave, None)
    else:
        mapa[chave] = ativo
    estado = "modelo_arquivado" if estado_atual == "modelo_arquivado" else "salvo"
    mantidos = [item for item in dados if not (
        isinstance(item, dict) and item.get("tipo") == "relevo" and item.get("campo") == chave)]
    if ativo is not None:
        mantidos.append({"tipo": "relevo", "campo": chave, **ativo})
    p.write({"ativos": mantidos,
             "valores": _valores_relevo(receita, valores or {}, mapa), "estado": estado, "alterado_em": _agora()})
    return {"ativo": ativo, "estado": estado, "estado_rotulo": ESTADOS[estado]}


def projeto_editor(env, projeto_id) -> tuple[dict, dict]:
    p = projeto(env, projeto_id)
    modelo = _modelo_da_versao(env, _id(p.versao_id))
    dados = {"id": str(p.id), "nome": p.nome, "valores": p.valores or {}, "estado": p.estado,
             "estado_rotulo": ESTADOS.get(p.estado, p.estado),
             "variante_id": str(_id(p.variante_id)) if p.variante_id else None,
             "alterado_em": p.alterado_em.isoformat() if p.alterado_em else None, "dono_nome": None}
    dados["relevo_interno"] = _projeto_interno(env, p)
    dados["relevo"] = _ativos_relevo(env, modelo["receita"], p)
    dados["valores"] = _valores_relevo(modelo["receita"], dados["valores"], dados["relevo"])
    if env.user_id is not None and p.usuario_id and str(p.usuario_id) != str(env.user_id):
        # R3 do Design (#362): o Administrador que abre o projeto de outra pessoa vê de quem é (texto, sem faixa).
        linha = env.conn.execute("SELECT nome FROM core_user WHERE id = %s", (str(p.usuario_id),)).fetchone()
        dados["dono_nome"] = (linha[0] if linha else None) or "outra pessoa"
    return dados, modelo


def _nome(dados: dict, padrao: str) -> str:
    return (str(dados.get("nome") or "").strip() or padrao)[:NOME_MAX]


def _variante(env, modelo_id, variante_id):
    if not variante_id:
        return None
    if not any(v["id"] == str(variante_id) for v in variantes(env, modelo_id)):
        raise ValoresInvalidos([R.erro("valor_invalido", chave="variante", campo="variante")])
    return str(variante_id)


def criar_projeto(env, modelo: dict, dados: dict):
    vals = normalizar(env, modelo["receita"], _valores_relevo(modelo["receita"], dados.get("valores") or {}, {}, estrito=True))
    if env.user_id is None:
        raise AccessError("Projeto precisa de um usuário.")
    return env["m3d.projeto"].create({
        "modelo_id": modelo["id"], "versao_id": modelo["versao_id"],
        "variante_id": _variante(env, modelo["id"], dados.get("variante_id")),
        "nome": _nome(dados, modelo["nome"]), "valores": vals, "dono_tipo": "usuario", "usuario_id": env.user_id,
        "estado": "salvo", "alterado_em": _agora()})


def salvar_projeto(env, projeto_id, dados: dict) -> dict:
    p = projeto(env, projeto_id)
    if p.estado == "encomendado":
        raise DomainError("Projeto já encomendado: duplique para fazer outro.")
    modelo = _modelo_da_versao(env, _id(p.versao_id))
    receita = modelo["receita"]
    estado_atual = p.estado
    mapa = {}
    if _campos_relevo(receita):
        ativos, _, estado_atual = _travar_projeto(env, p)
        if estado_atual == "encomendado":
            raise DomainError("Projeto já encomendado: duplique para fazer outro.")
        mapa = _ativos_relevo(env, receita, p, ativos or {})
    vals = normalizar(env, receita, _valores_relevo(receita, dados.get("valores") or {}, mapa, estrito=True))
    estado = "modelo_arquivado" if estado_atual == "modelo_arquivado" else "salvo"   # Baixado/Rascunho -> Salvo
    agora = _agora()
    p.write({"nome": _nome(dados, p.nome), "valores": vals, "estado": estado, "alterado_em": agora,
             "variante_id": _variante(env, modelo["id"], dados.get("variante_id"))})
    return {"id": str(p.id), "estado": estado, "estado_rotulo": ESTADOS[estado], "valores": vals,
            "alterado_em": agora.isoformat()}


# --------------------------------------------------------------------------- exportação (E4a)
FORMATOS_EXPORTACAO = {"3mf": "3MF", "stl": "STL", "zip": "STL por parte (ZIP)", "obj": "OBJ"}
BYTES_MAX = 50 * 1024 * 1024
RE_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def hash_valores(vals: dict) -> str:
    return hashlib.sha256(json.dumps(vals, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _inteiro(v, minimo: int, maximo: int, chave: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not minimo <= v <= maximo:
        raise ValoresInvalidos([R.erro("valor_invalido", chave=chave, campo=chave, min=minimo, max=maximo)])
    return v


def registrar_exportacao(env, projeto_id, dados: dict) -> dict:
    """Registra uma exportação feita no navegador (metadados e hash, D5) e passa o projeto a "Baixado".

    O registro é DECLARADO PELO NAVEGADOR (A9 do #361): bytes, sha256, triângulos e medidas vêm da página e o servidor
    não tem como confirmá-los (D5: o arquivo não é guardado; gerar no servidor é a D17). Serve para métrica e auditoria
    de uso, não como prova para produção ou fiscal, até a E8.

    O servidor não gera a peça (D17 fica para depois), mas recusa o que o motor não deixaria sair: formato fora da
    lista, mais partes do que a receita exporta (D15: até 4), triângulos acima do efetivo e medidas acima da caixa
    efetiva da empresa (D26). Os valores passam pela mesma normalização do salvar (plano da empresa, D21)."""
    p = projeto(env, projeto_id)
    modelo = _modelo_da_versao(env, _id(p.versao_id))
    receita = modelo["receita"]
    estado_atual = p.estado
    mapa = {}
    if _campos_relevo(receita):
        ativos, _, estado_atual = _travar_projeto(env, p)
        mapa = _ativos_relevo(env, receita, p, ativos or {})
    if estado_atual == "encomendado":
        raise DomainError("Projeto já encomendado: duplique para baixar de novo com outros ajustes.")
    formato = str(dados.get("formato") or "")
    if formato not in FORMATOS_EXPORTACAO:
        raise ValoresInvalidos([R.erro("valor_invalido", chave="formato", campo="formato")])
    emp = limites_empresa(env)
    exportaveis = sum(1 for x in receita.get("partes") or [] if not (isinstance(x, dict) and x.get("auxiliar") is True))
    partes = _inteiro(dados.get("partes"), 1, min(exportaveis, R.esquema()["limites"]["partes_exportaveis_max"]), "partes")
    tri = _inteiro(dados.get("triangulos"), 1, R.triangulos_efetivo(receita, emp), "triangulos")
    nbytes = _inteiro(dados.get("bytes"), 1, BYTES_MAX, "bytes")
    sha = str(dados.get("sha256") or "").lower()
    if not RE_SHA256.match(sha):
        raise ValoresInvalidos([R.erro("valor_invalido", chave="sha256", campo="sha256")])
    med = dados.get("medidas_mm")
    caixa = R.caixa_efetiva(receita, emp)
    if not (isinstance(med, list) and len(med) == 3
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 for x in med)):
        raise ValoresInvalidos([R.erro("valor_invalido", chave="medidas_mm", campo="medidas_mm")])
    if any(m > c + 0.05 for m, c in zip(med, caixa, strict=True)):
        raise ValoresInvalidos([R.erro("caixa_grande_demais", chave="medidas_mm", campo="medidas_mm", medidas_mm=med,
                                       max_mm=caixa)])
    vals = normalizar(env, receita, _valores_relevo(receita, dados.get("valores") or {}, mapa, estrito=True))
    agora = _agora()
    exp = env["m3d.exportacao"].create({
        "projeto_id": str(p.id), "versao_id": str(_id(p.versao_id)), "formato": formato, "triangulos": tri,
        "partes": partes, "bytes": nbytes, "sha256": sha, "valores_hash": hash_valores(vals),
        "motor_versao": R.motor_versao(), "gerado_por": env.user_id, "gerado_em": agora})
    estado = estado_atual if estado_atual == "modelo_arquivado" else "baixado"
    if estado != estado_atual:
        p.write({"estado": estado})
    return {"id": str(exp.id), "estado": estado, "estado_rotulo": ESTADOS[estado], "valores_hash": hash_valores(vals)}


def exportacoes(env, projeto_id, limite: int = 20) -> list[dict]:
    p = projeto(env, projeto_id)
    recs = env["m3d.exportacao"].search(Filter.eq("projeto_id", str(p.id)), limit=limite)
    return [{"id": str(e.id), "formato": e.formato, "bytes": e.bytes, "triangulos": e.triangulos, "partes": e.partes,
             "gerado_em": e.gerado_em} for e in recs]


def duplicar_projeto(env, projeto_id):
    """Cópia do projeto para a própria pessoa. De modelo arquivado não (parecer do Arquiteto à §11 da E4b): o projeto
    que já existe continua editável e exportável pelo dono sobre a versão congelada, mas nada novo nasce dele."""
    p = projeto(env, projeto_id)
    if env.user_id is None:
        raise AccessError("Projeto precisa de um usuário.")
    modelo = _modelo_da_versao(env, _id(p.versao_id))
    if modelo["arquivado"]:
        raise DomainError("Modelo arquivado: o projeto continua editável, mas não dá para criar uma cópia dele.")
    return env["m3d.projeto"].create({
        "modelo_id": _id(p.modelo_id), "versao_id": _id(p.versao_id),
        "variante_id": _id(p.variante_id) if p.variante_id else None,
        "nome": (p.nome + " (cópia)")[:NOME_MAX], "valores": _valores_relevo(modelo["receita"], p.valores or {}, {}), "dono_tipo": "usuario",
        "usuario_id": env.user_id, "estado": "salvo", "alterado_em": _agora()})


# --------------------------------------------------------------------------- miniatura do projeto (E4b)
MINIATURA_BYTES_MAX = 50 * 1024
MINIATURA_LADO_MAX = 512


def salvar_miniatura(env, projeto_id, dados: bytes) -> dict:
    """Guarda a miniatura que o editor tira do canvas ao salvar (parecer do Arquiteto à §11 da E4b): PNG ou WebP de até
    50 KB e 512 px de lado, recodificada em WebP pelo Pillow (nada do arquivo enviado passa adiante). A regra D27 vem
    de projeto(): só o dono (ou o Administrador do 3D) troca a miniatura."""
    p = projeto(env, projeto_id)
    webp = recodificar_miniatura(dados)
    from mooduo.addons.mooduo_mensagens import armazenamento

    arquivo_id = armazenamento.guardar(env, env.company_id, webp, "miniatura.webp")[0]
    anterior = p.miniatura_arquivo_id
    p.write({"miniatura_arquivo_id": arquivo_id})
    apagar = None
    if anterior and str(anterior) != str(arquivo_id):
        apagar = _apagar_miniatura_orfa(env, anterior)
    # A18 do #364: o par (armazenamento, chave) da linha apagada vai para a rota, que apaga o arquivo do disco só
    # depois do commit (apagar_do_disco_depois_do_commit). Não vai para o JSON.
    return {"miniatura": True, "bytes": len(webp), "_apagar": tuple(apagar) if apagar else None}


def recodificar_miniatura(dados: bytes) -> bytes:
    """PNG ou WebP de até 50 KB e 512 px de lado, recodificado em WebP pelo Pillow (nada do arquivo enviado passa
    adiante). Usada pela miniatura do projeto (E4b) e pela do modelo (construtor, E5a)."""
    if not dados or len(dados) > MINIATURA_BYTES_MAX:
        raise DomainError(f"Miniatura vazia ou grande demais (máximo {MINIATURA_BYTES_MAX // 1024} KB).")
    if not (dados[:8] == b"\x89PNG\r\n\x1a\n" or (dados[:4] == b"RIFF" and dados[8:12] == b"WEBP")):
        raise DomainError("A miniatura precisa ser PNG ou WebP.")
    import io

    from PIL import Image

    try:
        with Image.open(io.BytesIO(dados)) as im:
            if max(im.size) > MINIATURA_LADO_MAX:
                raise DomainError(f"Miniatura grande demais (máximo {MINIATURA_LADO_MAX} px de lado).")
            saida = io.BytesIO()
            im.convert("RGB").save(saida, "WEBP", quality=80)
    except DomainError:
        raise
    except Exception:   # noqa: BLE001 - imagem corrompida ou formato disfarçado
        raise DomainError("Miniatura inválida.") from None
    webp = saida.getvalue()
    if len(webp) > MINIATURA_BYTES_MAX:
        raise DomainError("Miniatura grande demais depois de recodificar.")
    return webp


def apagar_do_disco_depois_do_commit(env, armazenamento_: str, chave: str) -> bool:
    """A18 do #364: chamada pela rota numa transação nova, depois do commit da troca da miniatura. Só no modo disco, e
    só se nenhuma linha de msg_arquivo com essa chave reapareceu (a guardar reaproveita conteúdo idêntico). Se o
    commit tivesse falhado, a rota nem chega aqui e o arquivo continua no lugar. Devolve True se apagou."""
    from mooduo.addons.mooduo_mensagens import armazenamento

    if armazenamento_ != "disco" or not chave:
        return False
    if env.conn.execute("SELECT 1 FROM msg_arquivo WHERE chave = %s LIMIT 1", (chave,)).fetchone():
        return False
    try:
        (armazenamento.pasta() / chave).unlink(missing_ok=True)
    except OSError:   # pragma: no cover - disco só leitura: o arquivo fica, nada quebra
        return False
    return True


def _apagar_miniatura_orfa(env, arquivo_id) -> tuple | None:
    """A7/A17 do #362: a miniatura trocada não fica órfã. Só apaga se nada mais usa o arquivo (a guardar reaproveita
    conteúdo idêntico): confere msg_anexo e todas as FKs do 3D para msg_arquivo (projeto, modelo, variante, ativo e
    exportação). Num SAVEPOINT: se ainda assim houver outra referência (violação de FK), não apaga e o salvar segue;
    qualquer outro erro sobe (A19 do #364). Devolve (armazenamento, chave) da linha apagada, ou None. O arquivo em
    disco não é apagado aqui: a rota apaga depois do commit (A18, apagar_do_disco_depois_do_commit)."""
    import psycopg.errors

    try:
        with env.conn.transaction():
            linha = env.conn.execute(
                """DELETE FROM msg_arquivo q WHERE q.id = %s
                      AND NOT EXISTS (SELECT 1 FROM msg_anexo x WHERE x.arquivo_id = q.id)
                      AND NOT EXISTS (SELECT 1 FROM m3d_projeto t WHERE t.miniatura_arquivo_id = q.id)
                      AND NOT EXISTS (SELECT 1 FROM m3d_modelo t WHERE t.miniatura_arquivo_id = q.id)
                      AND NOT EXISTS (SELECT 1 FROM m3d_variante t WHERE t.miniatura_arquivo_id = q.id)
                      AND NOT EXISTS (SELECT 1 FROM m3d_ativo t WHERE t.arquivo_id = q.id)
                      AND NOT EXISTS (SELECT 1 FROM m3d_exportacao t WHERE t.arquivo_id = q.id)
                RETURNING armazenamento, chave""", (str(arquivo_id),)).fetchone()
    except psycopg.errors.ForeignKeyViolation:   # outra FK que não conhecemos: a miniatura antiga fica
        return None
    return linha


def miniatura(env, projeto_id) -> tuple[bytes, str] | None:
    """(conteúdo, mime) da miniatura do projeto, ou None se ainda não tem (a lista cai no ícone). D27 por projeto()."""
    p = projeto(env, projeto_id)
    if not p.miniatura_arquivo_id:
        return None
    from mooduo.addons.mooduo_mensagens import armazenamento

    achado = armazenamento.ler(env, str(p.miniatura_arquivo_id))
    return (achado[0], achado[1] or "image/webp") if achado else None


ESCOPOS_PROJETOS = ("meus", "empresa")


def lista_projetos(env, q: str = "", limite: int = 200, escopo: str = "meus", estado: str = "", situacao: str = "") -> list[dict]:
    """Projetos da lista, do mais recente para o mais antigo. A regra D27 vem do modelo (ORM). Além dela, "Meus
    projetos" mostra só os da própria pessoa também para o Administrador do 3D (parecer do Arquiteto à §11 da E4b); o
    escopo "empresa" (Todos da empresa) só vale para o Administrador e, para os outros, cai em "meus"."""
    dom = _dominio_projetos(env, q, escopo)
    if estado in ESTADOS:
        dom = Filter.and_(dom, Filter.eq("estado", estado))
    if situacao:
        dom = Filter.and_(dom, _dominio_situacao(situacao))
    recs = env["m3d.projeto"].search(dom, limit=limite)
    return _linhas_projetos(env, recs)


def _dominio_projetos(env, q: str = "", escopo: str = "meus"):
    termo = (q or "").strip()
    dom = Filter.eq("ativo", True)
    if env.user_id is not None and (escopo != "empresa" or not A3.e_administrador(env.acesso)):
        dom = Filter.and_(dom, Filter.eq("usuario_id", str(env.user_id)))
    if termo:
        modelos = [r[0] for r in env.conn.execute("SELECT id FROM m3d_modelo WHERE nome ILIKE %s",
                                                  ("%" + termo + "%",)).fetchall()]
        busca = Filter.ilike("nome", termo)
        dom = Filter.and_(dom, Filter.or_(busca, Filter.in_("modelo_id", modelos)) if modelos else busca)
    return dom


# A5 do #362: "arquivado" = modelo que não está ativo e publicado. A E5 não passa um modelo publicado para rascunho
# enquanto edita uma versão nova; senão todos os projetos dele apareceriam como "Modelo arquivado". A20 do #364: a
# regra vai como subconsulta no banco (nada de trazer os ids das versões para o Python).
_SQL_VERSAO_ARQUIVADA = ("t.versao_id IN (SELECT v.id FROM m3d_modelo_versao v JOIN m3d_modelo m ON m.id = v.modelo_id"
                         " WHERE NOT (m.ativo AND m.estado = 'publicado'))")


def _dominio_situacao(sit: str):
    """Situação efetiva no banco: "modelo_arquivado" = gravado assim ou de versão de modelo arquivado; as outras =
    estado gravado e versão de modelo vivo. A mesma regra na contagem e na lista (A16 do #362)."""
    if sit == "modelo_arquivado":
        return Filter.or_(Filter.eq("estado", "modelo_arquivado"), Raw(_SQL_VERSAO_ARQUIVADA, ()))
    return Filter.and_(Filter.eq("estado", sit), Raw("NOT (" + _SQL_VERSAO_ARQUIVADA + ")", ()))


def contagem_projetos(env, q: str = "", escopo: str = "meus") -> dict:
    """A4 do #362: contagem das abas no banco (sem o teto de itens da lista), com a mesma regra D27 e a mesma busca."""
    dom = _dominio_projetos(env, q, escopo)
    P = env["m3d.projeto"]
    return {chave: P.search_count(dom if sit is None else Filter.and_(dom, _dominio_situacao(sit)))
            for chave, (sit, _r) in ABAS.items()}


def _linhas_projetos(env, recs) -> list[dict]:
    ids_versao = list({str(_id(p.versao_id)) for p in recs})
    info = {r[0]: r[1:] for r in env.conn.execute(
        """SELECT v.id::text, m.nome, v.numero, NOT (m.ativo AND m.estado = 'publicado')
             FROM m3d_modelo_versao v JOIN m3d_modelo m ON m.id = v.modelo_id WHERE v.id = ANY(%s::uuid[])""",
        (ids_versao,)).fetchall()} if ids_versao else {}
    saida = []
    for p in recs:
        nome_modelo, numero, arquivado = info.get(str(_id(p.versao_id)), ("", None, False))
        saida.append({"id": p.id, "nome": p.nome, "modelo": nome_modelo, "versao": numero, "alterado_em": p.alterado_em,
                      "estado": p.estado, "estado_rotulo": ESTADOS.get(p.estado, p.estado),
                      "modelo_arquivado": bool(arquivado) or p.estado == "modelo_arquivado",
                      "miniatura": bool(p.miniatura_arquivo_id), "usuario_id": p.usuario_id})
    return saida


# --------------------------------------------------------------------------- tela de Projetos (E4b, Design rev 1.4)
# Abas de situação: a situação efetiva é a gravada, exceto quando o modelo foi arquivado (aí vale "modelo_arquivado").
ABAS = {"rascunhos": ("rascunho", "Rascunhos"), "salvos": ("salvo", "Salvos"), "baixados": ("baixado", "Baixados"),
        "arquivados": ("modelo_arquivado", "Arquivados"), "todos": (None, "Todos")}
GRUPOS = (("rascunho", "Rascunho"), ("salvo", "Salvo"), ("baixado", "Baixado"), ("modelo_arquivado", "Modelo arquivado"),
          ("encomendado", "Encomendado"))
COR_SITUACAO = {"rascunho": "o-badge-wait", "salvo": "o-badge-ok", "baixado": "o-badge-info", "modelo_arquivado": "o-badge-muted",
                "encomendado": "o-badge-info"}


ITENS_MAX = 500


def situacao_efetiva(p: dict) -> str:
    return "modelo_arquivado" if p["modelo_arquivado"] else p["estado"]


def painel_projetos(env, q: str = "", escopo: str = "meus", aba: str = "") -> dict:
    """Dados da tela de Projetos: itens da aba, contagem por aba e grupos (para Todos). A aba pedida que não existe (ou
    Arquivados vazia) cai no padrão: Rascunhos se houver rascunho, senão Todos. D27: lista_projetos já filtra."""
    contagem = contagem_projetos(env, q, escopo)
    if aba not in ABAS or (aba == "arquivados" and not contagem["arquivados"]):
        aba = "rascunhos" if contagem["rascunhos"] else "todos"
    sit = ABAS[aba][0]
    # Itens: só os da aba, filtrados no banco pela situação efetiva (A16 do #362, também em Arquivados). Teto de 500.
    todos = lista_projetos(env, q, limite=ITENS_MAX, escopo=escopo, situacao=sit or "")
    meu = str(env.user_id) if env.user_id else None
    nomes = {}
    if escopo == "empresa":
        ids = list({str(p["usuario_id"]) for p in todos if p.get("usuario_id")})
        if ids:
            nomes = dict(env.conn.execute("SELECT id::text, nome FROM core_user WHERE id = ANY(%s::uuid[])", (ids,)).fetchall())
    for p in todos:
        p["situacao"] = situacao_efetiva(p)
        p["situacao_rotulo"] = ESTADOS.get(p["situacao"], p["situacao"])
        p["cor"] = COR_SITUACAO.get(p["situacao"], "o-badge-muted")
        p["dono"] = meu is not None and str(p.get("usuario_id")) == meu
        p["continuar"] = p["estado"] == "rascunho" and p["dono"]     # Continuar só no rascunho próprio
        p["por"] = "Você" if p["dono"] else nomes.get(str(p.get("usuario_id")), "")
    itens = [p for p in todos if sit is None or p["situacao"] == sit]
    abas = [{"chave": k, "rotulo": r, "n": contagem[k]} for k, (_s, r) in ABAS.items()
            if k != "arquivados" or contagem[k]]
    grupos = [{"chave": s, "rotulo": r, "itens": [p for p in itens if p["situacao"] == s]} for s, r in GRUPOS]
    grupos = [g for g in grupos if g["itens"] or g["chave"] in ("rascunho", "salvo", "baixado")]
    return {"aba": aba, "abas": abas, "itens": itens, "grupos": grupos, "total": contagem["todos"], "contagem": contagem}


if __name__ == "__main__":   # implantação: python -m mooduo.addons.mooduo_3d.editor --pre-comprimir
    import sys

    if "--pre-comprimir" in sys.argv:
        print(json.dumps({"pasta": str(pasta_comprimidos()), "chave": chave_arquivos(), **pre_comprimir_tudo()}))

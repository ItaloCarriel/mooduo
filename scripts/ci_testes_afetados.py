"""Escolhe e divide os arquivos de teste do CI (.github/workflows/ci.yml, job ``planejar``).

Heurística: base comum (RODA_TUDO, .github, mooduo/*.py, __init__, migrações, ajudantes de tests/) roda tudo; teste alterado roda ele; documentação roda os testes que a citam; outro arquivo roda os test_<nome>[_*].py do nome dele (num addon, do addon) mais SEMPRE/SEMPRE_TELAS, e tudo se nenhum casar.

Push para main roda tudo, exceto diffs estritamente visuais comprovados. Execução manual e noturna rodam tudo. Os arquivos escolhidos são divididos em grupos de peso
parecido (peso = funções ``def test_`` do arquivo), um job do CI por grupo, cada um com o seu banco.

Uso:
    python scripts/ci_testes_afetados.py --tudo --grupos 4               # suíte inteira
    python scripts/ci_testes_afetados.py --base origin/main --grupos 4   # só o que o diff afeta
    python scripts/ci_testes_afetados.py --base HEAD^1 --github-output   # no CI (commit de merge da PR)
"""

from __future__ import annotations

import argparse
import difflib
import xml.etree.ElementTree as ET
import json
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

# Prefixos (caminho relativo, com /) cuja mudança afeta a suíte inteira.
RODA_TUDO = (
    ".github/",
    "tests/conftest.py",
    "tests/_banco_teste.py",
    "mooduo/orm/",
    "mooduo/modules/",
    "mooduo/addons/mooduo_core/",
    "mooduo/addons/mooduo_settings/",
    "mooduo/addons/mooduo_pos_base/",
    "mooduo/web/app.py",
    "mooduo/web/csrf.py",
    "mooduo/web/acesso_web.py",
    "mooduo/web/cookie_seguro.py",
    "mooduo/web/guarda_modulos.py",
    "mooduo/web/limite_login.py",
    "mooduo/web/static/",
    "scripts/ci_testes_afetados.py",
    "scripts/ci_resumo_pytest.py",
    "requirements",
    "pyproject.toml",
    "ruff.toml",
)

# Documentação: só roda os testes que citam o arquivo pelo nome (alguns conferem um .md de docs/).
_DOC = re.compile(r"(docs|logs|\.claude|\.cursor)/.*|.*\.md|\.git(ignore|attributes)")

_DEF_TESTE = re.compile(r"^\s*(?:async\s+)?def\s+test_", re.MULTILINE)
_TESTE = re.compile(r"tests/(?:.*/)?(?:test_[^/]*|[^/]*_test)\.py")  # o que o pytest coleta (python_files padrão)

# Testes que varrem o código inteiro (trava fiscal, manifestos, ...): entram em toda PR que muda código.
SEMPRE = (
    "tests/test_fiscal_pl010i.py",
    "tests/test_mooduo_mcp_consultas.py",
    "tests/test_perfil_mooduo_interno.py",
    "tests/test_qa_pos_manifestos.py",
    "tests/test_trava_fiscal.py",
)
# Testes que varrem todas as telas, ícones e o design: entram quando muda template ou mooduo_design/.
SEMPRE_TELAS = (
    "tests/test_estado_vazio.py",
    "tests/test_icones_v2.py",
    "tests/test_typography.py",
)

# Recorte pequeno, deliberado e obrigatório. CSS/ícones/títulos podem afetar todas as telas, por isso
# não basta um teste do arquivo. Inclui navegação mobile, estados, acesso e rejeições do cliente web.
VISUAL_TESTES = (
    *SEMPRE, *SEMPRE_TELAS,
    "tests/test_fix_css_mobile.py",
    "tests/test_home_logo_mobile.py",
    "tests/test_icones_v2_modulos.py",
    "tests/test_mobile.py",
    "tests/test_kanban_contato_css.py",
    "tests/test_config_tela_menu.py",
    "tests/test_settings.py",
    "tests/test_qa_web_app.py",
)
_CSS_VISUAL = re.compile(r"(?:mooduo/web/static|mooduo_design(?:/tokens)?)/[a-zA-Z0-9_-]+\.css")
_SVG_VISUAL = re.compile(r"mooduo/web/templates/icones/(?:apps|glifos)/[a-zA-Z0-9_-]+\.svg")
_TEMPLATE_VISUAL = re.compile(r"mooduo/web/templates/(?!base\.html)[a-zA-Z0-9][a-zA-Z0-9_-]*\.html")
_TITULO = re.compile(r'([ \t]*<h([1-6])(?: class="[a-zA-Z0-9_ -]+")?>)([\w .,;:!?()–—-]+)(</h\2>[ \t]*)')
# Não acelerar adições de referências externas/código oculto em CSS. Alterações desconhecidas rodam tudo.
_CSS_RISCO = re.compile(r"@import|url\s*\(|expression\s*\(|javascript:|behavior\s*:|[\\]", re.IGNORECASE)
_SVG_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polygon", "polyline", "title", "desc"}
_SVG_ATTRS = {"viewBox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r",
              "rx", "ry", "d", "points", "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width",
              "stroke-linecap", "stroke-linejoin", "stroke-opacity", "stroke-dasharray", "clip-rule",
              "opacity", "transform", "preserveAspectRatio", "role", "aria-hidden", "aria-label"}
_SVG_NS = "{http://www.w3.org/2000/svg}"


def _somente_titulos(antes: str, depois: str) -> bool:
    """Apenas textos literais de headings em linhas completas; nenhum atributo, HTML ou Jinja muda."""
    a, b = antes.splitlines(), depois.splitlines()
    mudou = False
    for op, ai, af, bi, bf in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        if op != "replace" or af - ai != bf - bi:
            return False
        for old, new in zip(a[ai:af], b[bi:bf], strict=True):
            x, y = _TITULO.fullmatch(old), _TITULO.fullmatch(new)
            if not x or not y or x.group(1, 4) != y.group(1, 4):
                return False
        mudou = True
    return mudou


def _svg_sem_codigo(texto: str) -> bool:
    """SVG inline deve ser desenho passivo, sem links, eventos, Jinja, DTD ou CSS."""
    if any(v in texto for v in ("<!", "<?", "{{", "{%", "{#")):
        return False
    try:
        root = ET.fromstring(texto)
    except ET.ParseError:
        return False
    if root.tag.removeprefix(_SVG_NS) != "svg":
        return False
    for e in root.iter():
        if not isinstance(e.tag, str) or e.tag.removeprefix(_SVG_NS) not in _SVG_TAGS:
            return False
        if any(k not in _SVG_ATTRS or re.search(r"url\s*\(|javascript:|https?://|[{}]", v, re.I)
               for k, v in e.attrib.items()):
            return False
        if e.tag.removeprefix(_SVG_NS) not in {"title", "desc"} and (e.text or "").strip():
            return False
    return True


def visual_estrito(base: str, todos: list[str], raiz: Path = RAIZ) -> list[str] | None:
    """Fail-closed: ambos os endpoints Git precisam existir e todos os arquivos precisam ser alterações passivas.
    Mudança de modo, adição, exclusão, rename, arquivos inesperados ou controle de CI implicam suíte completa.
    """
    try:
        subprocess.run(["git", "merge-base", "--is-ancestor", base, "HEAD"], cwd=raiz, check=True,
                       capture_output=True)
        raw = subprocess.run(["git", "diff", "--raw", "-z", "--no-renames", base, "HEAD"],
                             cwd=raiz, check=True, capture_output=True).stdout
        partes = raw.split(b"\0")
        if not raw or partes.pop() != b"" or len(partes) % 2:
            return None
        if not set(VISUAL_TESTES) <= set(todos):
            return None
        for meta, caminho in zip(partes[::2], partes[1::2], strict=True):
            dados = meta.decode("ascii").split()
            if len(dados) != 5 or dados[0] != ":100644" or dados[1] != "100644" or dados[-1] != "M":
                return None
            path = caminho.decode("utf-8")
            if not (_CSS_VISUAL.fullmatch(path) or _SVG_VISUAL.fullmatch(path) or _TEMPLATE_VISUAL.fullmatch(path)):
                return None
            antes, depois = (subprocess.run(["git", "show", f"{ref}:{path}"], cwd=raiz, check=True,
                                             capture_output=True).stdout.decode("utf-8")
                             for ref in (base, "HEAD"))
            if _CSS_VISUAL.fullmatch(path):
                linhas = (x[2:] for x in difflib.ndiff(antes.splitlines(), depois.splitlines()) if x.startswith("+ "))
                if any(_CSS_RISCO.search(x) for x in linhas):
                    return None
            elif _SVG_VISUAL.fullmatch(path):
                if not _svg_sem_codigo(depois):
                    return None
            elif not _somente_titulos(antes, depois):
                return None
    except (OSError, subprocess.CalledProcessError, UnicodeError, ValueError):
        return None
    return sorted(set(VISUAL_TESTES))


# Addons cujos testes usam o nome em português (tests/test_restaurante*.py, test_servico*.py, ...).
ALIAS_ADDON = {"pos_restaurant": "restaurante", "service": "servico", "website": "site", "fiscal_br": "fiscal", "3d": "mooduo_3d"}


def arquivos_de_teste(raiz: Path = RAIZ) -> list[str]:
    pastas = raiz / "tests"
    achados = set(pastas.rglob("test_*.py")) | set(pastas.rglob("*_test.py"))
    return sorted(p.relative_to(raiz).as_posix() for p in achados)


def _afeta_tudo(caminho: str) -> bool:
    nome = caminho.rsplit("/", 1)[-1]
    if caminho.startswith(RODA_TUDO) or nome == "__init__.py" or "/migrations" in caminho:
        return True
    if caminho.startswith("mooduo/") and caminho.count("/") == 1:  # db, seed, config, security, segredos, ...
        return True
    if "/templates/" in caminho and (nome.startswith("_") or nome == "base.html"):  # base e parciais de todas as telas
        return True
    # Ajudantes e dados de tests/ (qa_helpers, perfil_interno, ...) são usados por vários arquivos de teste.
    return caminho.startswith("tests/") and not _TESTE.fullmatch(caminho)


def _nomes_do_arquivo(caminho: str) -> set[str]:
    """Nomes que um arquivo dá aos testes: o dele (com e sem _web) e o do pacote fora de mooduo/; dentro de um addon,
    o do addon (o nome do arquivo só se começar pelo do addon: servico.py, settings.yaml, ... se repetem nos addons)."""
    partes = caminho.split("/")
    nome = partes[-1].split(".", 1)[0].strip("_")
    nomes = {nome, nome.removesuffix("_web")} - {""}
    if len(partes) > 3 and partes[:2] == ["mooduo", "addons"]:
        addon = partes[2].removeprefix("mooduo_")
        nomes = {n for n in nomes if n == addon or n.startswith(addon + "_")} | {addon, ALIAS_ADDON.get(addon, addon)}
    # As rotas e telas do Ponto cruzam cadastro, busca, marcações e identificação.
    # Selecionar só pelo nome do arquivo pode deixar de rodar os testes de outra entrada do mesmo fluxo.
    if partes[:2] == ["mooduo", "web"] and any(n.startswith("ponto_") for n in nomes):
        nomes.add("ponto")
    if len(partes) > 1 and partes[0] not in ("mooduo", "scripts"):
        nomes |= {partes[0], partes[0].removeprefix("mooduo_")}  # agente_impressao/, mooduo_console/, ...
    return nomes


def _testes_do_nome(nomes: set[str], todos: list[str]) -> set[str]:
    achados = set()
    for teste in todos:
        base = teste.rsplit("/", 1)[-1].removesuffix(".py").removeprefix("test_").removesuffix("_test")
        if any(base == n or base.startswith(n + "_") for n in nomes):
            achados.add(teste)
    return achados


def _testes_que_citam(caminho: str, todos: list[str], raiz: Path) -> set[str]:
    nome = caminho.rsplit("/", 1)[-1]
    achados = set()
    for teste in todos:
        try:
            if nome in (raiz / teste).read_text(encoding="utf-8"):
                achados.add(teste)
        except OSError:
            pass
    return achados


def selecionar(alterados: list[str], todos: list[str], raiz: Path = RAIZ) -> list[str] | None:
    """Arquivos de teste afetados pelo diff, em ordem; ``None`` quando a suíte inteira deve rodar."""
    alterados = [a.replace("\\", "/").strip() for a in alterados if a.strip()]
    existentes = set(todos)
    escolhidos: set[str] = set()
    codigo = False
    telas = False
    for arq in alterados:
        if arq.startswith(".github/"):                           # antes de _DOC: .github/*.md também roda tudo
            return None
        if _DOC.fullmatch(arq):
            escolhidos |= _testes_que_citam(arq, todos, raiz)
            continue
        if _afeta_tudo(arq):
            return None
        if _TESTE.fullmatch(arq):
            escolhidos |= {arq} & existentes                     # teste apagado não entra
            continue
        achados = _testes_do_nome(_nomes_do_arquivo(arq), todos)
        if not achados:                                          # código sem teste com o nome dele: roda tudo
            return None
        escolhidos |= achados
        codigo = True
        telas = telas or "/templates/" in arq or arq.startswith("mooduo_design/")
    if codigo:
        escolhidos |= set(SEMPRE) & existentes
    if telas:
        escolhidos |= set(SEMPRE_TELAS) & existentes
    return sorted(escolhidos)


def peso(arquivo: str, raiz: Path = RAIZ) -> int:
    try:
        texto = (raiz / arquivo).read_text(encoding="utf-8")
    except OSError:
        return 1
    return max(1, len(_DEF_TESTE.findall(texto)))


def dividir(arquivos: list[str], pesos: dict[str, int], grupos: int) -> list[list[str]]:
    """Divide em até ``grupos`` grupos de peso parecido (o mais pesado primeiro, sempre no grupo mais leve).

    Cada grupo sai em ordem alfabética, a mesma em que a suíte inteira rodava."""
    n = max(1, min(grupos, len(arquivos)))
    cestos: list[list[str]] = [[] for _ in range(n)]
    totais = [0] * n
    for arq in sorted(arquivos, key=lambda a: (-pesos.get(a, 1), a)):
        i = totais.index(min(totais))
        cestos[i].append(arq)
        totais[i] += pesos.get(arq, 1)
    return [sorted(c) for c in cestos if c]


def arquivos_alterados(base: str, raiz: Path = RAIZ) -> list[str]:
    saida = subprocess.run(
        ["git", "-c", "core.quotepath=off", "diff", "--name-only", "--no-renames", f"{base}...HEAD"],
        cwd=raiz, check=True, capture_output=True, text=True,
    ).stdout
    return saida.splitlines()


def plano(selecao: list[str] | None, todos: list[str], grupos: int, raiz: Path = RAIZ) -> dict:
    arquivos = todos if selecao is None else selecao
    divisao = dividir(arquivos, {a: peso(a, raiz) for a in arquivos}, grupos)
    matriz = [{"grupo": i, "total": len(divisao), "arquivos": " ".join(g)} for i, g in enumerate(divisao, 1)]
    if not matriz:  # a matriz do GitHub não aceita lista vazia: um grupo sem arquivos, que só avisa
        matriz = [{"grupo": 1, "total": 1, "arquivos": ""}]
    return {"modo": "tudo" if selecao is None else "selecao", "arquivos": len(arquivos), "grupos": matriz}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tudo", action="store_true", help="suíte inteira")
    ap.add_argument("--visual-ou-tudo", action="store_true", help="push: só acelera diff estritamente visual")
    ap.add_argument("--base", default="origin/main", help="ref de comparação do diff (padrão: origin/main)")
    ap.add_argument("--grupos", type=int, default=4)
    ap.add_argument("--github-output", action="store_true", help="imprime modo=... e grupos=... para $GITHUB_OUTPUT")
    args = ap.parse_args(argv)

    todos = arquivos_de_teste()
    visual = False
    if args.tudo:
        selecao, alterados = None, []
    else:
        try:
            alterados = arquivos_alterados(args.base)
        except (OSError, subprocess.CalledProcessError) as exc:  # sem diff confiável, roda tudo
            print(f"git diff contra {args.base} falhou ({exc}); rodando a suíte inteira.", file=sys.stderr)
            selecao, alterados = None, []
        else:
            selecao = visual_estrito(args.base, todos)
            visual = selecao is not None
            if not visual:
                selecao = None if args.visual_ou_tudo or any(
                    p.startswith(("mooduo/web/templates/", "mooduo/web/static/", "mooduo_design/"))
                    for p in alterados
                ) else selecionar(alterados, todos)
    p = plano(selecao, todos, min(2, args.grupos) if visual else args.grupos)
    if visual:
        p["modo"] = "visual"

    print(f"{len(alterados)} arquivo(s) alterado(s); modo {p['modo']}: {p['arquivos']} arquivo(s) de teste "
          f"em {len(p['grupos'])} grupo(s).", file=sys.stderr)
    if args.github_output:
        print(f"modo={p['modo']}")
        print(f"arquivos={p['arquivos']}")
        print(f"grupos={json.dumps(p['grupos'], ensure_ascii=False)}")
    else:
        print(json.dumps(p, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Publicador de snapshots do site: somente conteúdo público aprovado.

O layout é uma instância DadosSite da publicação editorial aprovada, com
páginas, tema, imagens e documentos legais íntegros. Este processo não
acessa bancos de clientes, não edita a baseline nem serve rotas HTTP.
"""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import os
import pathlib
import re
import shutil
import tempfile
from datetime import date

from mooduo.addons.mooduo_core.documentos import cnpj_valido
from mooduo.site_publico import cloud_conteudo as cloud, cloud_paginas, paginas

_URL = "https://mooduo.com.br"
_CAMINHO = re.compile(r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_MARCADOR = re.compile(r"\[(?:A DEFINIR|PREENCHER|\.\.\.)[^\]]*\]", re.I)


def _erro():
    return cloud.CloudSiteErro(503)


def _brl(centavos):
    reais, cents = divmod(centavos, 100)
    return "R$ " + f"{reais:,}".replace(",", ".") + f",{cents:02d}"


def aplicar_publicacao(baseline, publicacao):
    """Sobrepõe os campos que já existem no visual, sem fallback de contato/preço."""
    cloud.validar_publicacao(publicacao)
    doc = publicacao["document"]
    dados = copy.deepcopy(baseline)
    emp = doc["empresa"]
    cnpj = re.sub(r"\D", "", emp["cnpj"])
    # Não substituir o titular dos documentos legais via API de conteúdo.
    if not cnpj_valido(cnpj) or cnpj != re.sub(r"\D", "", dados.empresa.get("cnpj") or ""):
        raise _erro()
    if not emp["razao_social"].strip():
        raise _erro()
    dados.empresa.update(razao_social=emp["razao_social"], nome_fantasia=emp["nome_fantasia"],
                         cnpj=cnpj, report_slogan=emp["descricao"], endereco_publico=emp["endereco"],
                         municipio="", uf="", logradouro="", numero="", bairro="", cep="")
    # Contato é publicado apenas a partir do Cloud; não ressuscitar dados antigos.
    for campo in ("whatsapp", "telefone_publico", "email_publico"):
        dados.dados[campo] = ""
    contatos = {"whatsapp": "whatsapp", "telefone": "telefone_publico", "email": "email_publico"}
    for c in doc["contatos"]:
        campo = contatos.get(c["tipo"])
        if campo and c["valor"]:
            if dados.dados[campo]:
                continue  # contato principal; a lista completa usa o bloco de contato
            if campo == "email_publico":
                if not _EMAIL.fullmatch(c["valor"]):
                    raise _erro()
            elif not (10 <= len(re.sub(r"\D", "", c["valor"])) <= 13
                      and re.fullmatch(r"[0-9()+. -]+", c["valor"])):
                raise _erro()
            dados.dados[campo] = c["valor"]
    if not (dados.dados["whatsapp"] or dados.dados["email_publico"]):
        raise _erro()
    dados.dados["mostrar_endereco"] = bool(emp["endereco"])
    dados.planos = [{"nome": p["nome"], "resumo": p["descricao"],
                    "preco_publicado_txt": _brl(p["preco_centavos"]),
                    "periodicidade_publicada": p["periodicidade"], "modulos_publicados": p["modulos"]}
                   for p in doc["planos"]]
    # A aprovação converteu as seções editoriais em páginas nativas de conteúdo.
    textos = [emp["razao_social"], emp["nome_fantasia"], emp["descricao"], emp["endereco"]]
    textos += [t for p in doc["planos"] for t in (p["nome"], p["descricao"])]
    if any(_MARCADOR.search(t) for t in textos):
        raise _erro()
    for tipo in ("privacidade", "termos"):
        legal = dados.documentos.get(tipo) or {}
        try:
            vigencia = legal["vigente_de"]
            if not isinstance(vigencia, date):
                vigencia = date.fromisoformat(vigencia)
            if vigencia > date.today() or not legal["texto"].strip() or int(legal["numero"]) < 1:
                raise ValueError
        except (KeyError, AttributeError, ValueError, TypeError):
            raise _erro() from None
    if not (dados.aceite and {"privacidade", "termos"} <= dados.documentos.keys()
            and sum(bool(p.get("inicial")) for p in dados.paginas) == 1
            and any(p.get("inicial") and p.get("caminho") == "/" for p in dados.paginas)):
        raise _erro()
    for p in dados.paginas:
        if sum(b.get("tipo") == "formulario" for b in p.get("blocos", [])) > 1:
            raise _erro()  # uma sessão idempotente por formulário e página
    for chave in ("blog", "secoes"):
        slugs = [item["slug"] for item in doc[chave]]
        if len(slugs) != len(set(slugs)):
            raise _erro()
    return cloud_paginas.aplicar_paginas(dados, doc)


def _bytes(value):
    return value if isinstance(value, bytes) else value.encode("utf-8")


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _escrever(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(content)
        out.flush()
        os.fsync(out.fileno())


def _atual(root):
    pointer = root / "atual"
    if pointer.is_symlink():
        raise _erro()
    if not pointer.exists():
        return None
    numero = pointer.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[1-9][0-9]{0,8}", numero):
        raise _erro()
    pasta = root / numero
    if pasta.is_symlink() or not pasta.is_dir():
        raise _erro()
    meta = json.loads((pasta / "cloud-revision.json").read_bytes())
    if (set(meta) != {"revision", "etag"} or meta["revision"] != int(numero)
            or not cloud._ETAG.fullmatch(meta["etag"])):
        raise _erro()
    manifesto = json.loads((pasta / "manifesto.json").read_bytes())
    if not isinstance(manifesto, dict) or not {"index.html", "aceite.json", "cloud-revision.json"} <= manifesto.keys():
        raise _erro()
    for nome, digest in manifesto.items():
        if (not isinstance(nome, str) or not _CAMINHO.fullmatch(nome)
                or any(p in {".", ".."} for p in nome.split("/"))):
            raise _erro()
        arquivo = pasta / nome
        if not arquivo.is_file() or arquivo.is_symlink() or hashlib.sha256(arquivo.read_bytes()).hexdigest() != digest:
            raise _erro()
    return meta


def publicar_cloud(baseline, diretorio, *, buscar=cloud.buscar_publicacao):
    """Retorna revisão, mantendo o snapshot anterior em qualquer falha.

    O diretório precisa ser dedicado ao publicador Cloud, não compartilhado
    com o publicador ERP legado, e protegido contra escrita pelo webserver.
    """
    root = pathlib.Path(diretorio)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise _erro()
    # Um escritor por volume. O publicador legado não deve usar este volume.
    with (root / ".cloud-publicacao.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        meta = _atual(root)
        value, etag = buscar(etag=meta["etag"] if meta else None)
        if value is None:
            if not meta or etag != meta["etag"]:
                raise _erro()
            return meta["revision"]
        cloud.validar_publicacao(value)
        revision = value["revision"]
        if (not isinstance(etag, str) or not cloud._ETAG.fullmatch(etag)
                or revision > 999999999 or (meta and revision <= meta["revision"])):
            raise _erro()
        dados = aplicar_publicacao(baseline, value)
        arquivos = paginas.renderizar(dados, url_base=_URL)
        arquivos["site.css"] = (paginas.ESTATICOS_DIR / "site.css").read_bytes()
        revisoes = {dest: hashlib.sha256(dados.documentos[orig]["texto"].encode()).hexdigest()
                    for orig, dest in (("privacidade", "privacy"), ("termos", "terms"))}
        arquivos["aceite.json"] = json.dumps({"versao_texto": dados.aceite, "trial_consent": revisoes},
                                               ensure_ascii=False)
        arquivos["cloud-revision.json"] = json.dumps({"revision": revision, "etag": etag})
        if not {"index.html", "404.html", "privacidade.html", "termos.html", "tema.css",
                "site.css", "aceite.json"} <= arquivos.keys():
            raise _erro()
        for nome in arquivos:
            if not _CAMINHO.fullmatch(nome) or any(p in {".", ".."} for p in nome.split("/")):
                raise _erro()
        manifesto = {n: hashlib.sha256(_bytes(c)).hexdigest() for n, c in arquivos.items()}
        arquivos["manifesto.json"] = json.dumps(manifesto, sort_keys=True)
        destino = root / str(revision)
        if destino.exists():
            # Pode ser snapshot órfão após crash; não sobrescrever sem revisão.
            raise _erro()
        stage = pathlib.Path(tempfile.mkdtemp(prefix=".cloud-stage-", dir=root))
        pointer_tmp = None
        try:
            for nome, conteudo in arquivos.items():
                _escrever(stage / nome, _bytes(conteudo))
            for pasta, _, _ in os.walk(stage, topdown=False):
                _fsync_dir(pasta)
            # A raiz staging nasce 0700; arquivos públicos somente leitura do
            # webserver em volume readonly, grupos/UID configurados no deploy.
            os.chmod(stage, 0o755)
            stage.rename(destino)
            _fsync_dir(root)
            fd, nome = tempfile.mkstemp(prefix=".cloud-pointer-", dir=root)
            pointer_tmp = pathlib.Path(nome)
            with os.fdopen(fd, "wb") as out:
                out.write(str(revision).encode("ascii"))
                os.fchmod(out.fileno(), 0o644)
                out.flush()
                os.fsync(out.fileno())
            os.replace(pointer_tmp, root / "atual")
            _fsync_dir(root)
            return revision
        finally:
            if stage.exists():
                shutil.rmtree(stage)
            if pointer_tmp and pointer_tmp.exists():
                pointer_tmp.unlink()

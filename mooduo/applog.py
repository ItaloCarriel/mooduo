"""Logs persistentes do Mooduo.

* Arquivos JSON-lines (um objeto por linha) com rotação 10 MB × 10, na pasta
  ``MOODUO_LOG_DIR`` (no Docker: ``/app/logs``, montada em ``./logs`` do host):
    - ``<serviço>.log``          INFO ou mais (``app.log``, ``cloud.log``)
    - ``<serviço>-errors.log``   só ERROR, com traceback completo (o do app é ``errors.log``)
* Tabela ``mooduo_log_erro`` (Configurações › Técnico › Logs de erro): erros iguais
  somam ocorrências pela "impressão digital" enquanto estão novos.
* ``python -m mooduo logs --since 6h --json`` exporta os erros recentes.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import hashlib
import json
import logging
import logging.handlers
import os
import re
import sys
from pathlib import Path

log = logging.getLogger("mooduo.erros")

MAX_BYTES = 10 * 1024 * 1024
BACKUPS = 10

# Contexto da requisição atual (preenchido pelo middleware; aparece em toda linha de log).
request_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("mooduo_request_ctx", default=None)

_SECRET = re.compile(r"senha|password|passwd|secret|segredo|token|csrf|api[_-]?key|chave_api|cvv|cartao|card",
                     re.I)
_STD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


def log_dir() -> Path:
    return Path(os.getenv("MOODUO_LOG_DIR") or Path.cwd() / "logs")


# Arquivo embutido no corpo (foto do ponto, assinatura, anexo): ``data:image/jpeg;base64,...``.
_DATA_URL = re.compile(r"\s*data:[^,]{0,120};base64,", re.I)


def mask(data):
    """Esconde senhas e segredos (por nome do campo) e arquivos embutidos (``data:...;base64,``) num dict/lista.

    Foto de funcionário, assinatura e anexo não vão para o log nem para a tabela de erros, nem os primeiros
    caracteres: o cabeçalho do JPEG já traz a miniatura EXIF. Fica só o tamanho, para diagnosticar."""
    if isinstance(data, dict):
        return {k: ("***" if _SECRET.search(str(k)) and v not in ("", None) else mask(v)) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask(v) for v in data]
    if isinstance(data, str):
        if _DATA_URL.match(data):
            return f"[arquivo omitido: {len(data)} caracteres]"
        if len(data) > 2000:
            return data[:2000] + "…"
    return data


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": dt.datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        ctx = request_ctx.get()
        if ctx:
            for k in ("request_id", "method", "path", "user", "company"):
                if ctx.get(k) is not None:
                    out.setdefault(k, ctx[k])
        for k, v in record.__dict__.items():
            if k not in _STD_ATTRS and not k.startswith("_"):
                out[k] = v
        if record.exc_info:
            out["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            out["traceback"] = self.formatException(record.exc_info)
        elif record.stack_info:
            out["traceback"] = record.stack_info
        return json.dumps(out, ensure_ascii=False, default=str)


_configured: set[str] = set()


class _Console(logging.StreamHandler):
    """Console que sempre escreve no sys.stderr atual (o pytest troca o stderr)."""

    @property
    def stream(self):  # type: ignore[override]
        return sys.stderr

    @stream.setter
    def stream(self, _value):
        pass


class _NoAccess(logging.Filter):
    """O uvicorn já mostra o acesso no console; a linha do middleware vai só para o arquivo."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.name == "mooduo.http" and record.levelno < logging.WARNING)


def setup_logging(service: str = "app", directory: Path | str | None = None) -> Path | None:
    """Liga o console + os arquivos rotativos. Pode ser chamado mais de uma vez."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(getattr(h, "_mooduo_console", False) for h in root.handlers):
        ch = _Console()
        ch.addFilter(_NoAccess())
        ch.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        ch._mooduo_console = True  # type: ignore[attr-defined]
        root.addHandler(ch)
    d = Path(directory) if directory else log_dir()
    key = f"{service}:{d.resolve()}"
    if key in _configured:
        return d
    try:
        d.mkdir(parents=True, exist_ok=True)
        app_h = logging.handlers.RotatingFileHandler(d / f"{service}.log", maxBytes=MAX_BYTES, backupCount=BACKUPS,
                                                     encoding="utf-8")
        err_name = "errors.log" if service == "app" else f"{service}-errors.log"
        err_h = logging.handlers.RotatingFileHandler(d / err_name, maxBytes=MAX_BYTES, backupCount=BACKUPS,
                                                     encoding="utf-8")
    except OSError as exc:  # pasta sem permissão: segue só no console
        logging.getLogger("mooduo").warning("logs em arquivo desligados (%s): %s", d, exc)
        return None
    app_h.setLevel(logging.INFO)
    err_h.setLevel(logging.ERROR)
    for h in (app_h, err_h):
        h.setFormatter(JsonFormatter(service))
        h._mooduo_file = key  # type: ignore[attr-defined]
        root.addHandler(h)
    _configured.add(key)
    return d


def teardown_file_logging() -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_mooduo_file", None):
            root.removeHandler(h)
            h.close()
    _configured.clear()


# ---------------------------------------------------------------------------
# Banco: mooduo_log_erro
# ---------------------------------------------------------------------------
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_NUM = re.compile(r"\d+")


def _norm(s: str | None) -> str:
    return _NUM.sub("#", _UUID.sub("<id>", s or ""))[:500]


def fingerprint(origem: str, mensagem: str, caminho: str | None = None, traceback: str | None = None,
                exc_type: str | None = None) -> str:
    """Erros "iguais" = mesma origem, tipo, mensagem (sem números/ids) e lugar no código."""
    where = ""
    if traceback:
        frames = re.findall(r'File "([^"]+)", line \d+, in (\S+)', traceback)
        if frames:
            where = "%s:%s" % (Path(frames[-1][0]).name, frames[-1][1])
        elif origem == "client":
            first = next((ln.strip() for ln in traceback.splitlines()[1:] if ln.strip()), "")
            where = _norm(first)[:200]
    if not where:
        where = _norm(caminho)
    raw = "|".join([origem, exc_type or "", _norm(mensagem), where])
    return hashlib.sha1(raw.encode()).hexdigest()


def record_error(*, origem: str = "server", nivel: str = "error", mensagem: str, traceback: str | None = None,
                 caminho: str | None = None, metodo: str | None = None, http_status: int | None = None,
                 request_id: str | None = None, user_id: str | None = None, user_login: str | None = None,
                 company_id: str | None = None, detalhe: dict | None = None, exc_type: str | None = None,
                 situacao: str = "nova", conn=None) -> int | None:
    """Grava (ou soma) o erro na tabela. Nunca levanta: erro ao gravar erro só vai para o log.

    ``situacao="ignorado"``: entra já como ignorado (4xx de endereço digitado, dado inválido recusado...).
    Erro igual a um já ignorado (mesma impressão digital) soma no ignorado em vez de abrir um novo."""
    from psycopg.types.json import Jsonb

    fp = fingerprint(origem, mensagem, caminho, traceback, exc_type)
    params = dict(fp=fp, nivel=nivel, origem=origem, metodo=metodo, caminho=(caminho or "")[:1000] or None,
                  http_status=http_status, mensagem=(mensagem or "(sem mensagem)")[:4000],
                  traceback=(traceback or None) and traceback[-20000:], request_id=request_id,
                  user_id=user_id, user_login=user_login, company_id=company_id,
                  detalhe=Jsonb(mask(detalhe or {})))
    q = """INSERT INTO mooduo_log_erro (fingerprint, nivel, origem, metodo, caminho, http_status, mensagem,
                 traceback, request_id, user_id, user_login, company_id, detalhe)
           VALUES (%(fp)s, %(nivel)s, %(origem)s, %(metodo)s, %(caminho)s, %(http_status)s, %(mensagem)s,
                 %(traceback)s, %(request_id)s, %(user_id)s,
                 COALESCE(%(user_login)s, (SELECT login FROM core_user WHERE id = %(user_id)s::uuid)),
                 %(company_id)s, %(detalhe)s)
           ON CONFLICT (fingerprint) WHERE situacao = 'nova' DO UPDATE SET
             ocorrencias = mooduo_log_erro.ocorrencias + 1, ultima_vez = now(),
             nivel = CASE WHEN EXCLUDED.nivel = 'error' THEN 'error' ELSE mooduo_log_erro.nivel END,
             metodo = EXCLUDED.metodo, caminho = EXCLUDED.caminho, http_status = EXCLUDED.http_status,
             mensagem = EXCLUDED.mensagem, traceback = COALESCE(EXCLUDED.traceback, mooduo_log_erro.traceback),
             request_id = EXCLUDED.request_id, user_id = EXCLUDED.user_id, user_login = EXCLUDED.user_login,
             company_id = EXCLUDED.company_id, detalhe = EXCLUDED.detalhe
           RETURNING id"""
    params["situacao"] = "ignorado" if situacao == "ignorado" else "nova"

    def gravar(c):
        # trava a impressão digital: duas ocorrências ao mesmo tempo não abrem dois registros ignorados
        c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("mooduo_log_erro:" + fp,))
        row = c.execute(_SOMA_IGNORADO, params).fetchone()
        if row:
            return row[0]
        if params["situacao"] == "ignorado":
            return c.execute(_NOVO_IGNORADO, params).fetchone()[0]
        return c.execute(q, params).fetchone()[0]

    try:
        if conn is not None:
            with conn.transaction():
                return gravar(conn)
        from . import db

        with db.init_pool().connection() as c:
            with c.transaction():
                return gravar(c)
    except Exception:  # noqa: BLE001
        logging.getLogger("mooduo.erros").warning("não consegui gravar o erro no banco", exc_info=True)
        return None


_SOMA_IGNORADO = """UPDATE mooduo_log_erro SET ocorrencias = ocorrencias + 1, ultima_vez = now(),
         metodo = %(metodo)s, caminho = %(caminho)s, http_status = %(http_status)s, mensagem = %(mensagem)s,
         request_id = %(request_id)s, user_id = %(user_id)s, user_login = COALESCE(%(user_login)s, user_login),
         company_id = %(company_id)s, detalhe = %(detalhe)s
       WHERE id = (SELECT id FROM mooduo_log_erro WHERE fingerprint = %(fp)s AND situacao = 'ignorado'
                    ORDER BY id DESC LIMIT 1)
       RETURNING id"""
_NOVO_IGNORADO = """INSERT INTO mooduo_log_erro (fingerprint, nivel, origem, metodo, caminho, http_status, mensagem,
         traceback, request_id, user_id, user_login, company_id, detalhe, situacao, corrigida_em, corrigida_por)
       VALUES (%(fp)s, %(nivel)s, %(origem)s, %(metodo)s, %(caminho)s, %(http_status)s, %(mensagem)s,
         %(traceback)s, %(request_id)s, %(user_id)s,
         COALESCE(%(user_login)s, (SELECT login FROM core_user WHERE id = %(user_id)s::uuid)),
         %(company_id)s, %(detalhe)s, 'ignorado', now(), 'automático')
       RETURNING id"""

SITUACOES = ("nova", "corrigida", "ignorado")


# ---------------------------------------------------------------------------
# Exportar (CLI ``python -m mooduo logs``)
# ---------------------------------------------------------------------------
_SINCE = re.compile(r"^\s*(\d+)\s*([smhdw]?)\s*$", re.I)


def parse_since(s: str) -> dt.datetime:
    """``6h``, ``30m``, ``2d``, ``1w``, ``tudo`` ou data/hora ISO (``2026-11-17T08:00``; sem fuso = fuso do servidor)."""
    if (s or "").strip().lower() in ("tudo", "all"):
        return dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
    m = _SINCE.match(s or "")
    if m:
        n, unit = int(m.group(1)), (m.group(2) or "h").lower()
        delta = {"s": dt.timedelta(seconds=n), "m": dt.timedelta(minutes=n), "h": dt.timedelta(hours=n),
                 "d": dt.timedelta(days=n), "w": dt.timedelta(weeks=n)}[unit]
        return dt.datetime.now().astimezone() - delta
    try:
        t = dt.datetime.fromisoformat(s.strip())
    except ValueError as exc:
        raise ValueError(f"--since inválido: {s!r} (use 6h, 30m, 2d, tudo ou 2026-11-17T08:00)") from exc
    return t if t.tzinfo else t.astimezone()


COLS = ("id", "nivel", "origem", "situacao", "ocorrencias", "primeira_vez", "ultima_vez", "metodo", "caminho",
        "http_status", "mensagem", "request_id", "user_login", "company_id", "detalhe", "traceback")


def recent_errors(conn, since: dt.datetime, *, situacao: str | None = "nova", nivel: str | None = None,
                  origem: str | None = None, limit: int = 500) -> list[dict]:
    where, args = ["ultima_vez >= %s"], [since]
    if situacao:
        where.append("situacao = %s"); args.append(situacao)
    if nivel:
        where.append("nivel = %s"); args.append(nivel)
    if origem:
        where.append("origem = %s"); args.append(origem)
    rows = conn.execute(f"SELECT {', '.join(COLS)} FROM mooduo_log_erro WHERE {' AND '.join(where)} "
                        "ORDER BY ultima_vez DESC LIMIT %s", (*args, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(zip(COLS, r))
        for k in ("primeira_vez", "ultima_vez"):
            d[k] = d[k].astimezone().isoformat(timespec="seconds") if d[k] else None
        d["company_id"] = str(d["company_id"]) if d["company_id"] else None
        out.append(d)
    return out


def pending_summary(conn, since: dt.datetime) -> dict:
    """Fila de revisão inteira (o número do filtro "Novos" da tela), não só o que aconteceu na janela.

    ``--since`` filtra pela última ocorrência: um erro novo que parou de acontecer sai da janela e continua
    pendente. Sem este resumo a revisão por hora via "nada" com 53 novos na tela (27/11/2026)."""
    total, fora, antiga = conn.execute(
        "SELECT count(*), count(*) FILTER (WHERE ultima_vez < %s), min(ultima_vez) FROM mooduo_log_erro "
        "WHERE situacao = 'nova'", (since,)).fetchone()
    return {"novas_total": total, "novas_fora_da_janela": fora,
            "mais_antiga": antiga.astimezone().isoformat(timespec="seconds") if antiga else None}


def file_entries(since: dt.datetime, directory: Path | None = None, *, min_level: str = "WARNING") -> list[dict]:
    """Linhas dos arquivos ``*.log`` (inclui os rotacionados) desde ``since``."""
    d = directory or log_dir()
    order = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
    floor = order.get(min_level.upper(), 30)
    out: list[dict] = []
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.log*")):
        # errors.log repete o ERROR do app.log: lê um ou outro conforme o nível pedido
        if ("errors" in f.name) != (floor >= 40):
            continue
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        e = json.loads(line)
                        t = dt.datetime.fromisoformat(e["ts"])
                    except (ValueError, KeyError, TypeError):
                        continue
                    if t >= since and order.get(e.get("level", ""), 0) >= floor:
                        out.append(e)
        except OSError:
            continue
    out.sort(key=lambda e: e["ts"])
    return out


def format_text(errs: list[dict], lines: list[dict]) -> str:
    buf = []
    buf.append(f"== {len(errs)} erro(s) no banco (mooduo_log_erro) ==")
    for e in errs:
        buf.append(f"\n#{e['id']} [{e['nivel']}/{e['origem']}] {e['situacao']} ×{e['ocorrencias']}  "
                   f"{e['primeira_vez']} → {e['ultima_vez']}")
        buf.append(f"  {e['metodo'] or ''} {e['caminho'] or ''} {e['http_status'] or ''}  "
                   f"req={e['request_id'] or '-'} user={e['user_login'] or '-'}")
        buf.append(f"  {e['mensagem']}")
        if e.get("detalhe"):
            buf.append("  detalhe: " + json.dumps(e["detalhe"], ensure_ascii=False, default=str)[:1500])
        if e.get("traceback"):
            buf.append("  " + e["traceback"].rstrip().replace("\n", "\n  "))
    buf.append(f"\n== {len(lines)} linha(s) dos arquivos de log ==")
    for e in lines:
        buf.append(f"{e['ts']} {e.get('level')} {e.get('service')} {e.get('request_id', '-')} "
                   f"{e.get('method', '')} {e.get('path', '')} {e.get('msg')}")
        if e.get("traceback"):
            buf.append("  " + e["traceback"].rstrip().replace("\n", "\n  "))
    return "\n".join(buf)

"""Agregado do catálogo: ações transacionais sobre tabelas privadas, sem CRUD genérico."""

from types import SimpleNamespace
from uuid import UUID

from psycopg.rows import dict_row

from mooduo.orm import AccessError
from mooduo.uuid7 import uuid7

from . import acesso as A
from . import conteudo as C

BASE = "/treinamentos/cursos"
MAX_SECOES = 200
MAX_LICOES = 500
MAX_MIDIAS = 100 * 1024 * 1024
ESTADOS = {"rascunho": "Rascunho", "publicado": "Publicado", "arquivado": "Arquivado"}
_META = (
    "titulo",
    "descricao",
    "categoria",
    "tags",
    "nivel",
    "idioma",
    "duracao_min",
    "modalidade",
    "visibilidade",
    "inscricao",
    "conclusao",
    "nota_min",
    "sequencial",
)


def _id(valor):
    try:
        return UUID(str(valor))
    except (TypeError, ValueError) as exc:
        raise C.Erro("Identificador inválido.") from exc


def _consultar(env, query, params=()):
    with env.conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return cur.fetchall()


def _um(env, query, params=()):
    rows = _consultar(env, query, params)
    return rows[0] if rows else None


def _curso(env, cid, *, lock=False):
    papel = A.papel(env)
    r = _um(
        env,
        """SELECT c.*,u.nome AS responsavel FROM trein_curso c JOIN core_user u ON u.id=c.responsavel_id
          WHERE c.company_id=%s AND c.id=%s AND (%s OR c.responsavel_id=%s)"""
        + (" FOR UPDATE OF c" if lock else ""),
        (env.company_id, _id(cid), papel == "admin", env.user_id),
    )
    if r is None:
        raise LookupError("Curso não encontrado nesta empresa.")
    return r


def _versao(env, curso, vid=None, *, rascunho=False):
    sql = """SELECT id,company_id,curso_id,numero,revisao,titulo,descricao,categoria,tags,nivel,idioma,duracao_min,
                    modalidade,visibilidade,inscricao,conclusao,nota_min,sequencial,publicada_em,publicada_por,
                    capa IS NOT NULL AS tem_capa FROM trein_versao WHERE company_id=%s AND curso_id=%s"""
    params = [env.company_id, curso["id"]]
    if vid is not None:
        sql += " AND id=%s"
        params.append(_id(vid))
    if rascunho:
        sql += " AND publicada_em IS NULL"
    v = _um(env, sql + " ORDER BY (publicada_em IS NULL) DESC,numero DESC LIMIT 1", params)
    if not v:
        raise LookupError("Versão do curso não encontrada.")
    return v


def _editar_rascunho(env, cid, vid, rev):
    c = _curso(env, cid, lock=True)
    if c["estado"] == "arquivado":
        raise C.Erro("Este curso está arquivado. Duplique-o para editar.")
    v = _versao(env, c, vid)
    if v["publicada_em"] is not None:
        raise C.Erro("A versão publicada é imutável. Crie uma nova versão para editar.")
    if v["revisao"] != C.inteiro(rev, "revisão", 2147483647, 1):
        raise C.Erro("O rascunho mudou desde que você abriu a tela. Atualize a página e tente novamente.")
    return c, v


def _evento(env, cid, acao, vid=None, alvo=None):
    env.conn.execute(
        "INSERT INTO trein_evento(id,company_id,curso_id,ator_id,acao,versao_id,alvo_id) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (uuid7(), env.company_id, cid, env.user_id, acao, vid, alvo),
    )


def _tocar(env, v, acao, alvo=None):
    env.conn.execute(
        "UPDATE trein_versao SET revisao=revisao+1 WHERE company_id=%s AND curso_id=%s AND id=%s",
        (env.company_id, v["curso_id"], v["id"]),
    )
    _evento(env, v["curso_id"], acao, v["id"], alvo)


def listar(env, q="", estado="", pagina=1):
    papel = A.papel(env)
    q = C.texto(q, "busca", 180)
    if estado and estado not in ESTADOS:
        raise C.Erro("Filtro de situação inválido.")
    page = C.inteiro(pagina, "página", 100000, 1)
    params = (env.company_id, papel == "admin", env.user_id, estado, estado, q, "%" + q + "%", "%" + q + "%")
    base = """FROM trein_curso c JOIN core_user u ON u.id=c.responsavel_id
          JOIN LATERAL (SELECT id,numero,titulo,categoria,nivel,duracao_min,publicada_em,capa IS NOT NULL AS tem_capa
                        FROM trein_versao WHERE company_id=c.company_id AND curso_id=c.id
                        ORDER BY (publicada_em IS NULL) DESC,numero DESC LIMIT 1) v ON true
          WHERE c.company_id=%s AND (%s OR c.responsavel_id=%s)
            AND (%s='' OR c.estado=%s) AND (%s='' OR v.titulo ILIKE %s OR v.categoria ILIKE %s)"""
    total = _um(env, "SELECT count(*) AS n " + base, params)["n"]
    rows = _consultar(
        env,
        """SELECT c.id,c.estado,c.publicada_id,u.nome AS responsavel,v.id AS versao_id,v.numero,v.titulo,
            v.categoria,v.nivel,v.duracao_min,v.tem_capa,v.publicada_em,
            (SELECT count(*) FROM trein_licao l WHERE l.company_id=c.company_id AND l.curso_id=c.id AND l.versao_id=v.id) AS licoes """
        + base
        + " ORDER BY lower(v.titulo),c.id LIMIT 50 OFFSET %s",
        (*params, (page - 1) * 50),
    )
    counts = _consultar(
        env,
        """SELECT estado,count(*) AS n FROM trein_curso WHERE company_id=%s
                              AND (%s OR responsavel_id=%s) GROUP BY estado""",
        params[:3],
    )
    return rows, total, {r["estado"]: r["n"] for r in counts}


def _responsavel(env, valor=None):
    role = A.papel(env)
    uid = _id(valor) if valor else env.user_id
    if str(uid) != str(env.user_id):
        if role != "admin":
            raise AccessError("Somente o administrador altera o responsável do curso.")
        A.papel(SimpleNamespace(conn=env.conn, user_id=uid, company_id=env.company_id, company_ids=env.company_ids))
    return uid


def responsaveis(env):
    if A.papel(env) != "admin":
        return []
    # Mesma herança de grupos do núcleo, em uma consulta, sem N+1.
    return _consultar(
        env,
        """WITH RECURSIVE g(user_id,grupo_id) AS (
                SELECT user_id,grupo_id FROM acesso_usuario_grupo
                UNION SELECT g.user_id,i.implica_id FROM g JOIN acesso_grupo_implica i ON i.grupo_id=g.grupo_id)
             SELECT u.id,u.nome FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
             WHERE uc.company_id=%s AND u.ativo AND NOT coalesce((to_jsonb(u)->>'portal')::boolean,false)
             AND (u.is_admin OR EXISTS (SELECT 1 FROM g JOIN acesso_grupo a ON a.id=g.grupo_id
                    WHERE g.user_id=u.id AND a.ativo AND a.categoria=%s AND a.nome IN ('Administrador','Instrutor')))
             ORDER BY u.nome,u.id LIMIT 500""",
        (env.company_id, A.APP),
    )


def _inserir_versao(env, cid, numero, meta, capa):
    vid = uuid7()
    # As colunas são constantes do servidor, nunca parâmetros da requisição.
    env.conn.execute(
        "INSERT INTO trein_versao(id,company_id,curso_id,numero,"
        + ",".join(_META)
        + ",capa) VALUES ("
        + ",".join(["%s"] * (5 + len(_META)))
        + ")",
        (vid, env.company_id, cid, numero, *(meta[k] for k in _META), capa),
    )
    return vid


def _requisitos(env, cid, vid, ids):
    if len(ids) > 20:
        raise C.Erro("Selecione até 20 pré-requisitos.")
    ids = set(map(_id, ids))
    if cid in ids:
        raise C.Erro("O curso não pode ser pré-requisito de si mesmo.")
    if ids:
        # Apenas cursos da mesma empresa, publicados e acessíveis ao editor.
        role = A.papel(env)
        permitidos = {
            r["id"]
            for r in _consultar(
                env,
                """SELECT id FROM trein_curso WHERE company_id=%s AND estado='publicado'
                   AND (%s OR responsavel_id=%s) AND id=ANY(%s::uuid[])""",
                (env.company_id, role == "admin", env.user_id, list(ids)),
            )
        }
        # Um instrutor pode manter um requisito vinculado anteriormente pelo administrador, mas não criá-lo livremente.
        anteriores = {
            r["requisito_id"]
            for r in _consultar(
                env,
                """SELECT requisito_id FROM trein_prerequisito
                         WHERE company_id=%s AND curso_id=%s AND versao_id=%s""",
                (env.company_id, cid, vid),
            )
        }
        if ids - (permitidos | anteriores):
            raise C.Erro("Selecione somente cursos publicados e autorizados desta empresa.")
    env.conn.execute(
        "DELETE FROM trein_prerequisito WHERE company_id=%s AND curso_id=%s AND versao_id=%s",
        (env.company_id, cid, vid),
    )
    for pid in sorted(ids):
        env.conn.execute(
            "INSERT INTO trein_prerequisito(company_id,curso_id,versao_id,requisito_id) VALUES (%s,%s,%s,%s)",
            (env.company_id, cid, vid, pid),
        )


def criar(env, data, capa=None, requisitos=()):
    uid = _responsavel(env, data.get("responsavel_id"))
    meta = C.metadados(data)
    capa = C.imagem(capa, capa=True) if capa else None
    cid = uuid7()
    with env.conn.transaction():
        env.conn.execute(
            "INSERT INTO trein_curso(id,company_id,responsavel_id) VALUES (%s,%s,%s)", (cid, env.company_id, uid)
        )
        vid = _inserir_versao(env, cid, 1, meta, capa)
        _requisitos(env, cid, vid, requisitos)
        _evento(env, cid, "criar", vid)
    return cid


def editar(env, cid, vid, rev, data, capa=None, requisitos=()):
    with env.conn.transaction():
        c, v = _editar_rascunho(env, cid, vid, rev)
        meta = C.metadados(data)
        # O responsável não muda se omitido. Somente o administrador pode reatribuir.
        uid = _responsavel(env, data["responsavel_id"]) if data.get("responsavel_id") else c["responsavel_id"]
        params = [meta[k] for k in _META]
        sets = [k + "=%s" for k in _META]
        if capa:
            dados = C.imagem(capa, capa=True)
            _conferir_capacidade(env, v, novos=len(dados), capa=True)
            sets.append("capa=%s")
            params.append(dados)
        elif data.get("remover_capa") in (True, "1", "on"):
            sets.append("capa=NULL")
        env.conn.execute(
            "UPDATE trein_versao SET " + ",".join(sets) + " WHERE company_id=%s AND curso_id=%s AND id=%s",
            (*params, env.company_id, c["id"], v["id"]),
        )
        _requisitos(env, c["id"], v["id"], requisitos)
        _tocar(env, v, "editar")
        env.conn.execute(
            "UPDATE trein_curso SET responsavel_id=%s WHERE company_id=%s AND id=%s", (uid, env.company_id, c["id"])
        )
    return c["id"]


def detalhe(env, cid, vid=None):
    c = _curso(env, cid)
    v = _versao(env, c, vid)
    p = (env.company_id, c["id"], v["id"])
    secoes = _consultar(
        env,
        """SELECT id,titulo,ordem FROM trein_secao WHERE company_id=%s AND curso_id=%s AND versao_id=%s
                            ORDER BY ordem,id""",
        p,
    )
    licoes = _consultar(
        env,
        """SELECT id,secao_id,titulo,ordem,tipo,obrigatoria,texto,url,mime,arquivo IS NOT NULL AS tem_arquivo
                             FROM trein_licao WHERE company_id=%s AND curso_id=%s AND versao_id=%s ORDER BY ordem,id""",
        p,
    )
    for l in licoes:
        if l["tipo"] == "artigo":
            l["texto"] = C.artigo(l["texto"])
    for s in secoes:
        s["licoes"] = [l for l in licoes if l["secao_id"] == s["id"]]
    versoes = _consultar(
        env,
        """SELECT id,numero,publicada_em FROM trein_versao WHERE company_id=%s AND curso_id=%s ORDER BY numero DESC""",
        p[:2],
    )
    prereq = _consultar(
        env,
        """SELECT p.requisito_id,v.titulo,c.estado FROM trein_prerequisito p
                     JOIN trein_curso c ON c.company_id=p.company_id AND c.id=p.requisito_id
                     JOIN trein_versao v ON v.company_id=c.company_id AND v.curso_id=c.id AND v.id=c.publicada_id
                     WHERE p.company_id=%s AND p.curso_id=%s AND p.versao_id=%s ORDER BY v.titulo""",
        p,
    )
    eventos = _consultar(
        env,
        """SELECT e.acao,e.criado_em,e.versao_id,e.alvo_id,u.nome FROM trein_evento e JOIN core_user u ON u.id=e.ator_id
                         WHERE e.company_id=%s AND e.curso_id=%s ORDER BY e.criado_em DESC,e.id DESC LIMIT 50""",
        p[:2],
    )
    return {
        "curso": c,
        "versao": v,
        "secoes": secoes,
        "versoes": versoes,
        "requisitos": prereq,
        "eventos": eventos,
        "editavel": c["estado"] != "arquivado" and v["publicada_em"] is None,
        "tem_rascunho": any(r["publicada_em"] is None for r in versoes),
    }


def opcoes_requisitos(env, cid=None):
    role = A.papel(env)
    return _consultar(
        env,
        """SELECT c.id,v.titulo FROM trein_curso c JOIN trein_versao v
                ON v.company_id=c.company_id AND v.curso_id=c.id AND v.id=c.publicada_id
                WHERE c.company_id=%s AND c.estado='publicado' AND (%s OR c.responsavel_id=%s)
                AND c.id IS DISTINCT FROM %s::uuid ORDER BY v.titulo,c.id LIMIT 500""",
        (env.company_id, role == "admin", env.user_id, cid),
    )


def _secao(env, v, sid):
    r = _um(
        env,
        """SELECT id,titulo,ordem FROM trein_secao WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s""",
        (env.company_id, v["curso_id"], v["id"], _id(sid)),
    )
    if not r:
        raise LookupError("Seção não encontrada nesta versão.")
    return r


def salvar_secao(env, cid, vid, rev, data, sid=None):
    with env.conn.transaction():
        c, v = _editar_rascunho(env, cid, vid, rev)
        titulo = C.texto(data.get("titulo"), "o título da seção", 180, True)
        ordem = C.inteiro(data.get("ordem", 10), "ordem", 99999)
        if sid:
            sid = _secao(env, v, sid)["id"]
            env.conn.execute(
                "UPDATE trein_secao SET titulo=%s,ordem=%s WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s",
                (titulo, ordem, env.company_id, c["id"], v["id"], sid),
            )
        else:
            if (
                _um(
                    env,
                    "SELECT count(*) AS n FROM trein_secao WHERE company_id=%s AND curso_id=%s AND versao_id=%s",
                    (env.company_id, c["id"], v["id"]),
                )["n"]
                >= MAX_SECOES
            ):
                raise C.Erro(f"Esta versão já contém {MAX_SECOES} seções.")
            sid = uuid7()
            env.conn.execute(
                "INSERT INTO trein_secao(id,company_id,curso_id,versao_id,titulo,ordem) VALUES (%s,%s,%s,%s,%s,%s)",
                (sid, env.company_id, c["id"], v["id"], titulo, ordem),
            )
        _tocar(env, v, "secao", sid)
    return sid


def _licao(env, v, lid):
    r = _um(
        env,
        """SELECT id,secao_id,titulo,ordem,obrigatoria,tipo,texto,url,mime,arquivo IS NOT NULL AS tem_arquivo
                  FROM trein_licao WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s""",
        (env.company_id, v["curso_id"], v["id"], _id(lid)),
    )
    if not r:
        raise LookupError("Lição não encontrada nesta versão.")
    return r


def _conferir_capacidade(env, v, *, novos, lid=None, capa=False):
    # Conta o tamanho lógico dos arquivos sem trazer bytea para a aplicação.
    p = (env.company_id, v["curso_id"], v["id"])
    usado = _um(
        env,
        """SELECT coalesce(sum(octet_length(arquivo)),0) AS n FROM trein_licao
                         WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id IS DISTINCT FROM %s::uuid""",
        (*p, lid),
    )["n"]
    if not capa:
        usado += _um(
            env,
            """SELECT coalesce(octet_length(capa),0) AS n FROM trein_versao
                            WHERE company_id=%s AND curso_id=%s AND id=%s""",
            p,
        )["n"]
    if usado + novos > MAX_MIDIAS:
        raise C.Erro("Esta versão atingiu o limite de 100 MB em arquivos. Reduza os arquivos ou divida o curso.")


def salvar_licao(env, cid, vid, rev, data, upload=None, lid=None):
    with env.conn.transaction():
        c, v = _editar_rascunho(env, cid, vid, rev)
        sid = _secao(env, v, data.get("secao_id"))["id"]
        antiga = _licao(env, v, lid) if lid else None
        tipo = C.escolha(data.get("tipo"), "tipo de conteúdo", C.TIPOS)
        titulo = C.texto(data.get("titulo"), "o título da lição", 180, True)
        ordem = C.inteiro(data.get("ordem", 10), "ordem", 99999)
        obrigatoria = data.get("obrigatoria") in (True, "1", "on")
        html = C.artigo(data.get("texto")) if tipo == "artigo" else C.texto(data.get("texto"), "descrição", 10000)
        url = C.video_url(data.get("url")) if tipo == "video_url" else None
        manter = False
        dados, mime = None, None
        if tipo in ("imagem", "pdf", "video_arquivo"):
            if upload:
                dados, mime = C.arquivo(tipo, upload)
            elif antiga and antiga["tipo"] == tipo and antiga["tem_arquivo"]:
                manter = True
                mime = antiga["mime"]
            else:
                raise C.Erro("Escolha um arquivo para esta lição.")
        elif upload:
            raise C.Erro("Este tipo de lição não aceita arquivo.")
        if dados is not None:
            _conferir_capacidade(env, v, novos=len(dados), lid=antiga["id"] if antiga else None)
        vals = (sid, titulo, ordem, obrigatoria, tipo, html, url, mime)
        if antiga:
            lid = antiga["id"]
            env.conn.execute(
                """UPDATE trein_licao SET secao_id=%s,titulo=%s,ordem=%s,obrigatoria=%s,tipo=%s,texto=%s,url=%s,mime=%s,
                    arquivo=CASE WHEN %s THEN arquivo ELSE %s::bytea END WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s""",
                (*vals, manter, dados, env.company_id, c["id"], v["id"], lid),
            )
        else:
            if (
                _um(
                    env,
                    "SELECT count(*) AS n FROM trein_licao WHERE company_id=%s AND curso_id=%s AND versao_id=%s",
                    (env.company_id, c["id"], v["id"]),
                )["n"]
                >= MAX_LICOES
            ):
                raise C.Erro(f"Esta versão já contém {MAX_LICOES} lições.")
            lid = uuid7()
            env.conn.execute(
                """INSERT INTO trein_licao(id,company_id,curso_id,versao_id,secao_id,titulo,ordem,obrigatoria,tipo,texto,url,mime,arquivo)
                                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (lid, env.company_id, c["id"], v["id"], *vals, dados),
            )
        _tocar(env, v, "licao", lid)
    return lid


def remover_secao(env, cid, vid, rev, sid):
    with env.conn.transaction():
        c, v = _editar_rascunho(env, cid, vid, rev)
        sid = _secao(env, v, sid)["id"]
        p = (env.company_id, c["id"], v["id"], sid)
        if env.conn.execute(
            "SELECT 1 FROM trein_licao WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND secao_id=%s LIMIT 1", p
        ).fetchone():
            raise C.Erro("Remova ou mova as lições antes de excluir esta seção.")
        env.conn.execute("DELETE FROM trein_secao WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s", p)
        _tocar(env, v, "remover_secao", sid)


def remover_licao(env, cid, vid, rev, lid):
    with env.conn.transaction():
        c, v = _editar_rascunho(env, cid, vid, rev)
        lid = _licao(env, v, lid)["id"]
        env.conn.execute(
            "DELETE FROM trein_licao WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s",
            (env.company_id, c["id"], v["id"], lid),
        )
        _tocar(env, v, "remover_licao", lid)


def publicar(env, cid, vid, rev):
    with env.conn.transaction():
        # Serializa a publicação e a mudança de estado dos pré-requisitos na empresa.
        A.papel(env)
        env.conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('trein-publicar:'||%s::text,0))", (env.company_id,)
        )
        c, v = _editar_rascunho(env, cid, vid, rev)
        p = (env.company_id, c["id"], v["id"])
        cont = _um(
            env,
            """SELECT count(*) AS n,count(*) FILTER (WHERE obrigatoria) AS obrigatorias FROM trein_licao
                         WHERE company_id=%s AND curso_id=%s AND versao_id=%s""",
            p,
        )
        if not cont["n"]:
            raise C.Erro("Inclua ao menos uma lição antes de publicar.")
        if v["conclusao"] == "obrigatorias" and not cont["obrigatorias"]:
            raise C.Erro("Marque ao menos uma lição obrigatória ou escolha outra regra de conclusão.")
        if v["conclusao"] == "avaliacao":
            raise C.Erro("A publicação com avaliação obrigatória será liberada na fase de questionários.")
        if env.conn.execute(
            """SELECT 1 FROM trein_prerequisito p JOIN trein_curso c ON c.company_id=p.company_id AND c.id=p.requisito_id
                  WHERE p.company_id=%s AND p.curso_id=%s AND p.versao_id=%s AND c.estado<>'publicado' LIMIT 1""",
            p,
        ).fetchone():
            raise C.Erro("Existe pré-requisito que não está publicado.")
        ciclo = env.conn.execute(
            """WITH RECURSIVE req(id) AS (
                    SELECT requisito_id FROM trein_prerequisito WHERE company_id=%s AND curso_id=%s AND versao_id=%s
                    UNION SELECT p.requisito_id FROM req r JOIN trein_curso c ON c.id=r.id AND c.company_id=%s
                    JOIN trein_prerequisito p ON p.company_id=c.company_id AND p.curso_id=c.id AND p.versao_id=c.publicada_id)
                    SELECT 1 FROM req WHERE id=%s LIMIT 1""",
            (*p, env.company_id, c["id"]),
        ).fetchone()
        if ciclo:
            raise C.Erro("Os pré-requisitos formam um ciclo entre cursos. Revise as dependências.")
        env.conn.execute(
            "UPDATE trein_versao SET publicada_em=now(),publicada_por=%s WHERE company_id=%s AND curso_id=%s AND id=%s",
            (env.user_id, *p),
        )
        env.conn.execute(
            "UPDATE trein_curso SET estado='publicado',publicada_id=%s WHERE company_id=%s AND id=%s",
            (v["id"], env.company_id, c["id"]),
        )
        _evento(env, c["id"], "publicar", v["id"])


def _copiar(env, f, cid, numero, novo_titulo=None):
    vid = uuid7()
    p = (env.company_id, f["curso_id"], f["id"])
    cols = ",".join(_META)
    # Duplicação mantém a mídia original, sem carregar todos os binários na memória.
    meta_select = ",".join("%s" if k == "titulo" and novo_titulo else k for k in _META)
    env.conn.execute(
        "INSERT INTO trein_versao(id,company_id,curso_id,numero,"
        + cols
        + ",capa) SELECT %s,company_id,%s,%s,"
        + meta_select
        + ",capa FROM trein_versao WHERE company_id=%s AND curso_id=%s AND id=%s",
        (vid, cid, numero, *([novo_titulo] if novo_titulo else []), *p),
    )
    for s in _consultar(
        env, "SELECT id,titulo,ordem FROM trein_secao WHERE company_id=%s AND curso_id=%s AND versao_id=%s", p
    ):
        sid = uuid7()
        env.conn.execute(
            "INSERT INTO trein_secao(id,company_id,curso_id,versao_id,titulo,ordem) VALUES (%s,%s,%s,%s,%s,%s)",
            (sid, env.company_id, cid, vid, s["titulo"], s["ordem"]),
        )
        for l in _consultar(
            env,
            "SELECT id FROM trein_licao WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND secao_id=%s",
            (*p, s["id"]),
        ):
            env.conn.execute(
                """INSERT INTO trein_licao(id,company_id,curso_id,versao_id,secao_id,titulo,ordem,obrigatoria,tipo,texto,url,mime,arquivo)
                         SELECT %s,company_id,%s,%s,%s,titulo,ordem,obrigatoria,tipo,texto,url,mime,arquivo FROM trein_licao
                         WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s""",
                (uuid7(), cid, vid, sid, *p, l["id"]),
            )
    env.conn.execute(
        """INSERT INTO trein_prerequisito(company_id,curso_id,versao_id,requisito_id)
                         SELECT company_id,%s,%s,requisito_id FROM trein_prerequisito WHERE company_id=%s AND curso_id=%s AND versao_id=%s""",
        (cid, vid, *p),
    )
    return vid


def nova_versao(env, cid):
    with env.conn.transaction():
        c = _curso(env, cid, lock=True)
        if c["estado"] != "publicado":
            raise C.Erro("Somente um curso publicado pode receber nova versão.")
        v = _versao(env, c)
        if v["publicada_em"] is None:
            raise C.Erro("Já existe um rascunho deste curso.")
        vid = _copiar(env, v, c["id"], v["numero"] + 1)
        _evento(env, c["id"], "nova_versao", vid)
    return vid


def duplicar(env, cid, vid=None):
    with env.conn.transaction():
        c = _curso(env, cid, lock=True)
        v = _versao(env, c, vid)
        novo = uuid7()
        env.conn.execute(
            "INSERT INTO trein_curso(id,company_id,responsavel_id) VALUES (%s,%s,%s)",
            (novo, env.company_id, env.user_id),
        )
        vid_nova = _copiar(env, v, novo, 1, v["titulo"][:171] + " (cópia)")
        _evento(env, novo, "duplicar", vid_nova)
    return novo


def arquivar(env, cid):
    with env.conn.transaction():
        A.papel(env)
        env.conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('trein-publicar:'||%s::text,0))", (env.company_id,)
        )
        c = _curso(env, cid, lock=True)
        if c["estado"] == "arquivado":
            return
        env.conn.execute(
            "UPDATE trein_curso SET estado='arquivado' WHERE company_id=%s AND id=%s", (env.company_id, c["id"])
        )
        _evento(env, c["id"], "arquivar")


def midia(env, cid, vid, lid=None):
    c = _curso(env, cid)
    v = _versao(env, c, vid)
    p = (env.company_id, c["id"], v["id"])
    if lid is None:
        row = env.conn.execute(
            "SELECT capa FROM trein_versao WHERE company_id=%s AND curso_id=%s AND id=%s", p
        ).fetchone()
        if row and row[0]:
            return bytes(row[0]), "image/jpeg"
    else:
        row = env.conn.execute(
            "SELECT arquivo,mime FROM trein_licao WHERE company_id=%s AND curso_id=%s AND versao_id=%s AND id=%s",
            (*p, _id(lid)),
        ).fetchone()
        if row and row[0]:
            return bytes(row[0]), row[1]
    raise LookupError("Arquivo não encontrado.")

"""Logs 757 e 778: logo depois de Instalar em Apps, o redirecionamento para o app (/locacao/contratos,
/integracoes/mcp) dava 404, porque o módulo ficava desligado na empresa ativa (fora do ramo ou ``so_a_mao``) até
alguém ligá-lo em Configurações › Módulos da empresa. Agora instalar liga o módulo na empresa em que se instalou."""

from __future__ import annotations

from mooduo import db
from mooduo.addons.mooduo_core import segmentos as SEG

MODULO = "mooduo_mcp" if "mooduo_mcp" in SEG.OPCIONAIS else "mooduo_mensagens"   # opcional "so_a_mao"


def _estado_salvo(conn, cid):
    return conn.execute("SELECT module, ativo, origem FROM core_company_module WHERE company_id = %s",
                        (cid,)).fetchall()


def _restaurar(conn, cid, linhas):
    conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (cid,))
    for m, a, o in linhas:
        conn.execute("INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,%s)",
                     (cid, m, a, o))


def test_instalar_liga_o_opcional_desligado_na_empresa_ativa():
    import mooduo.web.app as A

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT id FROM core_company ORDER BY id LIMIT 1").fetchone()[0]
        antes = _estado_salvo(conn, cid)
        try:
            with conn.transaction():
                SEG.aplicar_ramo(conn, cid)                         # empresa configurada pelo ramo
                SEG._gravar(conn, cid, MODULO, False, "segmento")
            SEG.limpar_cache()
            assert MODULO in SEG.desligados(conn, cid)
            ligados = A.ligar_na_empresa_ativa(conn, cid, [MODULO])
            assert ligados == [MODULO]
            assert MODULO not in SEG.desligados(conn, cid)
            # o que já estava ligado continua ligado
            assert set(SEG.desligados(conn, cid)) <= {m for m, a, _o in _estado_salvo(conn, cid) if not a}
            assert A.ligar_na_empresa_ativa(conn, cid, [MODULO]) == []       # idempotente
        finally:
            with conn.transaction():
                _restaurar(conn, cid, antes)
            SEG.limpar_cache()


def test_empresa_nao_configurada_mantem_o_que_via_e_ganha_o_novo():
    import mooduo.web.app as A

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT id FROM core_company ORDER BY id LIMIT 1").fetchone()[0]
        antes = _estado_salvo(conn, cid)
        try:
            with conn.transaction():
                conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (cid,))
            SEG.limpar_cache()
            instalados = A.installed_modules(conn)
            via = {m for m in SEG.OPCIONAIS if SEG.ligado_sem_configuracao(m, instalados)}
            A.ligar_na_empresa_ativa(conn, cid, [MODULO])
            est = SEG.estado(conn, cid)
            assert est is not None and est[MODULO]
            assert all(est[m] for m in via)
        finally:
            with conn.transaction():
                _restaurar(conn, cid, antes)
            SEG.limpar_cache()

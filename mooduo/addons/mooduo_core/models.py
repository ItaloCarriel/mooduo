"""Modelos do mooduo_core."""

from __future__ import annotations

from mooduo.orm import Model, computed, fields

from . import segmentos as _segmentos


def format_cnpj(c: str | None) -> str:
    c = (c or "").strip()
    if len(c) != 14:
        return c
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def format_doc(d: str | None) -> str:
    d = (d or "").strip()
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return format_cnpj(d)


UFS = [(u, u) for u in ("AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB",
                       "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO")]
SEGMENTOS = [("varejo", "Varejo"), ("restaurante", "Restaurante"), ("servicos", "Serviços")]
# Cabeçalhos de relatório (o mesmo papel do external layout do Odoo).
LAYOUTS_DOCUMENTO = [
    ("light", "Claro"), ("boxed", "Caixa"), ("bold", "Forte"), ("striped", "Listrado"),
    ("bubble", "Bolhas"), ("wave", "Onda"), ("folder", "Pasta"),
]
REGIMES = [("simples", "Simples Nacional"), ("simples_excesso", "Simples Nacional – excesso de sublimite"),
           ("presumido", "Lucro Presumido (PIS/COFINS cumulativo)"),
           ("real", "Lucro Real (PIS/COFINS não cumulativo)"),
           ("normal", "Regime normal (defina Lucro Presumido ou Lucro Real)"),
           ("mei", "MEI")]


def only_digits(s) -> str:
    return "".join(ch for ch in str(s or "") if ch.isdigit())


def cnpj_valido(c: str | None) -> bool:
    """CNPJ com 14 números e os dois dígitos verificadores corretos."""
    c = only_digits(c)
    if len(c) != 14 or c == c[0] * 14:
        return False

    def dv(nums: str, pesos: list[int]) -> str:
        r = sum(int(n) * p for n, p in zip(nums, pesos)) % 11
        return "0" if r < 2 else str(11 - r)

    d1 = dv(c[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = dv(c[:12] + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return c[12:] == d1 + d2


def is_admin(env) -> bool:
    """Usuário de sistema (sem user_id: seed, testes, relay) é tratado como administrador."""
    if env.user_id is None:
        return True
    row = env.conn.execute("SELECT is_admin FROM core_user WHERE id=%s AND ativo", (env.user_id,)).fetchone()
    return bool(row and row[0])


def is_developer(env) -> bool:
    """Usuário de sistema conta como desenvolvedor. Os demais, só se o administrador marcou."""
    if env.user_id is None:
        return True
    row = env.conn.execute("SELECT is_developer FROM core_user WHERE id=%s AND ativo", (env.user_id,)).fetchone()
    return bool(row and row[0])


def _so_admin(env, what: str) -> None:
    from mooduo.orm import AccessError

    if not is_admin(env):
        raise AccessError(f"Só administradores podem alterar {what}. Peça a um deles.")


def company_tree(conn, ids=None, *, only_active: bool = False) -> list[tuple]:
    """Empresas em ordem de árvore (matriz e logo abaixo as filiais): ``[(id, nome, nível, parent_id)]``.

    Com ``ids``, só essas entram; a filial cuja matriz ficou de fora sobe para o nível
    da matriz visível mais próxima (como no seletor de empresas do Odoo).
    """
    rows = conn.execute(
        "SELECT id, coalesce(nome_fantasia, razao_social), parent_id, ativo FROM core_company").fetchall()
    parent = {r[0]: r[2] for r in rows}
    keep = {r[0] for r in rows if (ids is None or r[0] in set(ids)) and (r[3] or not only_active)}
    names = {r[0]: r[1] for r in rows}

    def visible_parent(cid):
        p, seen = parent.get(cid), set()
        while p is not None and p not in keep and p not in seen:
            seen.add(p)
            p = parent.get(p)
        return p if p in keep else None

    kids: dict = {}
    for cid in keep:
        kids.setdefault(visible_parent(cid), []).append(cid)
    out: list[tuple] = []

    def walk(pid, depth, seen):
        for cid in sorted(kids.get(pid, []), key=lambda x: (names[x] or "").lower()):
            if cid in seen:
                continue
            out.append((cid, names[cid], depth, parent.get(cid)))
            walk(cid, depth + 1, seen | {cid})
    walk(None, 0, set())
    return out


def descendants(conn, company_id) -> list:
    """Todas as filiais (qualquer nível) de uma empresa."""
    rows = conn.execute(
        """WITH RECURSIVE d AS (SELECT id FROM core_company WHERE parent_id = %s
              UNION SELECT c.id FROM core_company c JOIN d ON c.parent_id = d.id)
           SELECT id FROM d""", (company_id,)).fetchall()
    return [r[0] for r in rows]


def ancestors(conn, company_id) -> list[tuple]:
    """Matriz, matriz da matriz… (a mais próxima primeiro): ``[(id, nome)]``."""
    out, seen, cur = [], {company_id}, company_id
    while cur is not None:
        row = conn.execute("SELECT parent_id FROM core_company WHERE id=%s", (cur,)).fetchone()
        cur = row[0] if row else None
        if cur is None or cur in seen:
            break
        seen.add(cur)
        nome = conn.execute("SELECT coalesce(nome_fantasia, razao_social) FROM core_company WHERE id=%s",
                            (cur,)).fetchone()[0]
        out.append((cur, nome))
    return out


def _company_hook(model, vals: dict, rec) -> dict:
    env = model.env
    _so_admin(env, "as empresas")
    cur = dict(rec._records[0]) if rec else {}
    for k in ("razao_social", "nome_fantasia", "logradouro", "numero", "complemento", "bairro", "municipio",
              "telefone", "email", "inscricao_municipal"):
        if k in vals and isinstance(vals[k], str):
            vals[k] = vals[k].strip() or None
    if "razao_social" in vals or not rec:
        if not vals.get("razao_social") and not cur.get("razao_social"):
            raise ValueError("Preencha a razão social da empresa.")
    if "cnpj" in vals or not rec:
        c = only_digits(vals.get("cnpj"))
        if not c:
            raise ValueError("Preencha o CNPJ da empresa.")
        if not cnpj_valido(c):
            raise ValueError("CNPJ inválido: confira os 14 números (os dois últimos são dígitos de controle).")
        vals["cnpj"] = c
    if vals.get("inscricao_estadual") is not None:
        bruto = str(vals["inscricao_estadual"]).strip().upper()
        if bruto.startswith("ISENT"):
            ie = "ISENTO"
        else:
            ie = only_digits(bruto)
            if bruto and not ie:
                raise ValueError("Inscrição estadual: use só os números (até 14) ou escreva ISENTO.")
        if ie and ie != "ISENTO" and not 2 <= len(ie) <= 14:
            raise ValueError("Inscrição estadual: use só os números (até 14) ou escreva ISENTO.")
        vals["inscricao_estadual"] = ie or None
    if vals.get("inscricao_municipal"):
        vals["inscricao_municipal"] = vals["inscricao_municipal"].upper().replace(" ", "")
    if vals.get("cep") is not None:
        bruto = str(vals["cep"])
        cep = only_digits(bruto)
        if bruto.strip() and not cep:
            raise ValueError("CEP: use os 8 números, por exemplo 69005-010.")
        if cep and len(cep) != 8:
            raise ValueError("CEP: use os 8 números, por exemplo 69005-010.")
        vals["cep"] = cep or None
    if "municipio_ibge" in vals or not rec:
        ibge = only_digits(vals.get("municipio_ibge") or cur.get("municipio_ibge"))
        if len(ibge) != 7:
            raise ValueError("Código IBGE do município: use os 7 números (Manaus é 1302603).")
        vals["municipio_ibge"] = ibge
    if "uf" in vals or not rec:
        uf = (vals.get("uf") or cur.get("uf") or "").strip().upper()
        if uf not in dict(UFS):
            raise ValueError("UF: escolha o estado da lista.")
        vals["uf"] = uf
    if not rec:
        vals.setdefault("segmento", "varejo")
        vals.setdefault("regime_tributario", "simples")
    for k, label in (("segmento", "Segmento"), ("regime_tributario", "Regime tributário")):
        if k in vals and not vals[k]:
            raise ValueError(f"{label}: escolha uma opção da lista.")
    rid = rec.id if rec else None
    if "parent_id" in vals and vals["parent_id"]:
        pid = vals["parent_id"]
        if pid == rid:
            raise ValueError("Empresa-mãe: uma empresa não pode ser matriz dela mesma.")
        chain = [a for a, _n in ancestors(env.conn, pid)]
        if rid is not None and rid in chain:
            raise ValueError("Empresa-mãe: a escolhida é filial desta empresa. Escolha outra.")
        if not vals.get("group_id"):
            g = env.conn.execute("SELECT group_id FROM core_company WHERE id=%s", (pid,)).fetchone()
            if g and not rec:
                vals["group_id"] = g[0]
    if not rec and not vals.get("group_id"):
        g = env.conn.execute(
            "SELECT group_id FROM core_company WHERE id = %s UNION ALL SELECT id FROM core_company_group LIMIT 1",
            (env.company_id,)).fetchone()
        if g is None:
            raise ValueError("Cadastre primeiro o grupo de empresas.")
        vals["group_id"] = g[0]
    if rec and vals.get("ativo") is False and cur.get("ativo"):
        if rid == env.company_id:
            raise ValueError("Você está nesta empresa agora. Troque a empresa no topo antes de arquivá-la.")
        users = env.conn.execute("SELECT nome FROM core_user WHERE company_id=%s AND ativo ORDER BY nome",
                                 (rid,)).fetchall()
        if users:
            raise ValueError(f"Esta é a empresa padrão de {', '.join(u[0] for u in users[:3])}. "
                             "Mude a empresa padrão desses usuários antes de arquivar.")
    return vals


UNIDADES = [
    ("un", "Unidade (un)"), ("kg", "Quilograma (kg)"), ("g", "Grama (g)"), ("ton", "Tonelada (ton)"),
    ("l", "Litro (l)"), ("ml", "Mililitro (ml)"), ("m", "Metro (m)"), ("cm", "Centímetro (cm)"),
    ("m2", "Metro quadrado (m²)"), ("m3", "Metro cúbico (m³)"), ("cx", "Caixa (cx)"), ("pc", "Peça (pç)"),
    ("pct", "Pacote (pct)"), ("fd", "Fardo (fd)"), ("sc", "Saco (sc)"), ("dz", "Dúzia (dz)"), ("par", "Par (par)"),
    ("rl", "Rolo (rl)"), ("kit", "Kit (kit)"), ("h", "Hora (h)"),
]


class Company(Model):
    _name = "core.company"
    _description = "Empresa (CNPJ)"
    _order = "razao_social"
    _rec_name = "razao_social"
    _vals_hooks = [_company_hook, _segmentos._vals_atividade]

    group_id = fields.Many2one("core.company_group", "Grupo", readonly=True)
    parent_id = fields.Many2one("core.company", "Empresa-mãe (matriz)",
                                help="Deixe vazio se esta é a matriz. Filiais herdam as configurações da matriz.")
    cnpj = fields.Char("CNPJ", required=True)
    cnpj_raiz = fields.Char("CNPJ raiz", generated=True)
    razao_social = fields.Char("Razão social", required=True)
    nome_fantasia = fields.Char("Nome fantasia", help="Nome que aparece no topo da tela e no cupom.")
    segmento = fields.Selection(SEGMENTOS, "Segmento", required=True, default="varejo")
    atividade = fields.Selection(_segmentos.OPCOES, "Ramo de atividade",
                                 help="Define os módulos que a empresa usa (pet shop, oficina, restaurante…). "
                                      "Ajuste fino em Configurações › Módulos por empresa.")
    regime_tributario = fields.Selection(REGIMES, "Regime tributário", required=True, default="simples")
    crt = fields.Integer("CRT", generated=True)
    inscricao_estadual = fields.Char("Inscrição estadual", help="Só os números, ou ISENTO.")
    inscricao_municipal = fields.Char("Inscrição municipal")
    cep = fields.Char("CEP")
    logradouro = fields.Char("Endereço", help="Rua, avenida…")
    numero = fields.Char("Número")
    complemento = fields.Char("Complemento")
    bairro = fields.Char("Bairro")
    municipio = fields.Char("Cidade")
    uf = fields.Selection(UFS, "UF", required=True, default="AM")
    municipio_ibge = fields.Char("Código IBGE da cidade", required=True, help="7 números. Manaus: 1302603.")
    telefone = fields.Char("Telefone")
    email = fields.Char("E-mail")
    logo = fields.Binary("Logo")
    report_layout = fields.Selection(
        LAYOUTS_DOCUMENTO, "Layout dos documentos",
        help="Cabeçalho usado na impressão dos relatórios desta empresa.")
    report_cor_primaria = fields.Char("Cor principal dos documentos")
    report_cor_secundaria = fields.Char("Cor de apoio dos documentos")
    report_slogan = fields.Char("Frase do cabeçalho")
    report_rodape = fields.Text("Texto do rodapé")
    ativo = fields.Boolean("Ativa", default=True)

    @computed("nome_fantasia", "razao_social", "cnpj")
    def _compute_display_name(self):
        for c in self:
            c.display_name = f"{c.nome_fantasia or c.razao_social} ({format_cnpj(c.cnpj)})"

    # Campos da tela que não são colunas: valores de configuração da empresa (fuso, moeda…).
    # O módulo de Configurações preenche: {campo: chave} e a função que grava fn(env, company_id, {chave: valor}).
    _virtual_settings: dict = {}
    _virtual_apply = None

    def _split_virtual(self, vals: dict) -> dict:
        return {self._virtual_settings[k]: vals.pop(k) for k in list(vals) if k in self._virtual_settings}

    def write(self, vals):
        vals = dict(vals)
        extra = self._split_virtual(vals)
        if vals:
            super().write(vals)
        elif extra:
            _so_admin(self.env, "as empresas")
        if extra and type(self)._virtual_apply:
            for cid in self.ids:
                type(self)._virtual_apply(self.env, cid, extra)
        return self

    def create_batch(self, rows):
        rows = [dict(r) for r in rows] if isinstance(rows, list) else rows
        extras = [self._split_virtual(r) for r in rows] if isinstance(rows, list) else []
        rs = super().create_batch(rows)
        env = self.env
        node = env.node_id
        if node is not None and env.conn.execute("SELECT to_regclass('sync_node_company')").fetchone()[0] is None:
            node = None  # módulo de sincronização ainda não instalado
        for r, extra in zip(rs._records, extras):
            if extra and type(self)._virtual_apply:
                type(self)._virtual_apply(env, r["id"], extra)
        for r in rs._records:
            # nova empresa já funciona neste balcão: o nó a atende e quem a criou passa a acessá-la
            if node is not None:
                env.conn.execute("INSERT INTO sync_node_company (node_id, company_id) VALUES (%s,%s) "
                                 "ON CONFLICT DO NOTHING", (node, r["id"]))
            if env.user_id is not None:
                env.conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s,%s) "
                                 "ON CONFLICT DO NOTHING", (env.user_id, r["id"]))
        return rs


def _user_hook(model, vals: dict, rec) -> dict:
    env = model.env
    _so_admin(env, "os usuários")
    from mooduo.security import hash_password

    cur = dict(rec._records[0]) if rec else {}
    if "nome" in vals:
        vals["nome"] = (vals["nome"] or "").strip()
    if not (vals.get("nome") if "nome" in vals else cur.get("nome")):
        raise ValueError("Preencha o nome do usuário.")
    if "login" in vals or not rec:
        login = (vals.get("login") or "").strip().lower()
        if not login or " " in login or len(login) < 3:
            raise ValueError("Login: use pelo menos 3 letras ou números, sem espaços (ex.: ana.souza).")
        vals["login"] = login
    if "desconto_maximo_percentual" in vals:
        limite = vals["desconto_maximo_percentual"]
        if limite in (None, ""):
            vals["desconto_maximo_percentual"] = None
        else:
            from decimal import Decimal, InvalidOperation

            try:
                limite = Decimal(str(limite))
            except InvalidOperation:
                raise ValueError("Desconto máximo: informe um percentual, ex.: 10.") from None
            if limite < 0 or limite > 100:
                raise ValueError("Desconto máximo: fica entre 0 e 100%. Vazio = sem limite.")
            vals["desconto_maximo_percentual"] = limite
    senha = vals.pop("nova_senha", None)
    if senha:
        if len(senha) < 6:
            raise ValueError("Senha: use pelo menos 6 caracteres.")
        vals["password_hash"] = hash_password(senha)
    elif not rec:
        raise ValueError("Defina uma senha inicial para o usuário (pelo menos 6 caracteres).")
    allowed = list(vals["company_ids"]) if "company_ids" in vals else (list(cur.get("company_ids") or []) if rec else [])
    if "company_ids" in vals or not rec:
        if not allowed:
            raise ValueError("Empresas permitidas: escolha pelo menos uma empresa.")
    default = vals.get("company_id") if "company_id" in vals else cur.get("company_id")
    if not default and allowed:
        default = vals["company_id"] = allowed[0]
    if default not in allowed:
        raise ValueError("Empresa padrão: precisa ser uma das empresas permitidas.")
    if vals.get("is_developer") is False and rec:
        env.conn.execute("UPDATE core_user SET developer_mode = false WHERE id=%s", (rec.id,))
    if rec and rec.id == env.user_id:
        if vals.get("is_admin") is False and cur.get("is_admin"):
            raise ValueError("Você não pode tirar o seu próprio acesso de administrador. Peça a outro administrador.")
        if vals.get("ativo") is False:
            raise ValueError("Você não pode arquivar o seu próprio usuário.")
    if rec and cur.get("is_admin") and cur.get("ativo") and (vals.get("is_admin") is False or vals.get("ativo") is False):
        n = env.conn.execute("SELECT count(*) FROM core_user WHERE is_admin AND ativo AND id <> %s",
                             (rec.id,)).fetchone()[0]
        if n == 0:
            raise ValueError("Este é o único administrador ativo. Torne outro usuário administrador antes.")
    return vals


class User(Model):
    _name = "core.user"
    _description = "Usuário"
    _order = "nome"
    _vals_hooks = [_user_hook]

    login = fields.Char("Login", required=True, help="Usado para entrar. Letras minúsculas, sem espaços.")
    nome = fields.Char("Nome", required=True)
    foto = fields.Binary("Foto")
    password_hash = fields.Char(readonly=True)
    nova_senha = fields.Char("Nova senha", store=False,
                             help="Deixe vazio para manter a senha atual. Mínimo de 6 caracteres.")
    company_ids = fields.Many2many("core.company", "core_user_company", "Empresas permitidas",
                                   column1="user_id", column2="company_id",
                                   help="O usuário só vê os dados destas empresas. Filiais não entram sozinhas.")
    company_id = fields.Many2one("core.company", "Empresa padrão", required=True,
                                 help="Empresa em que ele entra. Precisa estar entre as permitidas.")
    ativo = fields.Boolean("Ativo", default=True)
    is_admin = fields.Boolean("Administrador", default=False,
                              help="Pode mudar Configurações, empresas e usuários.")
    tema = fields.Selection([("system", "Automático (segue o sistema)"), ("light", "Claro"), ("dark", "Escuro")],
                            "Tema", default="system", help="Aparência do Mooduo para este usuário.")
    assinatura = fields.Html("Assinatura de e-mail",
                             help="Texto que entra nos e-mails que usam a variável assinatura no modelo "
                                  "(como a assinatura do Odoo). Aceita HTML simples (negrito, links).")
    assinatura_imagem = fields.Binary(
        "Assinatura (rubrica)",
        help="Rubrica desenhada na tela ou importada como imagem (PNG). Aparece nos documentos "
             "(pedido de venda, pedido de compra e ordem de serviço) de quem gera o relatório.")
    is_developer = fields.Boolean("Desenvolvedor", default=False,
                                  help="Vê os módulos técnicos e pode ligar o modo desenvolvedor. "
                                       "Só um administrador marca isso.")
    desconto_maximo_percentual = fields.Numeric(
        "Desconto máximo (%)", digits=(8, 4),
        help="Maior desconto que este usuário pode conceder, em qualquer processo (pedido, fatura, "
             "PDV, ordem de serviço, baixa). Vazio = sem limite. Administrador não tem limite.")

    @computed("nome", "login")
    def _compute_display_name(self):
        for u in self:
            u.display_name = u.nome if not u.login or u.nome == u.login else f"{u.nome} ({u.login})"


class Produto(Model):
    _name = "core.produto"
    _description = "Produto"
    _order = "nome"
    _company_shareable = True
    _sync_columns = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    sku = fields.Char("Código (SKU)", required=True, help="Código que o operador vê e digita.")
    gtin = fields.Char("Código de barras")
    nome = fields.Char("Nome", required=True)
    uom = fields.Selection(UNIDADES, "Unidade", default="un",
                           help="Unidade de venda do produto. Dá para incluir outras em Configurações › Técnico › Campos.")
    preco_base = fields.Numeric("Preço de varejo", default=0)
    ativo = fields.Boolean(default=True)
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime("Cadastrado em", readonly=True)
    local_updated_at = fields.Datetime("Última alteração", readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)
    deleted_at = fields.Datetime(readonly=True)

    @computed("sku", "nome")
    def _compute_display_name(self):
        for p in self:
            p.display_name = f"[{p.sku}] {p.nome}"


class Parceiro(Model):
    _name = "core.parceiro"
    _description = "Cliente"
    _order = "nome"
    _company_shareable = True
    _sync_columns = True
    _sync_publish = True
    _sync_segredos = ("senha_venda_prazo",)       # senha de autorização da venda a prazo: não sobe no sync

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    nome = fields.Char("Nome", required=True)
    cpf_cnpj = fields.Char("CPF/CNPJ")
    email = fields.Char("E-mail")
    telefone = fields.Char("Telefone")
    municipio_ibge = fields.Char("Município (IBGE)")
    consentimento_lgpd = fields.Json("Consentimento LGPD")
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime(readonly=True)
    local_updated_at = fields.Datetime(readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)
    deleted_at = fields.Datetime(readonly=True)

    @computed("nome", "cpf_cnpj")
    def _compute_display_name(self):
        for p in self:
            row = p._records[0]
            if row.get("tipo_pessoa") == "juridica":
                nome = row.get("razao_social") or row.get("nome_fantasia") or row.get("nome")
            else:
                nome = row.get("nome")
            doc = row.get("cnpj") or row.get("cpf") or row.get("cpf_cnpj")
            p.display_name = f"{nome} — {format_doc(doc)}" if doc else nome


def _cor_da_etiqueta(env) -> int:
    """Como o crm.tag do Odoo: cada etiqueta nova ganha uma cor sorteada de 1 a 11."""
    import random

    return random.randint(1, 11)


class EtiquetaGerencial(Model):
    """Etiqueta gerencial, no modelo da etiqueta do Odoo (crm.tag): nome único, cor de 0 a 11 e arquivar em vez de apagar."""

    _name = "etiqueta.gerencial"
    _description = "Etiqueta gerencial"
    _company_scoped = True
    _order = "nome"
    _rec_name = "nome"

    company_id = fields.Many2one("core.company", "Empresa", help="Preenchida sozinha com a empresa ativa.")
    nome = fields.Char("Etiqueta", required=True)
    cor = fields.Integer("Cor", default=_cor_da_etiqueta, help="Índice de cor, de 0 a 11, como nas etiquetas do Odoo.")
    ativo = fields.Boolean("Ativo", default=True)


_segmentos.instalar_gancho()          # trocar o ramo da empresa liga os módulos dele (por empresa)

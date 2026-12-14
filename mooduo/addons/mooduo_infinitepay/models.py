"""Configuração por empresa e histórico local (sem sincronizar credenciais)."""
from mooduo.orm import AccessError, Model, fields

from . import credenciais


class Config(Model):
    _name = "infinitepay.config"
    _description = "Conta InfinitePay"
    _company_scoped = True
    _rec_name = "nome"
    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    handle = fields.Char("InfiniteTag sem $", required=True)
    chave_status = fields.Char("Chave da API", store=False, readonly=True,
                               help="Só para leitura: quando a chave foi cadastrada.")
    chave_api = fields.Char("Chave da API", store=False,
                            help="Guardada cifrada no servidor ao salvar. Depois de salva, a tela não mostra a chave.")
    segredo_ref = fields.Char("Variável de ambiente (piloto)",
                              help="Só contas do piloto. Sem chave cadastrada na conta, o envio usa esta variável.")
    diario_id = fields.Many2one("fin.diario", "Diário do recebível InfinitePay", required=True, check_company=True)
    url_publica = fields.Char("URL pública HTTPS do Mooduo", required=True)
    ambiente = fields.Selection([("producao", "Produção"), ("sandbox", "Sandbox (testes)")],
                                "Ambiente", required=True, default="producao",
                                help="Sandbox: use a conta/chave de testes e cole a URL base da sandbox abaixo.")
    url_base = fields.Char("URL base da API", required=True,
                           default="https://api.checkout.infinitepay.io",
                           help="Produção: https://api.checkout.infinitepay.io. "
                                "Sandbox: cole a URL base informada pela InfinitePay para a sua conta de testes.")
    ativo = fields.Boolean("Ativo", default=True)

    def _administrador(self):
        if self.env.user_id and not self.env.conn.execute(
                'SELECT 1 FROM core_user WHERE id=%s AND is_admin AND ativo', (self.env.user_id,)).fetchone():
            raise AccessError('Somente administradores podem configurar a conta InfinitePay.')

    def _uma_ativa_por_empresa(self, company_ids, excluir=()):
        """O banco aceita uma conta ativa por empresa (índice ``infinitepay_config_ativa``): avisa antes, com o que
        fazer, em vez do genérico "Esse registro já existe"."""
        for cid in {c for c in company_ids if c}:
            row = self.env.conn.execute(
                "SELECT nome FROM infinitepay_config WHERE company_id = %s AND ativo AND NOT (id = ANY(%s)) LIMIT 1",
                (cid, [str(x) for x in excluir])).fetchone()
            if row:
                raise ValueError(f"Esta empresa já tem a conta InfinitePay ativa \"{row[0]}\". Edite essa conta ou "
                                 "desmarque Ativo nela antes de ativar outra.")

    def create_batch(self, vals):
        self._administrador()
        if isinstance(vals, dict):
            return super().create_batch(vals)          # o ORM recusa dict com a mensagem própria
        if len(vals) > 1 and any(r.get("chave_api") for r in vals):
            raise ValueError("Cadastre uma conta InfinitePay por vez quando informar a chave da API.")
        vals = [dict(r) for r in vals]
        chaves = [r.pop("chave_api", None) or None for r in vals]
        chave = chaves[0] if chaves else None
        if chave:
            credenciais.conferir_cifra(chave)          # recusa antes de criar a conta sem chave-mestra
        ativas = [r.get("company_id") or self.env.company_id for r in vals if r.get("ativo", True)]
        if len(ativas) != len(set(ativas)):
            raise ValueError("Só uma conta InfinitePay pode ficar ativa por empresa.")
        self._uma_ativa_por_empresa(ativas)
        rs = super().create_batch(vals)
        if chave:
            credenciais.definir(self.env, rs._records[0]["company_id"], chave)
        return rs

    def write(self, vals):
        self._administrador()
        vals = dict(vals)
        chave = vals.pop("chave_api", None) or None
        if chave:
            if len(self._records) != 1:
                raise ValueError("Informe a chave da API para uma conta por vez.")
            credenciais.conferir_cifra(chave)
        if vals.get("ativo"):
            ids = [r["id"] for r in self._records]
            if len(ids) > 1:
                raise ValueError("Só uma conta InfinitePay pode ficar ativa por empresa: ative uma por vez.")
            empresas = [vals["company_id"]] if vals.get("company_id") else [
                r[0] for r in self.env.conn.execute("SELECT company_id FROM infinitepay_config WHERE id = ANY(%s)",
                                                    ([str(i) for i in ids],)).fetchall()]
            self._uma_ativa_por_empresa(empresas, excluir=ids)
        if vals:
            super().write(vals)
        if chave:
            company_id = self.env.conn.execute("SELECT company_id FROM infinitepay_config WHERE id=%s",
                                               (self._records[0]["id"],)).fetchone()[0]
            credenciais.definir(self.env, company_id, chave)
        return self


class Cobranca(Model):
    _name = "infinitepay.cobranca"
    _description = "Cobrança InfinitePay"
    _company_scoped = True
    _rec_name = "referencia"
    _order = "criado_em desc"
    company_id = fields.Many2one("core.company", "Empresa", required=True)
    referencia = fields.Char("Referência", readonly=True)
    linha_id = fields.Many2one("fin.movimento_linha", "Título", check_company=True, readonly=True)
    valor_centavos = fields.Integer("Valor em centavos", readonly=True)
    estado = fields.Char("Situação", readonly=True)
    url = fields.Char("Link de pagamento", readonly=True)
    expira_em = fields.Datetime("Expiração", readonly=True)
    criado_em = fields.Datetime("Criada em", readonly=True)
    pagamento_id = fields.Many2one("fin.movimento", "Baixa financeira", check_company=True, readonly=True)
    detalhe = fields.Text("Conferência financeira", readonly=True)

    def create_batch(self, vals):
        raise AccessError('Cobranças só podem ser criadas pelo fluxo InfinitePay.')

    def write(self, vals):
        raise AccessError('O histórico de cobranças não pode ser alterado manualmente.')

    def unlink(self):
        raise AccessError('O histórico de cobranças não pode ser excluído.')

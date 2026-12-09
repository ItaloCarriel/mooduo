"""Configuração por empresa e histórico local (sem sincronizar credenciais)."""
from mooduo.orm import AccessError, Model, fields


class Config(Model):
    _name = "infinitepay.config"
    _description = "Conta InfinitePay"
    _company_scoped = True
    _rec_name = "nome"
    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    handle = fields.Char("InfiniteTag sem $", required=True)
    segredo_ref = fields.Char("Variável de ambiente da API Key", required=True)
    diario_id = fields.Many2one("fin.diario", "Diário do recebível InfinitePay", required=True, check_company=True)
    url_publica = fields.Char("URL pública HTTPS do Mooduo", required=True)
    ativo = fields.Boolean("Ativo", default=True)

    def _administrador(self):
        if self.env.user_id and not self.env.conn.execute(
                'SELECT 1 FROM core_user WHERE id=%s AND is_admin AND ativo', (self.env.user_id,)).fetchone():
            raise AccessError('Somente administradores podem configurar a conta InfinitePay.')

    def create_batch(self, vals):
        self._administrador()
        return super().create_batch(vals)

    def write(self, vals):
        self._administrador()
        return super().write(vals)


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

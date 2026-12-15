"""Composição e enfileiramento explícito do e-mail, sem gerar outro checkout."""
from decimal import Decimal

from mooduo.addons.mooduo_email import servico as mail
from mooduo.addons.mooduo_email import transporte as smtp

from . import servico as S
from .cliente import InfinitePayErro, checkout_url

ORIGEM = 'infinitepay.cobranca'


def _email_ja_registrado(env, rid):
    return env.conn.execute(
        'SELECT estado FROM email_mensagem WHERE company_id=%s AND origem_modelo=%s AND origem_id=%s LIMIT 1',
        (env.company_id, ORIGEM, rid)).fetchone()


def preparar(env, c, *, formula_brl, instalado):
    if not instalado:
        return {'aviso': 'Ative o módulo de e-mail do Mooduo para enviar a cobrança.'}
    anterior = _email_ja_registrado(env, c['id'])
    if anterior:
        estados = {'fila': 'Na fila', 'enviando': 'Enviando', 'enviado': 'Enviado', 'erro': 'Erro',
                   'cancelado': 'Cancelado', 'rascunho': 'Rascunho'}
        return {'status': estados.get(anterior[0], 'Registrado')}
    if not c.get('link'):
        return {}
    cliente = env['core.parceiro'].browse([c['parceiro_id']]) if c['parceiro_id'] else None
    destino = (cliente.email or '').strip() if cliente else ''
    if not smtp.email_valido(destino) or len(destino) > 254:
        return {'aviso': 'Cadastre um único e-mail válido no cliente da fatura.'}
    if not smtp.envio_real():
        return {'aviso': 'O e-mail do Mooduo ainda está em modo de teste. Nenhum e-mail será enviado.'}
    if not mail.servidor_ativo(env):
        return {'aviso': 'Configure um servidor SMTP ativo para a empresa desta fatura.'}
    fatura = ' '.join((c['nome'] or 'Venda').split())[:120]
    assunto = f'Link de pagamento da fatura {fatura}'
    parcela = f" (parcela {c['numero']})" if c['numero'] else ''
    valor = formula_brl(Decimal(c['valor_centavos']) / 100)
    texto = (f'Olá!\n\nSegue o link da InfinitePay para pagar a fatura {fatura}{parcela}, '
             f'no valor de {valor}:\n\n{c["link"]}\n\n'
             'Se você já pagou esta fatura, desconsidere esta mensagem.')
    return {'destino': destino, 'assunto': assunto, 'texto': texto}


def enfileirar(env, rid, destino_confirmado, *, formula_brl, instalado):
    cob = S._one(env, 'SELECT id,linha_id,url,estado,valor_centavos, expira_em>now() AS vigente '
                 'FROM infinitepay_cobranca WHERE company_id=%s AND id=%s FOR UPDATE', (env.company_id, rid))
    if not cob:
        raise InfinitePayErro('Cobrança não encontrada na empresa ativa.')
    if not instalado:
        raise InfinitePayErro('Ative o módulo de e-mail do Mooduo.')
    if _email_ja_registrado(env, rid):
        return False
    link = checkout_url(cob['url'])
    if cob['estado'] != 'aberta' or not cob['vigente'] or not link:
        raise InfinitePayErro('Só é possível enviar um link válido de uma cobrança em aberto.')
    env.conn.execute('SELECT id FROM fin_movimento_linha WHERE id=%s AND company_id=%s FOR UPDATE',
                     (cob['linha_id'], env.company_id))
    linha, mov = S.titulo(env, cob['linha_id'])
    if S.residual_da_linha(env, linha, mov) * 100 != cob['valor_centavos']:
        raise InfinitePayErro('O saldo da parcela mudou. O e-mail não foi colocado na fila.')
    parcela = env['fin.parcela'].browse([linha.parcela_id])
    r = preparar(env, {**cob, 'link': link, 'parceiro_id': mov.parceiro_id, 'nome': mov.nome,
                       'numero': parcela.numero if parcela else None}, formula_brl=formula_brl, instalado=True)
    if r.get('aviso'):
        raise InfinitePayErro(r['aviso'])
    if not r.get('destino') or r['destino'] != destino_confirmado:
        raise InfinitePayErro('O e-mail do cliente mudou. Revise o endereço antes de confirmar.')
    try:
        if mail.config_envio(env).get('origem') != 'empresa':
            raise InfinitePayErro('Configure um servidor SMTP ativo para a empresa desta fatura.')
        mail.enviar_email(env, r['destino'], assunto=r['assunto'], texto=r['texto'],
                          categoria='cobranca', marketing=False, origem=(ORIGEM, rid))
    except (smtp.TransporteErro, mail.EmailErro) as exc:
        raise InfinitePayErro('Não foi possível colocar o e-mail na fila. Confira a configuração de envio.') from exc
    return True

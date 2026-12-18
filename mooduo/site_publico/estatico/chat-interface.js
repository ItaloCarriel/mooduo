(() => {
    const launch = document.querySelector('.sc-launch'), panel = document.querySelector('.sc-panel');
    if (!launch || !panel) return;
    const form = panel.querySelector('form'), input = form.querySelector('input'), log = panel.querySelector('.sc-log');
    const send = form.querySelector('button'), aviso = panel.querySelector('[data-chat-aviso]');
    let timer, busy = false, ready = false, pending, signature = '', generation = 0;
    function render(itens) {
        const next = itens.map(i => i.id).join(',');
        if (next === signature) return;
        const frag = document.createDocumentFragment();
        for (const item of itens) {
            const p = document.createElement('p');
            p.className = 'sc-bubble' + (item.lado === 'visitante' ? ' sc-user' : '');
            p.textContent = item.corpo;
            frag.appendChild(p);
        }
        log.replaceChildren(frag);
        signature = next;
        log.scrollTop = log.scrollHeight;
    }
    async function atualizar() {
        const atual = generation;
        try {
            const r = await fetch('/atendimento/conversa', {cache: 'no-store'});
            if (!r.ok) throw Error();
            const dados = await r.json();
            if (atual !== generation) return;
            if (!busy) render(dados.itens);
            if (!ready) aviso.textContent = '';
            ready = true;
            send.disabled = busy;
        } catch (_) {
            if (atual === generation && !busy) aviso.textContent = 'Sem conexão com o atendimento. Tentando novamente…';
        } finally {
            if (atual === generation && !panel.hidden) timer = setTimeout(atualizar, 4000);
        }
    }
    function toggle(open) {
        ++generation;
        panel.hidden = !open;
        launch.setAttribute('aria-expanded', String(open));
        clearTimeout(timer);
        (open ? input : launch).focus();
        if (open) atualizar();
    }
    launch.addEventListener('click', () => toggle(panel.hidden));
    panel.querySelector('.sc-close').addEventListener('click', () => toggle(false));
    panel.addEventListener('keydown', e => { if (e.key === 'Escape') toggle(false); });
    form.addEventListener('submit', async e => {
        e.preventDefault();
        const mensagem = input.value.trim();
        if (!mensagem || busy || !ready) return;
        if (!pending || pending.mensagem !== mensagem) pending = {mensagem, chave: crypto.randomUUID()};
        busy = true;
        send.disabled = true;
        aviso.textContent = 'Enviando…';
        try {
            const r = await fetch('/atendimento/conversa', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(pending)
            });
            const dados = await r.json();
            if (!r.ok) throw Error(dados.erro || 'Não foi possível enviar.');
            render(dados.itens);
            if (input.value.trim() === mensagem) input.value = '';
            pending = null;
            aviso.textContent = 'Mensagem enviada.';
        } catch (erro) {
            aviso.textContent = erro instanceof TypeError ? 'Sem conexão. Tente enviar novamente.' : erro.message;
        } finally {
            busy = false;
            send.disabled = false;
            if (!panel.hidden && (document.activeElement === send || document.activeElement === document.body)) input.focus();
        }
    });
    send.disabled = true;
})();

(() => {
    const caixa = document.querySelector('[data-site-caixa]'), fio = document.querySelector('[data-site-fio]');
    if (!caixa) return;
    if (fio) fio.parentElement.scrollTop = fio.parentElement.scrollHeight;
    function el(tag, classe, texto) {
        const item = document.createElement(tag); item.className = classe;
        if (texto) item.textContent = texto;
        return item;
    }
    let ultima;
    async function tick() {
        if (!caixa.isConnected) return;
        try {
            if (!document.hidden) {
                if (fio) {
                    const t = await fetch(fio.dataset.siteFio);
                    if (t.ok) {
                        const {itens} = await t.json();
                        if (itens.map(m => String(m.id)).join(',') !== Array.from(fio.children).map(x => x.dataset.siteId).join(',')) {
                            const frag = document.createDocumentFragment();
                            for (const m of itens) {
                                const li = el('li', 'ch-msg ' + (m.lado === 'equipe' ? 'ch-meu' : 'ch-outro'));
                                li.dataset.siteId = m.id;
                                const balao = el('div', 'ch-balao');
                                balao.append(el('div', 'cv-corpo', m.corpo));
                                li.append(balao); frag.append(li);
                            }
                            const rolagem = fio.parentElement;
                            const perto = rolagem.scrollHeight - rolagem.scrollTop - rolagem.clientHeight < 90;
                            fio.replaceChildren(frag);
                            if (perto) rolagem.scrollTop = rolagem.scrollHeight;
                        }
                    }
                }
                const r = await fetch('/chat/site/caixa?' + new URLSearchParams({q: caixa.dataset.busca}));
                if (!r.ok) return;
                const {conversas} = await r.json(), nova = JSON.stringify(conversas);
                if (ultima === nova || caixa.contains(document.activeElement)) return;
                const frag = document.createDocumentFragment();
                for (const c of conversas) {
                    const li = el('li', ''), a = el('a', 'ch-conversa');
                    a.href = '/chat/site/' + encodeURIComponent(c.id);
                    if (a.pathname === window.location.pathname) a.setAttribute('aria-current', 'page');
                    const avatar = el('span', 'ch-avatar', 'S');
                    avatar.setAttribute('aria-hidden', 'true');
                    const corpo = el('span', 'ch-conversa-corpo'), topo = el('span', 'ch-conversa-topo');
                    topo.append(el('span', 'ch-nome', c.nome), el('span', 'o-badge o-badge-info', 'Site'));
                    const baixo = el('span', 'ch-conversa-baixo');
                    baixo.append(el('span', 'ch-previa', c.previa));
                    if (c.nao_lidas) {
                        const badge = el('span', 'ch-nao-lidas', String(c.nao_lidas));
                        badge.setAttribute('aria-label', c.nao_lidas + ' mensagens não lidas');
                        baixo.append(badge);
                    }
                    corpo.append(topo, baixo); a.append(avatar, corpo); li.append(a); frag.append(li);
                }
                if (!conversas.length) frag.append(el('li', 'ch-vazio', 'Nenhuma conversa do site.'));
                caixa.replaceChildren(frag); ultima = nova;
            }
        } catch (_) {
            // A lista permanece disponível; atualiza novamente no próximo ciclo.
        } finally {
            if (caixa.isConnected) setTimeout(tick, 5000);
        }
    }
    setTimeout(tick, 1500);
})();

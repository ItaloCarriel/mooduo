/* Console Mooduo: gaveta (celular), troca de Visão sem recarregar e "Tentar de novo". Sem dependências. */
(function () {
  var b = document.body, bt = document.querySelector('.cd-menu-bt'), veu = document.querySelector('.cd-veu'), lat = document.getElementById('cd-lateral');
  function foco() { return lat ? [].slice.call(lat.querySelectorAll('a[href],button')) : []; }
  function abrir(sim) {
    b.classList.toggle('gaveta-aberta', sim);
    if (bt) bt.setAttribute('aria-expanded', sim ? 'true' : 'false');
    if (sim) { var f = foco(); if (f.length) f[0].focus(); } else if (bt) bt.focus();
  }
  if (bt) bt.addEventListener('click', function () { abrir(!b.classList.contains('gaveta-aberta')); });
  if (veu) veu.addEventListener('click', function () { abrir(false); });
  document.addEventListener('keydown', function (e) {
    if (!b.classList.contains('gaveta-aberta')) return;
    if (e.key === 'Escape') { abrir(false); return; }
    if (e.key === 'Tab') {
      var f = foco(); if (!f.length) return;
      var a = f[0], z = f[f.length - 1];
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); }
      else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
    }
  });
  function buscar(url, ok) {
    fetch(url, { credentials: 'same-origin' }).then(function (r) { if (!r.ok) throw 0; return r.text(); }).then(ok).catch(function () { location.href = url.replace(/[?&]parcial=1/, ''); });
  }
  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target.closest('[data-tentar]');
    if (t) {
      e.preventDefault();
      var sec = t.closest('section'), q = location.search || '?';
      buscar('/parte/' + t.getAttribute('data-tentar') + q, function (h) { var d = document.createElement('div'); d.innerHTML = h; sec.replaceWith(d.firstElementChild); });
      return;
    }
    var s = e.target.closest && e.target.closest('.cd-seg a');
    if (s && s.getAttribute('href') && s.getAttribute('href')[0] === '?') {
      e.preventDefault();
      var url = '/' + s.getAttribute('href');
      buscar(url + '&parcial=1', function (h) {
        var d = document.createElement('div'); d.innerHTML = h;
        document.getElementById('cd-conteudo').replaceWith(d.firstElementChild);
        history.pushState(null, '', url);
      });
    }
  });
  window.addEventListener('popstate', function () { location.reload(); });
})();

/* Telas da lateral: navegação parcial (a[data-nav]), linhas clicáveis (data-href) e volta do navegador.
   A troca usa div#cd-area (painel de controle + conteúdo); atualiza o título da barra e o item ativo da lateral. */
(function () {
  function trocar(url, empurrar) {
    var sep = url.indexOf('?') >= 0 ? '&' : '?';
    fetch(url + sep + 'parcial=1', { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok || r.redirected) throw 0;
      return r.text();
    }).then(function (h) {
      var d = document.createElement('div'); d.innerHTML = h;
      var novo = d.querySelector('#cd-area'), atual = document.getElementById('cd-area');
      if (!novo || !atual) { location.href = url; return; }
      atual.replaceWith(novo);
      var t = novo.getAttribute('data-titulo'), a = novo.getAttribute('data-area');
      var h1 = document.querySelector('.cd-barra h1'); if (h1 && t) h1.textContent = t;
      if (t) document.title = t + ' · Mooduo Cloud';
      [].forEach.call(document.querySelectorAll('#cd-lateral a'), function (l) {
        var href = l.getAttribute('href'), chave = href === '/' ? 'painel' : (href || '').replace(/^\//, '');
        if (href && href[0] === '#' ) return;
        if (chave === a) l.setAttribute('aria-current', 'page'); else l.removeAttribute('aria-current');
      });
      if (empurrar) history.pushState({ cd: 1 }, '', url);
      document.body.classList.remove('gaveta-aberta');
      window.scrollTo(0, 0);
    }).catch(function () { location.href = url; });
  }
  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var l = e.target.closest && e.target.closest('[data-href]');
    if (l && !(e.target.closest('a,button,form,input'))) { location.href = l.getAttribute('data-href'); return; }
    var a = e.target.closest && e.target.closest('a[data-nav]');
    if (!a) return;
    var href = a.getAttribute('href');
    if (!href || href[0] === '#' || a.target === '_blank') return;
    e.preventDefault();
    trocar(href, true);
  });
  window.addEventListener('popstate', function () { location.reload(); });
})();

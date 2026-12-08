/* Cliente do restaurante: tema (sistema/claro/escuro), acessibilidade e tela de descanso com promoções.
 * As preferências ficam no navegador do cliente (localStorage). Se o navegador bloquear, vale o padrão.
 */
(function () {
  'use strict';
  var CHAVE = 'mooduo.cliente.aparencia';
  var PADRAO = { tema: 'sistema', texto_grande: false, contraste_alto: false, movimento_reduzido: false };
  var corpo = document.body;
  var main = document.getElementById('cl-raiz');
  var dialogo = document.getElementById('cl-aparencia');
  var abrir = document.getElementById('cl-abrir-aparencia');
  var descanso = document.getElementById('cl-descanso');
  var okDescanso = document.getElementById('cl-descanso-ok');
  if (!corpo.classList.contains('cl-pagina') || !main) return;

  function ler() {
    try {
      return Object.assign({}, PADRAO, JSON.parse(localStorage.getItem(CHAVE) || '{}'));
    } catch (e) { return Object.assign({}, PADRAO); }
  }
  function salvar(pref) {
    try { localStorage.setItem(CHAVE, JSON.stringify(pref)); } catch (e) { /* sem armazenamento: só nesta página */ }
  }
  function aplicar(pref) {
    corpo.setAttribute('data-tema', ['claro', 'escuro', 'sistema'].indexOf(pref.tema) >= 0 ? pref.tema : 'sistema');
    corpo.toggleAttribute('data-texto-grande', !!pref.texto_grande);
    corpo.toggleAttribute('data-contraste-alto', !!pref.contraste_alto);
    corpo.toggleAttribute('data-movimento-reduzido', !!pref.movimento_reduzido);
  }

  var pref = ler();
  aplicar(pref);

  // Botão de claro/escuro no topo: alterna a partir do tema que está valendo (inclusive o do celular).
  var botaoTema = document.getElementById('cl-tema');
  function temaEfetivo() {
    if (pref.tema === 'claro' || pref.tema === 'escuro') return pref.tema;
    return window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches ? 'escuro' : 'claro';
  }
  function atualizarBotaoTema() {
    if (!botaoTema) return;
    var escuro = temaEfetivo() === 'escuro';
    botaoTema.setAttribute('data-modo', escuro ? 'escuro' : 'claro');
    botaoTema.setAttribute('aria-label', escuro ? 'Mudar para modo claro' : 'Mudar para modo escuro');
  }
  if (botaoTema) {
    botaoTema.addEventListener('click', function () {
      pref.tema = temaEfetivo() === 'escuro' ? 'claro' : 'escuro';
      salvar(pref);
      aplicar(pref);
      atualizarBotaoTema();
    });
  }
  atualizarBotaoTema();

  function sincronizarDialogo() {
    dialogo.querySelectorAll('input[name=tema]').forEach(function (r) { r.checked = r.value === pref.tema; });
    dialogo.querySelector('input[name=texto_grande]').checked = !!pref.texto_grande;
    dialogo.querySelector('input[name=contraste_alto]').checked = !!pref.contraste_alto;
    dialogo.querySelector('input[name=movimento_reduzido]').checked = !!pref.movimento_reduzido;
  }
  if (abrir && dialogo) {
    abrir.addEventListener('click', function () {
      sincronizarDialogo();
      if (dialogo.showModal) dialogo.showModal(); else dialogo.setAttribute('open', '');
    });
    dialogo.addEventListener('change', function (ev) {
      var alvo = ev.target;
      if (alvo.name === 'tema') pref.tema = alvo.value;
      else if (alvo.type === 'checkbox') pref[alvo.name] = alvo.checked;
      salvar(pref);
      aplicar(pref);
      atualizarBotaoTema();
    });
  }

  // Abas de categoria: o esmaecimento na borda só aparece quando há aba cortada (rolagem possível).
  var abas = document.querySelector('.cl-tabs');
  function marcarRolagem() {
    if (abas) abas.classList.toggle('cl-tabs-rolavel', abas.scrollWidth > abas.clientWidth + 1);
  }
  marcarRolagem();
  window.addEventListener('resize', marcarRolagem);

  // Tela de descanso: sem toque por N segundos, mostra as promoções (ou a logo). Qualquer toque volta ao cardápio.
  var segundos = parseInt(main.getAttribute('data-descanso') || '0', 10);
  if (!descanso || !(segundos > 0)) return;
  var slides = Array.prototype.slice.call(descanso.querySelectorAll('[data-slide]'));
  var atual = 0;
  var relogio = null;
  var girar = null;
  var emDescanso = false;

  function reiniciarRelogio() {
    clearTimeout(relogio);
    relogio = setTimeout(mostrar, segundos * 1000);
  }
  function mostrar() {
    if (dialogo && dialogo.open) { reiniciarRelogio(); return; }
    emDescanso = true;
    descanso.removeAttribute('hidden');
    atual = 0;
    slides.forEach(function (s, i) { if (i === 0) s.removeAttribute('hidden'); else s.setAttribute('hidden', ''); });
    if (slides.length > 1) {
      girar = setInterval(function () {
        slides[atual].setAttribute('hidden', '');
        atual = (atual + 1) % slides.length;
        slides[atual].removeAttribute('hidden');
      }, pref.movimento_reduzido ? 12000 : 7000);
    }
    if (okDescanso) okDescanso.focus();
  }
  function sairDoDescanso() {
    if (!emDescanso) return;
    emDescanso = false;
    clearInterval(girar);
    descanso.setAttribute('hidden', '');
    reiniciarRelogio();
  }
  ['pointerdown', 'keydown', 'touchstart', 'scroll', 'input'].forEach(function (ev) {
    document.addEventListener(ev, function () {
      if (emDescanso) sairDoDescanso(); else reiniciarRelogio();
    }, { passive: true, capture: true });
  });
  descanso.addEventListener('click', sairDoDescanso);
  reiniciarRelogio();
})();

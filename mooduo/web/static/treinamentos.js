/* Edição de lição: apenas controles de apresentação; regras no servidor. */
(function () {
  'use strict';
  function iniciar() {
    document.querySelectorAll('.trein-editor').forEach(function (form) {
      if (form.dataset.treinInicializado) return;
      form.dataset.treinInicializado = '1';
      var tipo = form.querySelector('[name=tipo]');
      var texto = form.querySelector('[name=texto]');
      function mostrar() {
        form.querySelectorAll('[data-trein-tipo]').forEach(function (el) {
          var ativo = el.dataset.treinTipo.split(',').includes(tipo.value);
          el.hidden = !ativo;
          el.querySelectorAll('input,button').forEach(function (controle) { controle.disabled = !ativo; });
        });
      }
      tipo.addEventListener('change', mostrar);
      mostrar();
      form.querySelectorAll('button[data-trein-tag]').forEach(function (bt) {
        bt.addEventListener('click', function () {
          var tag = bt.dataset.treinTag;
          if (!['strong','em','h2','p','ul'].includes(tag)) return;
          var ini = texto.selectionStart, fim = texto.selectionEnd;
          var selecionado = texto.value.substring(ini, fim);
          var antes = '<' + tag + '>', depois = '</' + tag + '>';
          if (tag === 'ul') { antes += '<li>'; depois = '</li>' + depois; }
          texto.setRangeText(antes + selecionado + depois, ini, fim, 'end');
          texto.focus();
          texto.setSelectionRange(ini + antes.length, ini + antes.length + selecionado.length);
          texto.dispatchEvent(new Event('input', {bubbles: true}));
        });
      });
    });
  }
  document.addEventListener('DOMContentLoaded', iniciar);
  document.addEventListener('mooduo:tela', iniciar);
  if (document.readyState !== 'loading') iniciar();
}());

/* Impressão do PDV pela impressora configurada no caixa (PDV › Caixas › Impressoras).
 *
 * MooduoImpressao.imprimir(tipo, id, {manual}) pede ao servidor o texto pronto e a impressora do tipo
 * (/pdv/impressao/<tipo>/<id>) e manda ao programa local de impressão (http://127.0.0.1:9911/imprimir),
 * repetindo pelas cópias. Sem impressora com nome para o tipo, ou com o programa fora do ar, imprime pelo
 * navegador (/pdv/impressao/<tipo>/<id>/pagina, ou a própria tela quando ela já é o cupom).
 * "Imprime sozinho" desligado: na impressão automática nada sai; o botão Imprimir continua imprimindo.
 *
 * Automático: ?imprimir=<tipo>:<id> na URL de qualquer tela que carregue este script; telas que trocam o
 * conteúdo por fetch (caixa) chamam MooduoImpressao.daUrl(urlFinal) depois de trocar.
 */
(function () {
  'use strict';
  var AGENTE = 'http://127.0.0.1:9911';

  function pelaPagina(tipo, id) {
    var f = document.createElement('iframe');
    f.style.position = 'fixed'; f.style.width = '0'; f.style.height = '0'; f.style.border = '0';
    f.src = '/pdv/impressao/' + encodeURIComponent(tipo) + '/' + encodeURIComponent(id) + '/pagina';
    document.body.appendChild(f);
    setTimeout(function () { try { f.remove(); } catch (e) { /* já saiu */ } }, 120000);
  }

  function aviso(msg) {
    try { console.warn('[impressão] ' + msg); } catch (e) { /* sem console */ }
    var el = document.querySelector('[data-impressao-aviso]');
    if (el) { el.textContent = msg; el.hidden = false; }
  }

  function enviar(conf) {
    var vezes = Math.max(1, conf.copias || 1), feitas = 0;
    function uma() {
      return fetch(AGENTE + '/imprimir', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ impressora: conf.impressora, texto: conf.texto })
      }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok || !j.ok) { throw new Error(j.erro || ('programa de impressão respondeu ' + r.status)); }
          feitas += 1;
          return feitas < vezes ? uma() : true;
        });
      });
    }
    return uma();
  }

  /* opcoes.manual: clique em Imprimir (ignora "Imprime sozinho").
   * opcoes.navegador: função que imprime pelo navegador (padrão: página de impressão do servidor). */
  function imprimir(tipo, id, opcoes) {
    opcoes = opcoes || {};
    var navegador = opcoes.navegador || function () { pelaPagina(tipo, id); };
    return fetch('/pdv/impressao/' + encodeURIComponent(tipo) + '/' + encodeURIComponent(id), {
      credentials: 'same-origin', headers: { 'Accept': 'application/json' }
    }).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) { throw new Error(j.erro || r.status); } return j; });
    }).then(function (conf) {
      if (!opcoes.manual && conf.automatico === false) { return 'desligado'; }
      if (!conf.configurada) { navegador(); return 'navegador'; }
      return enviar(conf).then(function () { return 'impressora'; }, function (e) {
        aviso('Não imprimiu em ' + conf.impressora + ' (' + e.message + '). Saiu pelo navegador.');
        navegador(); return 'navegador';
      });
    }).catch(function (e) {
      aviso('Impressão: ' + e.message + '. Saiu pelo navegador.');
      navegador(); return 'navegador';
    });
  }

  /* Imprime o que a URL pede em ?imprimir=<tipo>:<id> e tira o pedido do histórico (recarregar não reimprime). */
  function daUrl(endereco) {
    var u;
    try { u = new URL(endereco || location.href, location.href); } catch (e) { return false; }
    var m = /^([a-z]+):([0-9a-fA-F-]{36})$/.exec(u.searchParams.get('imprimir') || '');
    if (!m) { return false; }
    u.searchParams.delete('imprimir');
    if (u.pathname === location.pathname) {
      try { history.replaceState(null, '', u.pathname + u.search + u.hash); } catch (e) { /* sem history */ }
    }
    imprimir(m[1], m[2]);
    return true;
  }

  function automatico() { daUrl(location.href); }

  window.MooduoImpressao = { imprimir: imprimir, daUrl: daUrl, agente: AGENTE };
  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', automatico); } else { automatico(); }
})();

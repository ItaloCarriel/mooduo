/* PWA do PDV: registra o service worker e mostra Instalar PDV só quando o navegador permite. */
(function () {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/pdv/sw.js', { scope: '/pdv/' }).catch(function () {});
  }

  var promptEvento = null;
  var botao = null;

  function esconder() {
    if (botao) botao.hidden = true;
  }

  function lugar() {
    return document.getElementById('pdv-acoes-pwa')
      || document.querySelector('.pc-subtopo')
      || document.querySelector('.o-cp-right')
      || document.querySelector('.o-control-panel');
  }

  function mostrar() {
    if (window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone) {
      esconder();
      return;
    }
    if (!botao) {
      botao = document.createElement('button');
      botao.type = 'button';
      botao.id = 'pdv-btn-instalar';
      botao.className = 'o-btn o-btn-secondary pc-opcao';
      botao.textContent = 'Instalar PDV';
      botao.addEventListener('click', function () {
        if (!promptEvento) return;
        promptEvento.prompt();
        promptEvento.userChoice.finally(function () {
          promptEvento = null;
          esconder();
        });
      });
      var dest = lugar();
      if (dest) dest.appendChild(botao);
      else document.body.appendChild(botao);
    }
    botao.hidden = false;
  }

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    promptEvento = e;
    mostrar();
  });
  window.addEventListener('appinstalled', function () {
    promptEvento = null;
    esconder();
  });
})();

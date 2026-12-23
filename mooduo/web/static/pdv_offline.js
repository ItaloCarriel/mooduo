/* Caixa de varejo sem conexão (PDV offline).
 *
 * O navegador guarda o catálogo e as vendas feitas sem internet no IndexedDB (banco "mooduo-pdv").
 * Quando a conexão volta, as vendas pendentes são enviadas ao servidor, em lote. Cada venda tem um uuid
 * gerado aqui: o servidor não grava a mesma venda duas vezes.
 *
 * O que funciona offline: buscar produto no catálogo, vender (dinheiro, Pix, cartão e outros), e enviar depois.
 * O que pede conexão: abrir e fechar o caixa, crediário, cancelamento, sangria e suprimento.
 */
(function () {
  'use strict';

  var raiz = document.querySelector('[data-pdv-caixa]');
  if (!raiz || !('indexedDB' in window)) return;

  var CAIXA = {
    id: raiz.dataset.caixaId,
    codigo: raiz.dataset.caixaCodigo || 'CX',
    sessao: raiz.dataset.sessaoId,
    usuario: raiz.dataset.usuarioId || null,
    empresa: raiz.dataset.empresaId || ''
  };
  var FORMAS = [];
  try { FORMAS = JSON.parse(raiz.dataset.formas || '[]'); } catch (e) { FORMAS = []; }

  var BANCO = 'mooduo-pdv';
  var db = null;
  var rascunho = { itens: [], pagamentos: [] };
  var enviando = false;
  // Quando o caixa ficou sem conexão nesta queda. Vai no envio (offline_desde) só como registro da queda: o servidor
  // NÃO usa esse campo como dhCont, porque a venda sincronizada depois é venda recuperada e sai NFC-e normal
  // (tpEmis 1) com a hora da emissão. O dhCont só existiria numa contingência feita no próprio caixa (.exe futuro).
  var offlineDesde = null;

  /* ------------------------------------------------------------ IndexedDB */
  function abrir() {
    return new Promise(function (ok, falha) {
      if (db) return ok(db);
      var req = indexedDB.open(BANCO, 1);
      req.onupgradeneeded = function () {
        var base = req.result;
        if (!base.objectStoreNames.contains('catalogo')) base.createObjectStore('catalogo', { keyPath: 'id' });
        if (!base.objectStoreNames.contains('vendas')) base.createObjectStore('vendas', { keyPath: 'uuid' });
        if (!base.objectStoreNames.contains('meta')) base.createObjectStore('meta', { keyPath: 'chave' });
      };
      req.onsuccess = function () { db = req.result; ok(db); };
      req.onerror = function () { falha(req.error); };
    });
  }

  function operar(loja, modo, fn) {
    return abrir().then(function (base) {
      return new Promise(function (ok, falha) {
        var tx = base.transaction(loja, modo);
        var resultado;
        var pedido = fn(tx.objectStore(loja));
        if (pedido) pedido.onsuccess = function () { resultado = pedido.result; };
        tx.oncomplete = function () { ok(resultado); };
        tx.onerror = function () { falha(tx.error); };
        tx.onabort = function () { falha(tx.error); };
      });
    });
  }

  function todos(loja) { return operar(loja, 'readonly', function (s) { return s.getAll(); }); }

  /* ------------------------------------------------------------ catálogo */
  function atualizarCatalogo() {
    if (!navigator.onLine) return Promise.resolve(0);
    var pagina = 500;
    function buscar(offset, total) {
      return fetch('/api/pdv/produtos?limit=' + pagina + '&offset=' + offset, { credentials: 'same-origin' })
        .then(function (r) { if (!r.ok) throw new Error('catálogo'); return r.json(); })
        .then(function (dados) {
          var produtos = dados.produtos || [];
          return operar('catalogo', 'readwrite', function (s) {
            produtos.forEach(function (p) {
              s.put({ id: p.id, codigo: p.codigo, codigo_barras: p.codigo_barras || '', nome: p.nome,
                      unidade: p.unidade || 'un', preco: p.precos.varejo || '0', ativo: p.ativo });
            });
          }).then(function () {
            var proximo = offset + produtos.length;
            if (produtos.length === 0 || proximo >= dados.total) return dados.total;
            return buscar(proximo, dados.total);
          });
        });
    }
    return buscar(0, 0).catch(function () { return 0; });
  }

  function buscarLocal(texto) {
    var t = (texto || '').trim().toLowerCase();
    if (!t) return Promise.resolve([]);
    return todos('catalogo').then(function (lista) {
      return lista.filter(function (p) {
        return p.ativo && (p.nome.toLowerCase().indexOf(t) >= 0 || p.codigo.toLowerCase() === t ||
                           (p.codigo_barras && p.codigo_barras === t));
      }).slice(0, 20);
    });
  }

  /* ------------------------------------------------------------ dinheiro */
  function centavos(v) { return Math.round(parseFloat(String(v).replace(',', '.')) * 100) || 0; }
  function reais(c) { return (c / 100).toFixed(2).replace('.', ','); }
  function moeda(c) { return 'R$ ' + reais(c); }

  function totalCentavos() {
    return rascunho.itens.reduce(function (s, i) { return s + i.subtotal; }, 0);
  }

  /* ------------------------------------------------------------ venda local */
  // Código curto deste navegador: evita dois números locais iguais quando o mesmo caixa vende em dois computadores.
  function codigoDispositivo() {
    var k = 'mooduo-pdv-dispositivo', c = null;
    try { c = localStorage.getItem(k); } catch (e) { c = null; }
    if (!c) {
      c = Math.random().toString(36).slice(2, 6).toUpperCase();
      try { localStorage.setItem(k, c); } catch (e) { /* sem localStorage: o código fica só nesta sessão */ }
    }
    return c;
  }

  function proximoNumero() {
    return abrir().then(function (base) {
      return new Promise(function (ok, falha) {
        var tx = base.transaction('meta', 'readwrite');
        var loja = tx.objectStore('meta');
        var leitura = loja.get('seq-' + CAIXA.id);
        var n = 0;
        leitura.onsuccess = function () {
          n = ((leitura.result && leitura.result.valor) || 0) + 1;
          loja.put({ chave: 'seq-' + CAIXA.id, valor: n });
        };
        tx.oncomplete = function () { ok(n); };
        tx.onerror = function () { falha(tx.error); };
      });
    });
  }

  function salvarVenda(venda) {
    return operar('vendas', 'readwrite', function (s) { return s.put(venda); });
  }

  function gerarUuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
      var r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });
  }

  function finalizar(pagamentos) {
    var total = totalCentavos();
    var pago = pagamentos.reduce(function (s, p) { return s + p.valor; }, 0);
    if (!rascunho.itens.length) return Promise.reject(new Error('A venda está sem itens.'));
    var invalido = rascunho.itens.find(function (i) { return i.subtotal <= 0; });
    if (invalido) return Promise.reject(new Error('Item ' + invalido.nome + ' sem valor positivo. Confira antes de cobrar.'));
    if (pago !== total) {
      return Promise.reject(new Error(pago < total ? 'Faltam ' + moeda(total - pago) + ' para fechar a venda.'
                                                   : 'Os pagamentos passaram ' + moeda(pago - total) + ' do total.'));
    }
    return proximoNumero().then(function (seq) {
      var numero = 'OFF/' + CAIXA.codigo + '-' + codigoDispositivo() + '/' + String(seq).padStart(5, '0');
      var venda = {
        uuid: gerarUuid(), numero_local: numero, estado: 'pendente', erro: null, numero_servidor: null,
        caixa_id: CAIXA.id, sessao_id: CAIXA.sessao, usuario_id: CAIXA.usuario,
        criado_em: new Date().toISOString(), offline_desde: offlineDesde, total: total,
        itens: rascunho.itens.map(function (i) { return { produto_id: i.id, quantidade: i.quantidade, descricao: i.nome, preco_unitario: (i.preco / 100).toFixed(2), subtotal: i.subtotal }; }),
        pagamentos: pagamentos.map(function (p) { return { forma_id: p.forma_id, forma: p.forma, valor: (p.valor / 100).toFixed(2), valor_recebido: (p.recebido / 100).toFixed(2), troco: p.recebido - p.valor }; })
      };
      return salvarVenda(venda).then(function () { return venda; });
    });
  }

  /* ------------------------------------------------------------ envio */
  function pendentes() {
    return todos('vendas').then(function (lista) {
      return lista.filter(function (v) { return v.estado === 'pendente'; });
    });
  }

  function sincronizar() {
    if (enviando || !navigator.onLine) return Promise.resolve({ enviadas: 0 });
    enviando = true;
    return pendentes().then(function (lista) {
      if (!lista.length) { enviando = false; return { enviadas: 0 }; }
      var lote = lista.slice(0, 20).map(function (v) {
        return { uuid: v.uuid, caixa_id: v.caixa_id, sessao_id: v.sessao_id, usuario_id: v.usuario_id,
                 criado_em: v.criado_em, offline_desde: v.offline_desde || null,
                 itens: v.itens.map(function (i) { return { produto_id: i.produto_id, quantidade: i.quantidade, preco_unitario: i.preco_unitario }; }),
                 pagamentos: v.pagamentos.map(function (p) { return { forma_id: p.forma_id, valor: p.valor, valor_recebido: p.valor_recebido }; }) };
      });
      return fetch('/pdv/api/sincronizar', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        // relogio_caixa: o servidor confere o relógio deste computador (> 5 min de diferença: a NFC-e não sai sozinha)
        body: JSON.stringify({ vendas: lote, relogio_caixa: new Date().toISOString() })
      }).then(function (r) {
        if (!r.ok) throw new Error('servidor');
        return r.json();
      }).then(function (dados) {
        var feitas = 0;
        return Promise.all((dados.resultados || []).map(function (res) {
          return todos('vendas').then(function (todas) {
            var v = todas.filter(function (x) { return x.uuid === res.uuid; })[0];
            if (!v) return;
            if (res.ok) {
              v.estado = 'enviada'; v.numero_servidor = res.numero; v.erro = null; feitas++;
              // A venda entrou, mas a NFC-e não saiu sozinha: o motivo fica visível aqui e no cupom da venda.
              v.aviso_fiscal = (res.nfce && res.nfce.ok === false) ? res.nfce.mensagem : null;
            }
            else if (res.tentar_depois) { v.erro = res.erro; }
            else { v.estado = 'erro'; v.erro = res.erro; }
            return salvarVenda(v);
          });
        })).then(function () {
          enviando = false;
          return pendentes().then(function (resto) {
            if (!resto.length) offlineDesde = null;      // fila do caixa vazia: a próxima queda começa outro registro
            return { enviadas: feitas };
          });
        });
      });
    }).catch(function () {
      enviando = false;
      if (!navigator.onLine) mostrarOffline();   // falha de rede: o caixa passa para o modo offline
      return { enviadas: 0, falhou: true };
    });
  }

  /* ------------------------------------------------------------ tela offline */
  var tela = null;

  function montarTela() {
    if (tela) return tela;
    tela = document.createElement('section');
    tela.id = 'pdv-off';
    tela.className = 'pdv-off';
    tela.setAttribute('aria-label', 'Caixa sem conexão');
    tela.innerHTML = [
      '<header class="pdv-off-cab">',
      '  <b>Caixa ' + CAIXA.codigo + ' · sem conexão</b>',
      '  <span id="pdv-off-estado" class="pdv-off-estado"></span>',
      '  <button type="button" class="o-btn o-btn-secondary" id="pdv-off-sincronizar">Enviar pendentes</button>',
      '  <button type="button" class="o-btn o-btn-secondary" id="pdv-off-sair">Voltar ao caixa online</button>',
      '</header>',
      '<div class="pdv-off-corpo">',
      '  <div class="pdv-off-busca">',
      '    <input id="pdv-off-q" type="search" placeholder="Nome, código ou código de barras" autocomplete="off" autofocus>',
      '    <div id="pdv-off-achados" class="pdv-off-achados"></div>',
      '  </div>',
      '  <div class="pdv-off-venda">',
      '    <table class="o-list"><thead><tr><th>Produto</th><th>Qtd</th><th>Preço</th><th>Subtotal</th><th></th></tr></thead>',
      '    <tbody id="pdv-off-itens"></tbody></table>',
      '    <div class="pdv-off-total"><span>Total</span><span id="pdv-off-total"></span></div>',
      '    <div class="pdv-off-pagamento">',
      '      <select id="pdv-off-forma" aria-label="Forma de pagamento"></select>',
      '      <input id="pdv-off-valor" inputmode="decimal" placeholder="Valor" aria-label="Valor do pagamento">',
      '      <input id="pdv-off-recebido" inputmode="decimal" placeholder="Recebido (dinheiro)" aria-label="Valor recebido">',
      '      <button type="button" class="o-btn o-btn-secondary" id="pdv-off-add">Adicionar pagamento</button>',
      '    </div>',
      '    <ul id="pdv-off-pagos" class="pdv-off-pagos"></ul>',
      '    <p id="pdv-off-aviso" class="pdv-off-aviso" role="status"></p>',
      '    <div class="pdv-off-acoes">',
      '      <button type="button" class="o-btn o-btn-secondary" id="pdv-off-limpar">Limpar venda</button>',
      '      <button type="button" class="o-btn o-btn-primary o-btn-lg" id="pdv-off-finalizar">Finalizar venda</button>',
      '    </div>',
      '  </div>',
      '</div>'
    ].join('');
    document.body.appendChild(tela);
    var formas = document.getElementById('pdv-off-forma');
    FORMAS.filter(function (f) { return f.tipo !== 'crediario'; }).forEach(function (f) {
      var op = document.createElement('option');
      op.value = f.id; op.textContent = f.nome; op.dataset.tipo = f.tipo;
      formas.appendChild(op);
    });
    document.getElementById('pdv-off-q').addEventListener('input', function (e) {
      buscarLocal(e.target.value).then(mostrarAchados);
    });
    document.getElementById('pdv-off-add').addEventListener('click', adicionarPagamento);
    document.getElementById('pdv-off-finalizar').addEventListener('click', confirmarVenda);
    document.getElementById('pdv-off-limpar').addEventListener('click', function () {
      if (window.confirm('Limpar a venda? Os itens e pagamentos somem.')) { rascunho = { itens: [], pagamentos: [] }; desenhar(); }
    });
    document.getElementById('pdv-off-sincronizar').addEventListener('click', function () {
      if (!navigator.onLine) { aviso('Sem conexão. As vendas continuam guardadas no navegador.'); return; }
      sincronizar().then(function (r) { aviso(r.enviadas ? r.enviadas + (r.enviadas === 1 ? ' venda enviada.' : ' vendas enviadas.') : 'Nenhuma venda pendente foi enviada.'); estado(); });
    });
    document.getElementById('pdv-off-sair').addEventListener('click', function () {
      if (!navigator.onLine) { aviso('A conexão ainda não voltou.'); return; }
      sair();
    });
    desenhar();
    return tela;
  }

  function aviso(texto) { document.getElementById('pdv-off-aviso').textContent = texto || ''; }

  function mostrarAchados(lista) {
    var box = document.getElementById('pdv-off-achados');
    box.innerHTML = '';
    lista.forEach(function (p) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'pdv-off-achado';
      b.textContent = p.nome + ' · ' + moeda(centavos(p.preco)) + ' / ' + p.unidade;
      b.addEventListener('click', function () { adicionarItem(p); });
      box.appendChild(b);
    });
  }

  function adicionarItem(p) {
    var pesado = ['kg', 'g', 'ton'].indexOf(p.unidade) >= 0;
    var qtd = 1;
    if (pesado) {
      var txt = window.prompt('Peso em ' + p.unidade + ' (até 3 casas):', '1');
      if (txt === null) return;
      qtd = parseFloat(String(txt).replace(',', '.'));
      if (!(qtd > 0)) { aviso('Peso inválido.'); return; }
      qtd = Math.round(qtd * 1000) / 1000;
    }
    var preco = centavos(p.preco);
    if (Math.round(qtd * preco) <= 0) { aviso('Produto ' + p.nome + ' sem valor positivo. Confira o cadastro antes de cobrar.'); return; }
    var existente = rascunho.itens.filter(function (i) { return i.id === p.id && !pesado; })[0];
    if (existente) { existente.quantidade += 1; existente.subtotal = Math.round(existente.quantidade * existente.preco); }
    else {
      rascunho.itens.push({ id: p.id, nome: p.nome, uom: p.unidade, quantidade: qtd, preco: preco,
                            subtotal: Math.round(qtd * preco) });
    }
    aviso('');
    desenhar();
  }

  function adicionarPagamento() {
    var invalido = rascunho.itens.find(function (i) { return i.subtotal <= 0; });
    if (invalido) { aviso('Item ' + invalido.nome + ' sem valor positivo. Confira antes de cobrar.'); return; }
    var forma = document.getElementById('pdv-off-forma');
    var tipo = forma.options[forma.selectedIndex] ? forma.options[forma.selectedIndex].dataset.tipo : '';
    var valor = centavos(document.getElementById('pdv-off-valor').value);
    var recebido = centavos(document.getElementById('pdv-off-recebido').value) || valor;
    if (!forma.value) { aviso('Escolha a forma de pagamento.'); return; }
    if (valor <= 0) { aviso('Informe o valor do pagamento.'); return; }
    if (recebido < valor) { aviso('O valor recebido não pode ser menor que o pagamento.'); return; }
    if (tipo !== 'dinheiro' && recebido > valor) { aviso('Troco só existe no pagamento em dinheiro.'); return; }
    rascunho.pagamentos.push({ forma_id: forma.value, forma: forma.options[forma.selectedIndex].textContent,
                               valor: valor, recebido: recebido });
    document.getElementById('pdv-off-valor').value = '';
    document.getElementById('pdv-off-recebido').value = '';
    aviso('');
    desenhar();
  }

  function confirmarVenda() {
    var pago = rascunho.pagamentos.reduce(function (s, p) { return s + p.valor; }, 0);
    var falta = totalCentavos() - pago;
    if (!rascunho.itens.length) { aviso('Adicione produtos antes de finalizar.'); return; }
    if (falta !== 0 && !rascunho.pagamentos.length) { aviso('Informe o pagamento.'); return; }
    finalizar(rascunho.pagamentos).then(function (venda) {
      rascunho = { itens: [], pagamentos: [] };
      desenhar();
      var troco = venda.pagamentos.reduce(function (s, p) { return s + p.troco; }, 0);
      aviso('Venda ' + venda.numero_local + ' guardada no navegador. Total ' + moeda(venda.total) +
            (troco ? ', troco ' + moeda(troco) : '') + '. Será enviada quando houver conexão.');
      estado();
    }).catch(function (e) { aviso(e.message || 'Não foi possível guardar a venda.'); });
  }

  function desenhar() {
    var corpo = document.getElementById('pdv-off-itens');
    corpo.innerHTML = '';
    rascunho.itens.forEach(function (i, n) {
      var tr = document.createElement('tr');
      tr.innerHTML = '<td>' + i.nome + '</td><td>' + i.quantidade + ' ' + i.uom + '</td><td>' + moeda(i.preco) +
                     '</td><td>' + moeda(i.subtotal) + '</td><td></td>';
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'o-btn o-btn-link'; b.textContent = 'Tirar';
      b.addEventListener('click', function () { rascunho.itens.splice(n, 1); desenhar(); });
      tr.lastChild.appendChild(b);
      corpo.appendChild(tr);
    });
    document.getElementById('pdv-off-total').textContent = moeda(totalCentavos());
    var pagos = document.getElementById('pdv-off-pagos');
    pagos.innerHTML = '';
    rascunho.pagamentos.forEach(function (p, n) {
      var li = document.createElement('li');
      li.textContent = p.forma + ' · ' + moeda(p.valor) + (p.recebido > p.valor ? ' (recebido ' + moeda(p.recebido) + ')' : '') + ' ';
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'o-btn o-btn-link'; b.textContent = 'Remover';
      b.addEventListener('click', function () { rascunho.pagamentos.splice(n, 1); desenhar(); });
      li.appendChild(b);
      pagos.appendChild(li);
    });
  }

  /* ------------------------------------------------------------ estado da conexão */
  function estado() {
    return Promise.all([pendentes(), todos('vendas')]).then(function (r) {
      var el = document.getElementById('pdv-off-estado');
      if (!el) return;
      var conexao = navigator.onLine ? 'Com conexão' : 'Sem conexão';
      var comErro = r[1].filter(function (v) { return v.estado === 'erro'; }).length;
      var semNota = r[1].filter(function (v) { return v.estado === 'enviada' && v.aviso_fiscal; });
      el.textContent = conexao + ' · ' + r[0].length + (r[0].length === 1 ? ' venda pendente' : ' vendas pendentes') + ' de envio' +
        (comErro ? ' · ' + comErro + ' com erro (revisar no escritório)' : '') +
        (semNota.length ? ' · ' + semNota.length + ' sem NFC-e: ' + semNota[semNota.length - 1].aviso_fiscal : '');
    });
  }

  function mostrarOffline() {
    if (!offlineDesde) offlineDesde = new Date().toISOString();
    montarTela().hidden = false;
    document.body.classList.add('pdv-offline-ativo');
    estado();
    document.getElementById('pdv-off-q').focus();
  }

  function sair() {
    if (tela) tela.hidden = true;
    document.body.classList.remove('pdv-offline-ativo');
    window.location.reload();
  }

  /* ------------------------------------------------------------ arranque */
  // Catálogo guardado é da empresa: se o navegador trocou de empresa, descarta o catálogo antigo.
  function trocarEmpresaSeNecessario() {
    return abrir().then(function (base) {
      return new Promise(function (ok, falha) {
        var tx = base.transaction(['meta', 'catalogo'], 'readwrite');
        var meta = tx.objectStore('meta');
        var leitura = meta.get('empresa');
        leitura.onsuccess = function () {
          var anterior = leitura.result && leitura.result.valor;
          if (anterior !== CAIXA.empresa) {
            tx.objectStore('catalogo').clear();
            meta.put({ chave: 'empresa', valor: CAIXA.empresa });
          }
        };
        tx.oncomplete = function () { ok(); };
        tx.onerror = function () { falha(tx.error); };
      });
    });
  }

  function inicio() {
    trocarEmpresaSeNecessario().then(atualizarCatalogo);
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/pdv/sw.js', { scope: '/pdv/' }).catch(function () {});
    }
    // Sem conexão, o caixa passa sozinho para o modo offline (venda guardada no navegador).
    // Voltou a conexão: envia o que ficou pendente e volta ao caixa online.
    window.addEventListener('online', function () {
      sincronizar().then(function () {
        atualizarCatalogo();
        if (tela && !tela.hidden) sair();
      });
    });
    window.addEventListener('offline', mostrarOffline);
    window.setInterval(function () {
      if (navigator.onLine) pendentes().then(function (l) { if (l.length) sincronizar(); });
    }, 30000);
    if (!navigator.onLine) mostrarOffline();
    else pendentes().then(function (l) { if (l.length) sincronizar(); });
  }

  inicio();
})();

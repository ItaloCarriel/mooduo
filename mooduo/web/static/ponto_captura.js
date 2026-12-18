(() => {
  'use strict';
  const e = (id) => document.getElementById('pt-' + id);
  if (!e('captura')) return;
  const chave = 'mooduo.ponto.operacao:' + e('captura').dataset.chave;
  const radios = [...document.querySelectorAll('input[name="pt-tipo"]')];
  const video = e('video');
  let stream, imagem, payload, id, pronto = false, ocupado = false, versao = 0;
  try { id = sessionStorage.getItem(chave); } catch { /* sem armazenamento local */ }
  function guardar(novo) {
    id = novo;
    try { if (id) sessionStorage.setItem(chave, id); else sessionStorage.removeItem(chave); } catch { /* conserva em memória */ }
  }
  const mostra = (k, sim) => { e(k).hidden = !sim; };
  const tipo = () => radios.find((r) => r.checked)?.value;
  const rotulo = (t) => t === 'entrada' ? 'Entrada' : t === 'saida' ? 'Saída' : 'Não informado';
  function aviso(texto, erro = false, carga = false) {
    e('aviso').textContent = texto;
    e('aviso').toggleAttribute('data-erro', erro);
    e('aviso').toggleAttribute('data-carregando', carga);
    mostra('aviso', !!texto);
  }
  function titulo(texto) { e('cabecalho').textContent = texto; e('cabecalho').focus(); }
  function parar() { stream?.getTracks().forEach((t) => t.stop()); stream = null; video.srcObject = null; pronto = false; }
  function habilitar() { e('registrar').disabled = !pronto || !tipo() || ocupado; }
  function inicio() {
    ++versao; parar(); imagem = null; payload = null;
    e('foto').removeAttribute('src'); radios.forEach((r) => { r.checked = false; });
    mostra('etapa', false); mostra('inicio', true); aviso(''); e('abrir').focus();
  }
  async function abrir() {
    if (ocupado) return;
    const atual = ++versao;
    ['inicio','resumo','numero','quadro','foto','verificar'].forEach((k) => mostra(k, false));
    ['etapa','tipos','video','registrar','voltar'].forEach((k) => mostra(k, true));
    e('voltar').textContent = 'Voltar';
    titulo('Tirar foto'); habilitar(); aviso('Aguardando a câmera…', false, true);
    try {
      const camera = await navigator.mediaDevices.getUserMedia({video:{facingMode:'user',width:{ideal:960}},audio:false});
      if (atual !== versao) { camera.getTracks().forEach((t) => t.stop()); return; }
      stream = camera; video.srcObject = camera; mostra('quadro', true); await video.play();
      if (atual !== versao) return;
      pronto = true; habilitar(); aviso('Posicione o rosto no quadro.');
    } catch {
      if (atual !== versao) return;
      parar(); habilitar(); mostra('quadro', false);
      aviso('Não foi possível abrir a câmera. Confira a permissão e tente novamente.', true);
    }
  }
  function gps() {
    return new Promise((resolve,reject) => {
      const falhou = () => reject(new Error('Não foi possível obter a localização. Confira a permissão e tente novamente.'));
      if (!navigator.geolocation) { falhou(); return; }
      navigator.geolocation.getCurrentPosition(resolve,falhou,{enableHighAccuracy:true,timeout:15000,maximumAge:0});
    });
  }
  function quadro() {
    mostra('quadro', !!imagem); mostra('video', false);
    if (imagem) { e('foto').src = imagem; mostra('foto', true); }
  }
  function preparar() {
    ['inicio','tipos','registrar','voltar','verificar','numero'].forEach((k) => mostra(k,false));
    mostra('etapa',true); titulo('Registrando o ponto…'); quadro();
    const t = payload?.tipo || tipo();
    e('tipo-registrado').textContent = rotulo(t);
    e('hora').textContent = 'Confirmando…'; mostra('resumo',!!t);
    aviso('Registrando o ponto. Aguarde…',false,true);
  }
  function confirmado(dados) {
    titulo('Ponto registrado'); quadro(); mostra('resumo',true);
    e('tipo-registrado').textContent = rotulo(dados.tipo);
    e('hora').textContent = dados.momento_exibicao || dados.momento;
    e('numero').textContent = 'Registro nº ' + dados.nsr;
    mostra('numero',true); mostra('verificar',false); mostra('voltar',true);
    e('voltar').textContent = 'Voltar ao início';
    aviso('Ponto registrado com sucesso.'); guardar(null); payload = null;
  }
  function pendente() {
    titulo('Confirmação pendente'); mostra('verificar',true);
    aviso('Ainda não confirmamos essa batida. Reconecte e verifique novamente.',true);
  }
  async function consultar() {
    const r = await fetch('/ponto/confirmar/' + encodeURIComponent(id),{cache:'no-store',signal:AbortSignal.timeout?.(12000)});
    if (r.status === 404) return null;
    if (!r.ok) throw new Error('Falha na consulta.');
    const d = await r.json();
    if (!d.nsr || !d.momento) throw new Error('Resposta incompleta.');
    return d;
  }
  async function enviar() {
    let validacao = '';
    try {
      const r = await fetch('/ponto/marcar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:AbortSignal.timeout?.(20000)});
      const d = await r.json();
      if (r.ok && d.nsr && d.momento) { confirmado(d); return; }
      if ([400,422].includes(r.status) && typeof d.erro === 'string') validacao = d.erro;
    } catch { /* resposta pode ter se perdido após a gravação */ }
    try {
      const d = await consultar();
      if (d) { confirmado(d); return; }
      if (validacao) { guardar(null); inicio(); aviso(validacao,true); return; }
    } catch { /* aguarda confirmação */ }
    pendente();
  }
  async function registrar() {
    if (ocupado || !pronto || !tipo()) return;
    ocupado = true; habilitar();
    try {
      const tipoDaBatida = tipo();
      const tela = e('canvas');
      if (!video.videoWidth || !video.videoHeight) throw new Error('A câmera ainda não tem imagem. Tente novamente.');
      const proporcao = Math.min(1,960 / Math.max(video.videoWidth,video.videoHeight));
      tela.width = Math.max(1,Math.round(video.videoWidth * proporcao));
      tela.height = Math.max(1,Math.round(video.videoHeight * proporcao));
      tela.getContext('2d').drawImage(video,0,0,tela.width,tela.height);
      imagem = tela.toDataURL('image/jpeg',.82); tela.width = tela.height = 0;
      parar(); preparar();
      const p = await gps();
      guardar(id || crypto.randomUUID());
      payload = {foto:imagem,tipo:tipoDaBatida,operacao_id:id,latitude:p.coords.latitude,longitude:p.coords.longitude,precisao:p.coords.accuracy};
      await enviar();
    } catch (erro) { inicio(); aviso(erro.message || 'Não foi possível registrar o ponto.', true); }
    finally { ocupado = false; habilitar(); }
  }
  async function verificar() {
    if (ocupado || !id) return;
    ocupado = true; preparar(); aviso('Verificando a batida anterior…',false,true);
    try {
      const d = await consultar();
      if (d) confirmado(d);
      else if (payload) await enviar();
      else { inicio(); aviso('Batida anterior não encontrada. Faça nova captura; a operação será reaproveitada.'); }
    } catch { pendente(); }
    finally { ocupado = false; }
  }
  radios.forEach((r) => r.addEventListener('change',habilitar));
  e('abrir').addEventListener('click',abrir);
  e('voltar').addEventListener('click',inicio);
  e('registrar').addEventListener('click',registrar);
  e('verificar').addEventListener('click',verificar);
  window.addEventListener('pagehide',() => { ++versao; parar(); });
  if (id) verificar();
})();

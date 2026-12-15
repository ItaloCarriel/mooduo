// Personalizador 3D: prévia girável com three.js (etapa E3). Sem WebGL, criarVisor devolve null e o editor mostra o resumo.
// Eixo Z para cima (o motor trabalha em mm com Z = altura da peça). Desenha só quando algo muda.
export async function criarVisor(canvas, baseMotor) {
  const T = await import(baseMotor + "vendor/three.module.min.js");
  let renderer;
  try {
    renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: false, preserveDrawingBuffer: false });
  } catch (_ex) {
    return null;
  }
  if (!renderer.getContext()) return null;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const cena = new T.Scene();
  const fundo = getComputedStyle(canvas).getPropertyValue("--m3d-fundo").trim() || "#F5F5F7";
  cena.background = new T.Color(fundo);
  const camera = new T.PerspectiveCamera(35, 1, 0.1, 5000);
  camera.up.set(0, 0, 1);
  cena.add(new T.HemisphereLight(0xffffff, 0x8a8a8e, 2.2));
  const sol = new T.DirectionalLight(0xffffff, 1.6);
  sol.position.set(-1, -2, 3);
  cena.add(sol);
  const grupo = new T.Group();
  cena.add(grupo);
  let grade = null;

  const orb = { az: -Math.PI / 4, el: 0.75, dist: 200, alvo: new T.Vector3(), raio: 50 };
  function posicionar() {
    const ce = Math.cos(orb.el);
    camera.position.set(orb.alvo.x + orb.dist * ce * Math.cos(orb.az), orb.alvo.y + orb.dist * ce * Math.sin(orb.az), orb.alvo.z + orb.dist * Math.sin(orb.el));
    camera.lookAt(orb.alvo);
    desenhar();
  }
  let pedido = 0;
  function desenhar() {
    if (pedido) return;
    pedido = requestAnimationFrame(() => { pedido = 0; renderer.render(cena, camera); });
  }
  function ajustarTamanho() {
    const w = canvas.clientWidth || 1, h = canvas.clientHeight || 1;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    desenhar();
  }
  new ResizeObserver(ajustarTamanho).observe(canvas);

  // girar arrastando, aproximar com a roda ou com dois dedos
  const toques = new Map();
  let pinca = 0;
  canvas.addEventListener("pointerdown", (e) => { canvas.setPointerCapture(e.pointerId); toques.set(e.pointerId, [e.clientX, e.clientY]); });
  canvas.addEventListener("pointermove", (e) => {
    if (!toques.has(e.pointerId)) return;
    const [x0, y0] = toques.get(e.pointerId);
    toques.set(e.pointerId, [e.clientX, e.clientY]);
    if (toques.size === 2) {
      const [a, b] = [...toques.values()];
      const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (pinca) zoom(pinca / d);
      pinca = d;
      return;
    }
    orb.az -= (e.clientX - x0) * 0.01;
    orb.el = Math.max(-1.45, Math.min(1.45, orb.el + (e.clientY - y0) * 0.01));
    posicionar();
  });
  const soltar = (e) => { toques.delete(e.pointerId); pinca = 0; };
  canvas.addEventListener("pointerup", soltar);
  canvas.addEventListener("pointercancel", soltar);
  canvas.addEventListener("wheel", (e) => { e.preventDefault(); zoom(e.deltaY > 0 ? 1.1 : 1 / 1.1); }, { passive: false });
  function zoom(f) { orb.dist = Math.max(orb.raio * 0.6, Math.min(orb.raio * 12, orb.dist * f)); posicionar(); }

  function enquadrar() {
    orb.dist = orb.raio * 3.2;
    posicionar();
  }

  function mostrar(partes) {
    for (const m of [...grupo.children]) { m.geometry.dispose(); m.material.dispose(); grupo.remove(m); }
    const caixa = new T.Box3();
    for (const p of partes) {
      const g = new T.BufferGeometry();
      const np = p.numProp || 3;
      let pos = p.vertices;
      if (np !== 3) { pos = new Float32Array((p.vertices.length / np) * 3); for (let i = 0, j = 0; i < p.vertices.length; i += np, j += 3) { pos[j] = p.vertices[i]; pos[j + 1] = p.vertices[i + 1]; pos[j + 2] = p.vertices[i + 2]; } }
      g.setAttribute("position", new T.BufferAttribute(pos, 3));
      g.setIndex(new T.BufferAttribute(p.triangulos, 1));
      g.computeBoundingBox();
      caixa.union(g.boundingBox);
      const mat = new T.MeshStandardMaterial({ color: new T.Color(p.cor || "#FFFFFF"), roughness: 0.6, metalness: 0.0, flatShading: true });
      grupo.add(new T.Mesh(g, mat));
    }
    if (!partes.length) { desenhar(); return; }
    const centro = caixa.getCenter(new T.Vector3()), tam = caixa.getSize(new T.Vector3());
    const novoRaio = Math.max(tam.x, tam.y, tam.z, 10) / 2;
    const primeira = !grade;
    orb.alvo.copy(centro);
    if (grade) { cena.remove(grade); grade.geometry.dispose(); grade.material.dispose(); }
    const lado = Math.ceil((novoRaio * 3) / 10) * 10;
    grade = new T.GridHelper(lado, lado / 5, 0xc7c7cc, 0xe5e5ea);
    grade.rotation.x = Math.PI / 2;
    grade.position.set(centro.x, centro.y, caixa.min.z - 0.01);
    cena.add(grade);
    if (primeira || Math.abs(novoRaio - orb.raio) / orb.raio > 0.25) { orb.raio = novoRaio; enquadrar(); } else posicionar();
  }

  function vista(nome) {
    if (nome === "esq") orb.az += Math.PI / 4;
    else if (nome === "dir") orb.az -= Math.PI / 4;
    else if (nome === "cima") { orb.el = 1.45; orb.az = -Math.PI / 2; }
    else if (nome === "frente") { orb.el = 0.05; orb.az = -Math.PI / 2; }
    else if (nome === "centro") { orb.az = -Math.PI / 4; orb.el = 0.75; enquadrar(); return; }
    else if (nome === "mais") { zoom(1 / 1.25); return; }
    else if (nome === "menos") { zoom(1.25); return; }
    posicionar();
  }

  ajustarTamanho();
  posicionar();
  // E4b: miniatura do projeto a partir do canvas (≤ ~50 KB). Renderiza e copia no mesmo passo, porque o renderer não
  // guarda o quadro (preserveDrawingBuffer: false). Devolve um Blob WebP (ou PNG, se o navegador não gerar WebP) ou null.
  // M9 do #362: sempre na vista padrão enquadrada (a do "Centralizar"), não no zoom e giro da pessoa, que volta logo depois.
  // Quadrada (256 × 256), recortada do centro do canvas e com o fundo do quadro da miniatura (#F5F5F7): nítida em 2×.
  // Rev2 do #362 (revisão de design do #364, item 2): só na miniatura, sem a grade, mirando o centro da caixa da peça na
  // direção da vista padrão e com a distância ajustada para a peça ocupar 84% do recorte quadrado (8% de margem de cada
  // lado), em duas passadas (a perspectiva converge), sem chegar mais perto que raio × 1,2. Vale para projeto e modelo.
  function enquadrarMiniatura() {
    const cx = new T.Box3().setFromObject(grupo);
    if (cx.isEmpty()) return;
    const centro = cx.getCenter(new T.Vector3());
    const az = -Math.PI / 4, el = 0.75, ce = Math.cos(el);
    const dir = new T.Vector3(ce * Math.cos(az), ce * Math.sin(az), Math.sin(el));
    const aspecto = (canvas.width || 1) / (canvas.height || 1);
    const k = aspecto >= 1 ? aspecto : 1, kk = aspecto >= 1 ? 1 : 1 / aspecto;
    let dist = orb.raio * 3.2;
    const cantos = [];
    for (const x of [cx.min.x, cx.max.x]) for (const y of [cx.min.y, cx.max.y]) for (const z of [cx.min.z, cx.max.z]) cantos.push(new T.Vector3(x, y, z));
    for (let passada = 0; passada < 2; passada++) {
      camera.position.copy(centro).addScaledVector(dir, dist);
      camera.lookAt(centro);
      camera.updateMatrixWorld();
      let ex = 0;
      for (const c of cantos) { const v = c.clone().project(camera); ex = Math.max(ex, Math.abs(v.x) * k, Math.abs(v.y) * kk); }
      if (ex > 0) dist = Math.max(orb.raio * 1.2, dist * ex / 0.84);
    }
    camera.position.copy(centro).addScaledVector(dir, dist);
    camera.lookAt(centro);
  }
  function miniatura(lado = 256) {
    const antes = { az: orb.az, el: orb.el, dist: orb.dist };
    try {
      if (grade) grade.visible = false;
      enquadrarMiniatura();
      renderer.render(cena, camera);
      const c = document.createElement("canvas");
      c.width = lado; c.height = lado;
      const g = c.getContext("2d");
      g.fillStyle = "#F5F5F7"; g.fillRect(0, 0, lado, lado);
      const q = Math.min(canvas.width, canvas.height);
      g.drawImage(canvas, (canvas.width - q) / 2, (canvas.height - q) / 2, q, q, 0, 0, lado, lado);
      return new Promise((ok) => c.toBlob((b) => (b && b.type === "image/webp" ? ok(b) : c.toBlob(ok, "image/png")), "image/webp", 0.8));
    } catch (_e) { return Promise.resolve(null); } finally {
      if (grade) grade.visible = true;
      orb.az = antes.az; orb.el = antes.el; orb.dist = antes.dist;
      posicionar();
    }
  }

  return { mostrar, vista, ajustarTamanho, miniatura };
}

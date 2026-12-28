// El atlas del cuerpo en 3D. Lena le dice qué mostrar dejando `orden.json`, y con el mouse se gira, se acerca y se pregunta qué es cada cosa.
import * as THREE from "./lib/three.module.js";

const DATOS = "atlas-datos/";
const SISTEMAS = {
  huesos: ["Huesos", 0xe9dfc3, 0.16], articulaciones: ["Ligamentos y cartílagos", 0x9fb8c4, 0.18], musculos: ["Músculos", 0xb1524a, 0.07],
  vasos: ["Arterias y venas", 0xc93232, 1], nervios: ["Nervios", 0xf0cf4a, 1], linfatico: ["Linfático", 0x7cae62, 0.4], visceras: ["Órganos", 0xcf938a, 0.1],
};
const VENA = 0x4a6fd6, MARCA = 0xff9d3c;
const VISTAS = { frente: [0, 0], atras: [Math.PI, 0], derecha: [-Math.PI / 2, 0], izquierda: [Math.PI / 2, 0], arriba: [0, 1.5], abajo: [0, -1.5] };
const NOMBRES_VISTA = { frente: "Frente", atras: "Atrás", derecha: "Derecha", izquierda: "Izquierda", arriba: "Arriba", abajo: "Abajo" };

const $ = (id) => document.getElementById(id);
const lienzo = $("lienzo"), aviso = $("aviso");
const simple = (t) => t.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const nombre = (f) => (f.es || f.en) + (f.lado && !(elegidas.includes(f) && elegidas.some((x) => x.en === f.en && x.lado !== f.lado)) ? (f.lado === "der" ? " (derecha)" : " (izquierda)") : "");

const pinta = new THREE.WebGLRenderer({ canvas: lienzo, antialias: true });
pinta.setPixelRatio(Math.min(devicePixelRatio, 2));
const escena = new THREE.Scene();
escena.background = new THREE.Color(0x14141b);
const camara = new THREE.PerspectiveCamera(28, 1, 0.005, 40);
escena.add(new THREE.HemisphereLight(0xffffff, 0x55505a, 2.2));
const luz = new THREE.DirectionalLight(0xffffff, 1.8);
escena.add(luz);

let indice = [], porId = new Map(), elegidas = [], quitadas = new Set(), ultima = null;
let sistemas = new Set(["huesos", "vasos", "nervios", "linfatico", "visceras"]);
let cerca = true;
const bytes = {}, puestas = new Map();
const centro = new THREE.Vector3(), mira = { giro: 0, alto: 0, lejos: 2 }, meta = { centro: new THREE.Vector3(), giro: 0, alto: 0, lejos: 2 };

const traer = (sistema) => (bytes[sistema] ??= fetch(`${DATOS}${sistema}.bin`).then((r) => {
  if (!r.ok) throw new Error(sistema);
  return r.arrayBuffer();
}));

function forma(f, todo) {
  const crudos = new Uint16Array(todo, f.en_archivo, f.puntos * 3);
  const puntos = new Float32Array(crudos.length);
  for (let i = 0; i < crudos.length; i++) puntos[i] = f.caja[i % 3] + (crudos[i] / 65535) * (f.caja[3 + (i % 3)] - f.caja[i % 3]);
  let donde = f.en_archivo + f.puntos * 6;
  donde += (4 - (donde % 4)) % 4;
  const caras = f.puntos > 65535 ? new Uint32Array(todo, donde, f.caras) : new Uint16Array(todo, donde, f.caras);
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(puntos, 3));
  g.setIndex(new THREE.BufferAttribute(caras, 1));
  g.computeVertexNormals();
  return g;
}

function vestir(m, f) {
  const suya = elegidas.includes(f), [, color, deja] = SISTEMAS[f.de];
  const solida = suya || deja === 1;
  m.material.color.set(suya ? MARCA : f.vena ? VENA : color);
  m.material.opacity = solida ? 1 : deja;
  m.material.transparent = !solida;
  m.material.needsUpdate = true;
  m.material.depthWrite = solida;
  m.material.side = solida ? THREE.DoubleSide : THREE.FrontSide; // lo que se transparenta, una sola vez: si no, es pura niebla
  m.renderOrder = solida ? 0 : 1;
  if (suya && !m.children.length) { // también se adivina a través de lo que la tapa
    const encima = new THREE.Mesh(m.geometry, new THREE.MeshBasicMaterial({ color: MARCA, transparent: true, opacity: 0.22, depthTest: false, depthWrite: false }));
    encima.renderOrder = 2;
    encima.raycast = () => {};
    m.add(encima);
  } else if (!suya) m.clear();
}

function vecinas() {
  const a = [Infinity, Infinity, Infinity], b = [-Infinity, -Infinity, -Infinity];
  for (const f of elegidas) for (let i = 0; i < 3; i++) { a[i] = Math.min(a[i], f.caja[i]); b[i] = Math.max(b[i], f.caja[3 + i]); }
  const margen = a.map((x, i) => Math.max((b[i] - x) * 0.35, 0.02));
  const toca = (f) => a.every((x, i) => f.caja[3 + i] > x - margen[i] && f.caja[i] < b[i] + margen[i]);
  return { a, b, lista: cerca ? indice.filter((f) => sistemas.has(f.de) && toca(f)) : [] };
}

let turno = 0;
async function mostrar(encuadrar = true) {
  const mio = ++turno;
  const { a, b, lista } = vecinas();
  const van = new Set([...elegidas, ...lista].filter((f) => elegidas.includes(f) || !quitadas.has(f)));
  aviso.textContent = "Cargando…";
  try {
    const listos = Object.fromEntries(await Promise.all([...new Set([...van].map((f) => f.de))].map(async (s) => [s, await traer(s)])));
    if (mio !== turno) return;
    for (const [f, m] of puestas) if (!van.has(f)) { escena.remove(m); m.geometry.dispose(); m.material.dispose(); puestas.delete(f); }
    for (const f of van) {
      if (!puestas.has(f)) {
        const m = new THREE.Mesh(forma(f, listos[f.de]), new THREE.MeshStandardMaterial({ roughness: 0.6, side: THREE.DoubleSide }));
        m.userData = f;
        escena.add(m);
        puestas.set(f, m);
      }
      vestir(puestas.get(f), f);
    }
    aviso.textContent = "";
  } catch {
    aviso.textContent = "No pude cargar el atlas. Revisa que Lena esté abierta y recarga la página.";
    return;
  }
  if (encuadrar) {
    meta.centro.set((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2);
    meta.lejos = Math.max(Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) * 3.2, 0.08);
  }
  document.title = `${nombre(elegidas[0])} · Atlas de Lena`;
  ficha(elegidas[0]);
}

function ficha(f) {
  ultima = f;
  $("ficha").hidden = false;
  $("ficha").querySelector("h1").textContent = nombre(f);
  $("ficha").querySelector("p").textContent = [f.la, f.es ? f.en : "", SISTEMAS[f.de][0]].filter(Boolean).join(" · ");
  $("ver").hidden = elegidas.includes(f);
  $("quitar").hidden = elegidas.includes(f);
}

function girar(vista) {
  [meta.giro, meta.alto] = VISTAS[vista] ?? VISTAS.frente;
}

function elegir(cuales) {
  elegidas = cuales;
  quitadas.clear();
  return mostrar();
}

// ---------- Mouse y teclado ----------
let agarre = null, movio = 0;
lienzo.addEventListener("pointerdown", (e) => { agarre = [e.clientX, e.clientY, e.button === 2 || e.shiftKey]; movio = 0; lienzo.setPointerCapture(e.pointerId); });
lienzo.addEventListener("pointermove", (e) => {
  if (!agarre) return;
  const dx = e.clientX - agarre[0], dy = e.clientY - agarre[1];
  movio += Math.abs(dx) + Math.abs(dy);
  agarre[0] = e.clientX; agarre[1] = e.clientY;
  if (agarre[2]) {
    const paso = (mira.lejos * 0.5) / innerHeight;
    meta.centro.addScaledVector(new THREE.Vector3(1, 0, 0).applyQuaternion(camara.quaternion), -dx * paso)
      .addScaledVector(new THREE.Vector3(0, 1, 0).applyQuaternion(camara.quaternion), dy * paso);
  } else {
    meta.giro -= dx * 0.008;
    meta.alto = Math.max(-1.5, Math.min(1.5, meta.alto + dy * 0.008));
  }
});
lienzo.addEventListener("pointerup", (e) => {
  agarre = null;
  if (movio > 5) return;
  const rayo = new THREE.Raycaster();
  rayo.setFromCamera(new THREE.Vector2((e.clientX / innerWidth) * 2 - 1, 1 - (e.clientY / innerHeight) * 2), camara);
  const toca = rayo.intersectObjects([...puestas.values()]);
  const cual = toca.find((t) => !t.object.material.transparent) ?? toca[0]; // lo que se ve entero, antes que lo que se transparenta
  if (cual) ficha(cual.object.userData);
});
lienzo.addEventListener("contextmenu", (e) => e.preventDefault());
lienzo.addEventListener("wheel", (e) => { e.preventDefault(); meta.lejos = Math.max(0.05, Math.min(9, meta.lejos * Math.exp(e.deltaY * 0.001))); }, { passive: false });
lienzo.addEventListener("keydown", (e) => {
  const que = { ArrowLeft: ["giro", -0.2], ArrowRight: ["giro", 0.2], ArrowUp: ["alto", 0.2], ArrowDown: ["alto", -0.2] }[e.key];
  if (que) meta[que[0]] += que[1];
  else if (e.key === "+") meta.lejos *= 0.85;
  else if (e.key === "-") meta.lejos *= 1.18;
});

$("ver").onclick = () => elegir(indice.filter((f) => f.en === ultima.en && (!ultima.lado || f.lado === ultima.lado)));
$("quitar").onclick = () => { quitadas.add(ultima); ficha(elegidas[0]); mostrar(false); };
$("buscar").addEventListener("input", () => {
  const palabras = simple($("buscar").value).split(/\s+/).filter(Boolean);
  const vistos = new Map();
  if (palabras.join("").length > 2) {
    for (const f of indice) if (palabras.every((p) => f.busca.includes(p)) && !vistos.has(f.en)) vistos.set(f.en, f);
  }
  const orden = [...vistos.values()].sort((a, b) => (a.es || a.en).length - (b.es || b.en).length).slice(0, 12);
  $("hallados").replaceChildren(...orden.map((f) => {
    const li = document.createElement("li"), b = document.createElement("button"), s = document.createElement("small");
    b.textContent = f.es || f.en;
    s.textContent = ` ${SISTEMAS[f.de][0].toLowerCase()}`;
    b.append(s);
    b.onclick = () => { $("hallados").replaceChildren(); $("buscar").value = ""; elegir(indice.filter((x) => x.en === f.en)); };
    li.append(b);
    return li;
  }));
});

function casillas() {
  $("sistemas").replaceChildren($("sistemas").firstElementChild, ...Object.entries(SISTEMAS).map(([clave, [dice, color]]) => {
    const l = document.createElement("label"), c = Object.assign(document.createElement("input"), { type: "checkbox", checked: cerca && sistemas.has(clave) }), i = document.createElement("i");
    i.style.background = `#${color.toString(16)}`;
    c.onchange = () => { cerca = true; c.checked ? sistemas.add(clave) : sistemas.delete(clave); mostrar(false); };
    l.append(c, i, dice);
    return l;
  }));
}
$("vistas").append(...Object.entries(NOMBRES_VISTA).map(([v, dice]) => Object.assign(document.createElement("button"), { textContent: dice, onclick: () => girar(v) })));

// ---------- Lo que pide Lena ----------
let atendida = 0;
async function obedecer() {
  try {
    const o = await (await fetch(`${DATOS}orden.json`, { cache: "no-store" })).json();
    if (o.cuando > atendida) {
      atendida = o.cuando;
      cerca = o.alrededor.length > 0;
      sistemas = new Set(o.alrededor);
      casillas();
      const son = o.ver.map((id) => porId.get(id)).filter(Boolean);
      const otras = son.length && (son.length !== elegidas.length || son.some((f) => !elegidas.includes(f)));
      if (otras) { elegidas = son; quitadas.clear(); }
      for (const id of o.quitar) if (porId.has(id)) quitadas.add(porId.get(id));
      if (o.vista) girar(o.vista);
      await mostrar(Boolean(otras));
    }
  } catch { /* todavía no ha pedido nada */ }
}

function medir() {
  pinta.setSize(innerWidth, innerHeight, false);
  camara.aspect = innerWidth / innerHeight;
  camara.updateProjectionMatrix();
}
addEventListener("resize", medir);
medir();

function cuadro() {
  requestAnimationFrame(cuadro);
  const quieto = matchMedia("(prefers-reduced-motion: reduce)").matches ? 1 : 0.16;
  for (const k of ["giro", "alto", "lejos"]) mira[k] += (meta[k] - mira[k]) * quieto;
  centro.lerp(meta.centro, quieto);
  camara.position.set(Math.sin(mira.giro) * Math.cos(mira.alto), Math.sin(mira.alto), Math.cos(mira.giro) * Math.cos(mira.alto)).multiplyScalar(mira.lejos).add(centro);
  camara.lookAt(centro);
  camara.near = Math.max(mira.lejos / 100, 0.001);
  camara.updateProjectionMatrix();
  luz.position.copy(camara.position).add(new THREE.Vector3(0.4, 0.8, 0));
  luz.target.position.copy(centro);
  luz.target.updateMatrixWorld();
  pinta.render(escena, camara);
}

try {
  const r = await fetch(`${DATOS}indice.json`);
  if (!r.ok) throw new Error();
  indice = await r.json();
  for (const f of indice) { porId.set(f.id, f); f.busca = simple(`${f.es} ${f.en} ${f.la}`); }
  casillas();
  await obedecer();
  if (!elegidas.length) await elegir(indice.filter((f) => f.en === "Stomach"));
  centro.copy(meta.centro); // la primera vez, sin viajar hasta allá
  Object.assign(mira, { giro: meta.giro, alto: meta.alto, lejos: meta.lejos });
  cuadro();
  setInterval(() => document.hidden || obedecer(), 700);
  document.addEventListener("visibilitychange", () => document.hidden || obedecer());
} catch {
  aviso.textContent = "El atlas no está en este PC.";
}

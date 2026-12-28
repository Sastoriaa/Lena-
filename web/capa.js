// La capa, como tela: VRoid la pega a los brazos como si fueran mangas. Aquí cuelga del cuello, pesa y el cuerpo la empuja.
import * as THREE from "./lib/three.module.js";

const TELA = /N00_013_01_Tops/;     // la prenda de VRoid que es la capa
const PASO = 1 / 120, VUELTAS = 2;   // cada cuánto se calcula, y cuántas veces se corrige el estirón
const PESO = 9.8, FRENO = 5, ROCE = 0.4;
const DOBLEZ = 0.1, ARRUGA = 0.2;    // cuánto se resiste a doblarse y a encogerse; a estirarse, del todo
const ATRAS = 8, FUERA = 3;          // el paño de delante cae hacia la espalda, por encima del hombro, y deja libres los brazos
const CORTO = 0.5;                   // y se acorta, porque a su largo original haría un bulto ahí detrás
const TOPE = 9, EMPUJON = 0.012;     // lo más rápido que se mueve, y lo más que la aparta un brazo de una vez
const HOLGURA = 0.012;               // para que el cuerpo no asome entre dos puntos de la tela
const FINURA = 0.042;                // lo más separados que pueden estar dos puntos: la malla original es muy tosca

// Lo que hay debajo, en metros y con los brazos en cruz. Torso y falda, por alturas: [y, medio ancho, atrás, adelante].
export const TORSO = {
  upperChest: [[1.17, 0.112, -0.075, 0.125], [1.25, 0.128, -0.085, 0.092], [1.31, 0.115, -0.08, 0.06]],
  chest: [[1.06, 0.115, -0.07, 0.118], [1.1, 0.1, -0.06, 0.123], [1.17, 0.108, -0.075, 0.125]],
  spine: [[0.95, 0.173, -0.124, 0.15], [1, 0.148, -0.1, 0.131], [1.06, 0.115, -0.07, 0.118]],
  hips: [[0.62, 0.285, -0.29, 0.2], [0.8, 0.251, -0.207, 0.178], [0.95, 0.173, -0.124, 0.15]],
};
// Cada parte del brazo hasta la siguiente: grosor al empezar y al terminar.
const BRAZO = [["UpperArm", "LowerArm", 0.074, 0.056], ["LowerArm", "Hand", 0.06, 0.062], ["Hand", "MiddleProximal", 0.045, 0.035]];

// Parte por la mitad los lados largos, las veces que haga falta. Los puntos nuevos heredan de los dos que los rodean.
function afinar(malla) {
  const { position, normal, uv } = malla.geometry.attributes, v = new THREE.Vector3();
  const p = [], nn = [], uu = [], padres = [];
  for (let i = 0; i < position.count; i++) {
    malla.getVertexPosition(i, v).applyMatrix4(malla.matrixWorld);
    p.push([v.x, v.y, v.z]);
    nn.push([normal.getX(i), normal.getY(i), normal.getZ(i)]);
    uu.push([uv.getX(i), uv.getY(i)]);
    padres.push(null);
  }
  const lejos = (a, b) => Math.hypot(p[a][0] - p[b][0], p[a][1] - p[b][1], p[a][2] - p[b][2]), mitades = new Map();
  const mitad = (a, b) => {
    const clave = a < b ? `${a},${b}` : `${b},${a}`, media = (l) => l[a].map((q, k) => (q + l[b][k]) / 2);
    if (!mitades.has(clave)) {
      mitades.set(clave, p.length);
      p.push(media(p)); nn.push(media(nn)); uu.push(media(uu)); padres.push([a, b]);
    }
    return mitades.get(clave);
  };
  const caras = [], porVer = [];
  const indice = malla.geometry.index.array;
  for (let i = 0; i < indice.length; i += 3) porVer.push([indice[i], indice[i + 1], indice[i + 2]]);
  while (porVer.length) {
    const t = porVer.pop(), largos = [0, 1, 2].map((k) => lejos(t[k], t[(k + 1) % 3]) > FINURA), cuantos = largos.filter(Boolean).length;
    if (!cuantos) { caras.push(...t); continue; }
    const k = cuantos === 1 ? largos.indexOf(true) : cuantos === 2 ? (largos.indexOf(false) + 1) % 3 : 0;
    const [a, b, d] = [t[k], t[(k + 1) % 3], t[(k + 2) % 3]], ab = mitad(a, b);
    if (cuantos === 1) porVer.push([a, ab, d], [ab, b, d]);
    else {
      const bd = mitad(b, d);
      if (cuantos === 2) porVer.push([a, ab, d], [ab, bd, d], [ab, b, bd]);
      else { const da = mitad(d, a); porVer.push([a, ab, da], [ab, b, bd], [da, bd, d], [ab, bd, da]); }
    }
  }
  const fina = new THREE.BufferGeometry();
  fina.setAttribute("position", new THREE.Float32BufferAttribute(p.flat(), 3));
  fina.setAttribute("normal", new THREE.Float32BufferAttribute(nn.flat(), 3));
  fina.setAttribute("uv", new THREE.Float32BufferAttribute(uu.flat(), 2));
  fina.setIndex(caras);
  for (const g of malla.geometry.groups) fina.addGroup(0, caras.length, g.materialIndex);
  return { geometria: fina, padres };
}

export function crearCapa(vrm) {
  let malla;
  vrm.scene.traverse((o) => { if (o.isSkinnedMesh && [o.material].flat().some((m) => TELA.test(m.name))) malla = o; });
  if (!malla) return null; // otro personaje, sin capa

  // El modelo repite los puntos en las costuras; para la tela, los que están en el mismo sitio son uno solo.
  const { geometria, padres } = afinar(malla), pos = geometria.attributes.position, nor = geometria.attributes.normal;
  const v = new THREE.Vector3(), de = new Int32Array(pos.count), muestra = [], vistos = new Map();
  const inicio = [];
  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i);
    const clave = [v.x, v.y, v.z].map((c) => Math.round(c * 1e4)).join();
    if (!vistos.has(clave)) { vistos.set(clave, muestra.length); muestra.push(i); inicio.push(v.x, v.y, v.z); }
    de[i] = vistos.get(clave);
  }
  const n = muestra.length, x = new Float32Array(inicio), antes = new Float32Array(inicio), normal = new Float32Array(n * 3);
  const caras = Array.from(geometria.index.array, (i) => de[i]);

  // Hilos entre puntos vecinos, y otros más flojos de un triángulo al de al lado para que no se arrugue como papel.
  const lados = new Map();
  for (let c = 0; c < caras.length; c += 3) for (let k = 0; k < 3; k++) {
    const a = caras[c + k], b = caras[c + (k + 1) % 3], clave = a < b ? a * n + b : b * n + a;
    if (a !== b) lados.set(clave, [...(lados.get(clave) ?? []), caras[c + (k + 2) % 3]]);
  }
  const hilos = [], dobleces = [];
  for (const [clave, puntas] of lados) {
    hilos.push([Math.floor(clave / n), clave % n]);
    if (puntas.length === 2 && puntas[0] !== puntas[1]) dobleces.push(puntas);
  }
  const tensos = hilos.length;
  hilos.push(...dobleces);
  const corte = Float32Array.from(inicio), echada = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const [px, py, pz] = [0, 1, 2].map((k) => inicio[i * 3 + k]);
    const cuanto = THREE.MathUtils.smoothstep(pz, 0, 0.05) * THREE.MathUtils.smoothstep(Math.abs(px), 0.09, 0.2);
    corte[i * 3 + 1] = py + (Math.max(py, 1.3) - py) * cuanto * CORTO;
    echada[i] = cuanto;
  }
  const lejos = (a, b) => Math.hypot(corte[a * 3] - corte[b * 3], corte[a * 3 + 1] - corte[b * 3 + 1], corte[a * 3 + 2] - corte[b * 3 + 2]);
  const ha = Int32Array.from(hilos, (h) => h[0]), hb = Int32Array.from(hilos, (h) => h[1]);
  const largo = Float32Array.from(hilos, (h) => lejos(h[0], h[1]));

  // Sujeta en el cuello y los broches; sobre los hombros se va soltando.
  const hueso = (nombre) => vrm.humanoid.getRawBoneNode(nombre);
  const cuello = hueso("neck").getWorldPosition(new THREE.Vector3());
  const sujeto = new Float32Array(n), libre = new Float32Array(n), sujetos = [];
  for (let i = 0; i < n; i++) {
    const d = Math.hypot(inicio[i * 3] - cuello.x, (inicio[i * 3 + 1] - cuello.y + 0.02) * 0.8, (inicio[i * 3 + 2] - cuello.z + 0.01) * 0.7);
    sujeto[i] = 1 - THREE.MathUtils.smoothstep(d, 0.108, 0.165);
    libre[i] = sujeto[i] > 0.99 ? 0 : 1;
    if (sujeto[i] > 0) sujetos.push(i);
  }
  const meta = new Float32Array(n * 3), metaAntes = new Float32Array(inicio);

  // Cada parte del cuerpo recuerda su sitio con los brazos en cruz: ahí es donde se mide si la tela se le metió.
  const partes = [];
  const parte = (nombre, datos) => {
    const h = hueso(nombre);
    if (h) partes.push({ h, reposo: h.matrixWorld.clone().invert(), ahora: new THREE.Matrix4(), antes: new THREE.Matrix4(), m: new Float32Array(16), ...datos });
  };
  for (const [nombre, cortes] of Object.entries(TORSO)) parte(nombre, { cortes });
  for (const lado of ["left", "right"]) for (const [desde, hasta, r0, r1] of BRAZO) {
    if (!hueso(lado + desde) || !hueso(lado + hasta)) continue;
    const a = hueso(lado + desde).getWorldPosition(new THREE.Vector3()), b = hueso(lado + hasta).getWorldPosition(new THREE.Vector3());
    parte(lado + desde, { x0: a.x, dx: b.x - a.x, y: a.y - 0.028, z: a.z - 0.024, r0, r1, s: Math.sign(a.x) });
  }

  const torso = partes[0];
  function empujar(p) {
    const { m } = p;
    for (let i = 0; i < n; i++) {
      const j = i * 3;
      if (!libre[i] || p.s && inicio[j] * p.s < 0) continue;
      const ax = x[j] - m[12], ay = x[j + 1] - m[13], az = x[j + 2] - m[14];
      // El giro se deshace con la misma matriz puesta al revés.
      const bx = ax * m[0] + ay * m[1] + az * m[2];
      let nx = 0, ny = 0, nz = 0;
      if (p.cortes) {
        const by = ax * m[4] + ay * m[5] + az * m[6], c = p.cortes;
        if (by < c[0][0] || by > c[2][0]) continue;
        const bz = ax * m[8] + ay * m[9] + az * m[10], k = by < c[1][0] ? 0 : 1, a = c[k], b = c[k + 1], t = (by - a[0]) / (b[0] - a[0]);
        const atras = a[2] + (b[2] - a[2]) * t, adelante = a[3] + (b[3] - a[3]) * t, centro = (atras + adelante) / 2;
        const rx = a[1] + (b[1] - a[1]) * t + HOLGURA, rz = (adelante - atras) / 2 + HOLGURA, qx = bx / rx, qz = (bz - centro) / rz, d = qx * qx + qz * qz;
        if (d >= 1 || d < 1e-6) continue;
        const f = 1 / Math.sqrt(d) - 1, arriba = p === torso ? c[2][0] - by : 1;
        if (arriba < Math.hypot(bx, bz - centro) * f) ny = arriba; // sobre los hombros: lo más corto es subir
        else { nx = bx * f; nz = (bz - centro) * f; }
      } else {
        const largo = (bx - p.x0) / p.dx, t = largo < 0 ? 0 : largo > 1 ? 1 : largo, r = p.r0 + (p.r1 - p.r0) * t + HOLGURA, ex = bx - p.x0 - p.dx * t;
        if (ex > r || ex < -r) continue;
        const ey = ax * m[4] + ay * m[5] + az * m[6] - p.y, ez = ax * m[8] + ay * m[9] + az * m[10] - p.z, d = ex * ex + ey * ey + ez * ez;
        if (d >= r * r || d < 1e-8) continue;
        const f = Math.min(1, EMPUJON / (r - Math.sqrt(d))) * (r / Math.sqrt(d) - 1);
        nx = ex * f; ny = ey * f; nz = ez * f;
      }
      const gx = nx * m[0] + ny * m[4] + nz * m[8], gy = nx * m[1] + ny * m[5] + nz * m[9], gz = nx * m[2] + ny * m[6] + nz * m[10];
      x[j] += gx; x[j + 1] += gy; x[j + 2] += gz;
      for (let k = j; k < j + 3; k++) antes[k] += (x[k] - antes[k]) * ROCE;
    }
  }

  function calcular(h, viaje, viento) {
    const { m } = torso, hh = h * h, queda = Math.exp(-FRENO * h);
    for (let i = 0; i < n; i++) {
      if (!libre[i]) continue;
      const j = i * 3;
      for (let k = j; k < j + 3; k++) {
        const vel = Math.max(-TOPE * h, Math.min(TOPE * h, (x[k] - antes[k]) * queda));
        antes[k] = x[k];
        x[k] += vel;
      }
      const atras = -echada[i] * ATRAS, fuera = echada[i] * (inicio[j] < 0 ? -FUERA : FUERA);
      x[j] += (viento.x + m[8] * atras + m[0] * fuera) * hh;
      x[j + 1] += (m[9] * atras + m[1] * fuera - PESO) * hh;
      x[j + 2] += (viento.z + m[10] * atras + m[2] * fuera) * hh;
    }
    for (const i of sujetos) for (let k = i * 3; k < i * 3 + 3; k++) {
      const sitio = metaAntes[k] + (meta[k] - metaAntes[k]) * viaje;
      x[k] += (sitio - x[k]) * (libre[i] ? sujeto[i] * sujeto[i] * 0.6 : 1);
    }
    for (const p of partes) for (let k = 0; k < 16; k++) p.m[k] = p.antes.elements[k] + (p.ahora.elements[k] - p.antes.elements[k]) * viaje;
    for (let vuelta = 0; vuelta < VUELTAS; vuelta++) {
      // Los dobleces, una sola vez; los hilos, siempre. La tela no se estira, pero sí se arruga.
      for (let c = 0; c < (vuelta ? tensos : ha.length); c++) {
        const ia = ha[c], ib = hb[c], peso = libre[ia] + libre[ib];
        if (!peso) continue;
        const a = ia * 3, b = ib * 3, dx = x[b] - x[a], dy = x[b + 1] - x[a + 1], dz = x[b + 2] - x[a + 2], d = Math.sqrt(dx * dx + dy * dy + dz * dz) + 1e-9;
        const f = (1 - largo[c] / d) / peso * (c >= tensos ? DOBLEZ : d < largo[c] ? ARRUGA : 1);
        if (libre[ia]) { x[a] += dx * f; x[a + 1] += dy * f; x[a + 2] += dz * f; }
        if (libre[ib]) { x[b] -= dx * f; x[b + 1] -= dy * f; x[b + 2] -= dz * f; }
      }
    }
    for (const p of partes) empujar(p);
  }

  function dibujar() {
    normal.fill(0);
    for (let c = 0; c < caras.length; c += 3) {
      const a = caras[c] * 3, b = caras[c + 1] * 3, d = caras[c + 2] * 3;
      const ux = x[b] - x[a], uy = x[b + 1] - x[a + 1], uz = x[b + 2] - x[a + 2], wx = x[d] - x[a], wy = x[d + 1] - x[a + 1], wz = x[d + 2] - x[a + 2];
      const nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx;
      for (const q of [a, b, d]) { normal[q] += nx; normal[q + 1] += ny; normal[q + 2] += nz; }
    }
    for (let i = 0; i < pos.count; i++) {
      const j = de[i] * 3, l = Math.hypot(normal[j], normal[j + 1], normal[j + 2]) || 1;
      pos.setXYZ(i, x[j], x[j + 1], x[j + 2]);
      nor.setXYZ(i, normal[j] / l, normal[j + 1] / l, normal[j + 2] / l);
    }
    pos.needsUpdate = nor.needsUpdate = true;
  }

  // Los puntos sujetos siguen al cuerpo, así que se leen del modelo original, que ya no se dibuja.
  function sitio(i, destino) {
    if (!padres[i]) return malla.getVertexPosition(i, destino).applyMatrix4(malla.matrixWorld);
    const otro = sitio(padres[i][1], new THREE.Vector3());
    return sitio(padres[i][0], destino).add(otro).multiplyScalar(0.5);
  }
  function leerCuerpo() {
    for (const p of partes) { p.antes.copy(p.ahora); p.ahora.multiplyMatrices(p.h.matrixWorld, p.reposo); }
    metaAntes.set(meta);
    for (const i of sujetos) {
      sitio(muestra[i], v);
      meta[i * 3] = v.x; meta[i * 3 + 1] = v.y; meta[i * 3 + 2] = v.z;
    }
  }
  leerCuerpo();
  leerCuerpo();

  const tela = new THREE.Mesh(geometria, malla.material);
  tela.frustumCulled = false;
  tela.renderOrder = malla.renderOrder;
  malla.visible = false;
  pos.setUsage(THREE.DynamicDrawUsage);
  nor.setUsage(THREE.DynamicDrawUsage);

  return {
    tela,
    // Con el cuerpo ya en su sitio: `viento` empuja la tela hacia un lado o hacia el frente.
    mover(dt, viento = { x: 0, z: 0 }) {
      leerCuerpo();
      const pasos = Math.min(8, Math.max(1, Math.round(dt / PASO)));
      for (let i = 1; i <= pasos; i++) calcular(dt / pasos, i / pasos, viento);
      dibujar();
    },
  };
}

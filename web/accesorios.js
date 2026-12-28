// Lo que se pone para acompañarlo: gafas al estudiar, un libro que flota al leer y vendas en las manos al entrenar.
import * as THREE from "./lib/three.module.js";
import { pintura } from "./fiesta.js";

const v = (...a) => new THREE.Vector3(...a);

function lienzo(ancho, alto, dibujar) {
  const c = Object.assign(document.createElement("canvas"), { width: ancho, height: alto });
  dibujar(c.getContext("2d"));
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

const soltar = (grupo) => {
  grupo.removeFromParent();
  grupo.traverse((o) => { o.geometry?.dispose(); [o.material ?? []].flat().forEach((m) => { m.map?.dispose(); m.dispose(); }); });
};

// ---------- Gafas ----------

// Dónde está dibujado cada ojo, con la cabeza derecha: el hueso queda mucho más adentro y más junto.
function medirOjos(vrm, cabeza, quieta) {
  const caja = new THREE.Box3(), p = v(), m = new THREE.Matrix4();
  vrm.scene.traverse((o) => {
    if (!o.isSkinnedMesh || !/EyeWhite|Eyeline/.test([o.material].flat()[0]?.name ?? "")) return;
    const pos = o.geometry.attributes.position;
    m.copy(quieta).multiply(o.skeleton.boneInverses[o.skeleton.bones.indexOf(cabeza)]);
    for (const i of o.geometry.index.array) {
      p.fromBufferAttribute(pos, i).applyMatrix4(m);
      if (p.x > 0) caja.expandByPoint(p);
    }
  });
  return caja;
}

function gafas({ vrm, cabeza, quieta, craneo }) {
  const e = craneo / 0.2, grupo = new THREE.Group(), montura = pintura(0x2a1d24, 0.6), metal = pintura(0xc79a52, 0.65);
  const ojo = medirOjos(vrm, cabeza, quieta);
  if (ojo.isEmpty()) return null;
  const separa = (ojo.min.x + ojo.max.x) / 2, ancho = Math.min((ojo.max.x - ojo.min.x) * 0.52, separa * 0.86), alto = Math.max((ojo.max.y - ojo.min.y) * 0.5, ancho * 0.76), radio = alto * 0.92;
  const marco = new THREE.Shape();
  marco.moveTo(-ancho + radio, -alto).lineTo(ancho - radio, -alto).quadraticCurveTo(ancho, -alto, ancho, -alto + radio).lineTo(ancho, alto - radio * 0.7)
    .quadraticCurveTo(ancho, alto, ancho - radio * 0.7, alto).lineTo(-ancho + radio * 0.7, alto).quadraticCurveTo(-ancho, alto, -ancho, alto - radio * 0.7)
    .lineTo(-ancho, -alto + radio).quadraticCurveTo(-ancho, -alto, -ancho + radio, -alto);
  const orilla = new THREE.CatmullRomCurve3(marco.getSpacedPoints(48).slice(0, -1).map((p) => v(p.x, p.y, 0)), true);
  const g = new THREE.TubeGeometry(orilla, 96, 0.00135 * e, 8, true), vidrio = new THREE.ShapeGeometry(marco, 12);
  const cristal = new THREE.MeshBasicMaterial({ color: 0xdfefff, transparent: true, opacity: 0.1, depthWrite: false });
  const brillo = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.34, depthWrite: false });
  for (const s of [-1, 1]) {
    const lado = new THREE.Group();
    lado.position.set(s * separa, 0, -0.004 * e);
    lado.rotation.y = s * 0.2; // sigue la curva de la cara
    const raya = new THREE.Mesh(new THREE.PlaneGeometry(ancho * 0.17, alto * 1.15), brillo);
    raya.position.set(ancho * 0.42, alto * 0.08, 0.0006 * e), raya.rotation.z = -0.5;
    lado.add(new THREE.Mesh(g, montura), new THREE.Mesh(vidrio, cristal), raya);
    grupo.add(lado);
    // La patilla va del borde a detrás de la oreja; el pelo la tapa casi toda.
    const x = s * (separa + ancho * 0.98), patilla = new THREE.CatmullRomCurve3([v(x, alto * 0.45, -0.012 * e), v(x + s * 0.007 * e, alto * 0.42, -0.04 * e), v(x + s * 0.008 * e, alto * 0.3, -0.085 * e), v(x, -alto * 0.5, -0.108 * e)]);
    grupo.add(new THREE.Mesh(new THREE.TubeGeometry(patilla, 24, 0.0014 * e, 6), metal));
  }
  const hueco = separa - ancho;
  grupo.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3([v(-hueco * 1.1, alto * 0.2, 0), v(0, alto * 0.36, 0.0035 * e), v(hueco * 1.1, alto * 0.2, 0)]), 16, 0.0015 * e, 8), metal));
  grupo.position.set(0, (ojo.min.y + ojo.max.y) / 2 - 0.002 * e, ojo.max.z + 0.009 * e);
  grupo.updateMatrix();
  grupo.applyMatrix4(quieta.clone().invert());
  cabeza.add(grupo);
  return { mover() {}, quitar: () => soltar(grupo) };
}

// ---------- Vendas ----------

const TELA = 512;
function tejido() {
  return lienzo(TELA, TELA, (x) => {
    x.fillStyle = "#f3ece2";
    x.fillRect(0, 0, TELA, TELA);
    const paso = TELA / 7;
    for (let i = -7; i < 9; i++) { // las vueltas, en diagonal, cada una con su sombra
      x.beginPath();
      x.moveTo(0, i * paso), x.lineTo(TELA, i * paso + paso), x.lineTo(TELA, i * paso + paso * 1.22), x.lineTo(0, i * paso + paso * 0.22);
      x.fillStyle = "#cdbfae", x.fill();
      x.beginPath(), x.moveTo(0, i * paso), x.lineTo(TELA, i * paso + paso), x.lineWidth = 5, x.strokeStyle = "#a8978a", x.stroke();
    }
  });
}

// Una copia de la muñeca y la palma, un poco más gruesa y con los mismos huesos: se dobla con la mano.
function vendas({ vrm, alto }) {
  // De todas las mallas, la que cubre las manos: en este modelo son los guantes.
  let mano = null, mas = 0;
  vrm.scene.traverse((o) => {
    if (!o.isSkinnedMesh) return;
    const i = o.skeleton.bones.indexOf(vrm.humanoid.getRawBoneNode("leftHand")), { skinIndex: hs, skinWeight: ws } = o.geometry.attributes;
    const usados = new Set(o.geometry.index.array);
    let n = 0;
    for (const j of usados) for (let k = 0; k < 4; k++) if (hs.getComponent(j, k) === i && ws.getComponent(j, k) > 0.4) n++;
    if (n > mas) [mano, mas] = [o, n];
  });
  const hueso = (n) => vrm.humanoid.getRawBoneNode(n), hechas = [], material = pintura(0xffffff, 0.8, { map: tejido() });
  material.shadeMultiplyTexture = material.map;
  vrm.scene.traverse((o) => {
    if (o !== mano) return;
    const { position: pos, normal: nor, skinIndex: hs, skinWeight: ws } = o.geometry.attributes, indice = o.geometry.index.array;
    // En la postura con que viene la malla, que no depende de cómo esté parada ahora.
    const quieto = (n) => { const i = o.skeleton.bones.indexOf(hueso(n)); return i < 0 ? null : v().setFromMatrixPosition(o.skeleton.boneInverses[i].clone().invert()); };
    for (const lado of ["left", "right"]) {
      const codo = quieto(`${lado}LowerArm`), muneca = quieto(`${lado}Hand`), nudillo = quieto(`${lado}MiddleProximal`);
      if (!codo || !muneca || !nudillo) continue;
      const brazo = muneca.clone().sub(codo), antebrazo = brazo.length(), palma = nudillo.distanceTo(muneca), eje = brazo.normalize();
      const desde = -antebrazo * 0.34, hasta = palma * 0.96, arriba = v(0, 1, 0).addScaledVector(eje, -eje.y).normalize(), otro = v().crossVectors(eje, arriba);
      const deEse = new Set(o.skeleton.bones.map((b, i) => [b, i]).filter(([b]) => [hueso(`${lado}Hand`), hueso(`${lado}LowerArm`), hueso(`${lado}ThumbMetacarpal`)].includes(b) || b.parent === hueso(`${lado}LowerArm`)).map(([, i]) => i));
      const p = v(), n = v(), vale = new Map();
      const mirar = (i) => {
        if (vale.has(i)) return vale.get(i);
        let suyo = 0;
        for (let k = 0; k < 4; k++) if (deEse.has(hs.getComponent(i, k))) suyo += ws.getComponent(i, k);
        p.fromBufferAttribute(pos, i).sub(muneca);
        const s = p.dot(eje);
        const r = suyo > 0.3 && s > desde - 0.02 && s < hasta + 0.02 ? { s, a: Math.atan2(p.dot(otro), p.dot(arriba)) } : null;
        vale.set(i, r);
        return r;
      };
      const P = [], U = [], I = [], W = [], N = [];
      for (let t = 0; t < indice.length; t += 3) {
        const c = [indice[t], indice[t + 1], indice[t + 2]], m = c.map(mirar);
        if (m.some((x) => !x)) continue;
        if (m.every((x) => x.s > hasta) || m.every((x) => x.s < desde)) continue;
        const giros = m.map((x) => x.a / (2 * Math.PI));
        const tope = Math.max(...giros);
        c.forEach((i, k) => {
          // Lo que se pasa de la orilla se recoge hasta ella: así la venda termina derecha y no a dientes.
          const corre = THREE.MathUtils.clamp(m[k].s, desde, hasta) - m[k].s;
          n.fromBufferAttribute(nor, i), p.fromBufferAttribute(pos, i).addScaledVector(n, alto * 0.0016).addScaledVector(eje, corre);
          P.push(p.x, p.y, p.z), N.push(n.x, n.y, n.z);
          U.push(tope - giros[k] > 0.5 ? giros[k] + 1 : giros[k], (m[k].s + corre - desde) / (hasta - desde));
          for (let q = 0; q < 4; q++) I.push(hs.getComponent(i, q)), W.push(ws.getComponent(i, q));
        });
      }
      if (!P.length) continue;
      const g = new THREE.BufferGeometry();
      for (const [nombre, datos, de] of [["position", P, 3], ["normal", N, 3], ["uv", U, 2], ["skinWeight", W, 4]]) g.setAttribute(nombre, new THREE.Float32BufferAttribute(datos, de));
      g.setAttribute("skinIndex", new THREE.Uint16BufferAttribute(I, 4));
      const malla = new THREE.SkinnedMesh(g, material);
      malla.frustumCulled = false;
      malla.bind(o.skeleton, o.bindMatrix);
      o.parent.add(malla);
      hechas.push(malla);
    }
  });
  material.map.wrapS = THREE.RepeatWrapping;
  return { mover() {}, quitar() { hechas.forEach((m) => { m.removeFromParent(); m.geometry.dispose(); }); material.map.dispose(); material.dispose(); } };
}

// ---------- El libro ----------

const RENGLONES = () => lienzo(256, 340, (x) => {
  x.fillStyle = "#f6ecd9", x.fillRect(0, 0, 256, 340);
  x.fillStyle = "#b9a78f";
  for (let i = 0; i < 17; i++) x.fillRect(28, 34 + i * 16, i % 6 === 5 ? 110 : 200 - (i * 37) % 22, 4);
});
const TAPA = () => lienzo(256, 340, (x) => {
  x.fillStyle = "#5d1f33", x.fillRect(0, 0, 256, 340);
  x.strokeStyle = "#d9a94e", x.lineWidth = 6, x.strokeRect(20, 20, 216, 300);
  x.lineWidth = 2, x.strokeRect(32, 32, 192, 276);
  x.translate(128, 170), x.fillStyle = "#d9a94e";
  for (let i = 0; i < 6; i++) { x.rotate(Math.PI / 3); x.beginPath(); x.ellipse(0, -30, 13, 26, 0, 0, 7); x.fill(); } // su flor
  x.fillStyle = "#5d1f33", x.beginPath(), x.arc(0, 0, 12, 0, 7), x.fill();
});

// Una hoja que se curva desde el lomo. `abre`: 0 hacia la derecha, 1 hacia la izquierda.
function hoja(ancho, alto, material, comba) {
  const g = new THREE.PlaneGeometry(1, alto, 12, 1), malla = new THREE.Mesh(g, material), uv = g.attributes.uv;
  malla.abrir = (abre, alza = 0) => {
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const s = uv.getX(i), a = Math.PI * abre, curva = comba * Math.sin(Math.PI * Math.min(1, s * 1.15)) * (1 - 0.4 * Math.sin(a));
      const doble = Math.sin(a) * 0.5 * s; // al pasar, la punta se queda atrás
      p.setX(i, Math.cos(a + doble * Math.cos(a)) * s * ancho);
      p.setZ(i, Math.sin(a) * s * ancho * 0.92 + curva + alza);
    }
    p.needsUpdate = true;
    g.computeVertexNormals();
  };
  return malla;
}

function libro({ escena, vrm, alto, quieto }) {
  const e = alto / 1.58, w = 0.098 * e, h = 0.142 * e, grupo = new THREE.Group(), dentro = new THREE.Group();
  const papel = pintura(0xffffff, 0.82, { map: RENGLONES() }), tapa = pintura(0xffffff, 0.6, { map: TAPA() }), canto = pintura(0xeadcc3, 0.75);
  papel.shadeMultiplyTexture = papel.map, tapa.shadeMultiplyTexture = tapa.map;
  for (const s of [0, 1]) {
    const cubierta = hoja(w * 1.05, h * 1.06, tapa, 0), bloque = hoja(w, h, papel, 0.013 * e), borde = new THREE.Mesh(new THREE.BoxGeometry(w * 0.96, h * 0.985, 0.007 * e), canto);
    cubierta.abrir(s, -0.0085 * e), bloque.abrir(s, 0.001 * e);
    borde.position.set((s ? -1 : 1) * w * 0.49, 0, -0.0035 * e);
    dentro.add(cubierta, bloque, borde);
  }
  const suelta = hoja(w, h, papel, 0.013 * e);
  suelta.visible = false;
  dentro.add(suelta);
  grupo.add(dentro);
  grupo.traverse((o) => { o.frustumCulled = false; });
  escena.add(grupo);
  const pecho = vrm.humanoid.getRawBoneNode("chest") ?? vrm.humanoid.getRawBoneNode("spine"), cadera = vrm.humanoid.getRawBoneNode("hips"), meta = v(), donde = v();
  let pasa = -1, falta = 5, nace = 0, listo = false;
  return {
    lee: true,
    mover(dt, t, sentada) {
      (sentada ? cadera : pecho).getWorldPosition(meta);
      meta.add(sentada ? v(0, 0.13 * e, 0.3 * e) : v(0, -0.1 * e, 0.27 * e));
      if (!listo) donde.copy(meta), listo = true;
      donde.lerp(meta, 1 - Math.exp(-4 * dt)); // la sigue con un poco de pereza
      const vida = quieto ? 0 : 1;
      nace = Math.min(1, nace + dt * 1.6);
      grupo.position.copy(donde).y += Math.sin(t * 1.15) * 0.007 * e * vida;
      grupo.scale.setScalar(1 - (1 - nace) ** 3);
      // Las hojas miran hacia ella y un poco hacia arriba: desde fuera se ve la tapa y el filo de las páginas.
      grupo.rotation.set(-2.2 + Math.sin(t * 0.9) * 0.02 * vida, Math.sin(t * 0.7) * 0.04 * vida, Math.PI + Math.sin(t * 0.8) * 0.025 * vida);
      if (pasa < 0 && (falta -= dt) <= 0) pasa = 0, suelta.visible = true;
      if (pasa >= 0) {
        pasa += dt / 0.85;
        if (pasa >= 1) pasa = -1, falta = 9 + Math.random() * 12, suelta.visible = false;
        else suelta.abrir(pasa * pasa * (3 - 2 * pasa), 0.002 * e);
      }
    },
    quitar: () => soltar(grupo),
  };
}


// ---------- La caja de lo que se descarga ----------

const CARTON = (flecha) => lienzo(256, 256, (c) => {
  c.fillStyle = "#c99a63"; c.fillRect(0, 0, 256, 256);
  c.fillStyle = "#e6cf9f"; c.fillRect(112, 0, 32, 256); // la cinta
  if (!flecha) return;
  c.fillStyle = "#fff6e6"; c.beginPath(); c.roundRect(58, 62, 140, 132, 22); c.fill();
  c.strokeStyle = "#d8344f"; c.lineWidth = 17; c.lineCap = c.lineJoin = "round";
  c.beginPath(); c.moveTo(128, 88); c.lineTo(128, 146); c.moveTo(101, 121); c.lineTo(128, 148); c.lineTo(155, 121); c.moveTo(98, 171); c.lineTo(158, 171); c.stroke();
});

function caja({ escena, vrm, alto, quieto }) {
  const e = alto / 1.58, h = 0.135 * e, [frente, resto] = [true, false].map((f) => {
    const map = CARTON(f), m = pintura(0xffffff, 0.72, { map });
    m.shadeMultiplyTexture = map;
    return m;
  });
  const grupo = new THREE.Mesh(new THREE.BoxGeometry(0.19 * e, h, 0.135 * e), [resto, resto, resto, resto, frente, resto]);
  grupo.frustumCulled = false;
  escena.add(grupo);
  const manos = ["leftHand", "rightHand"].map((n) => vrm.humanoid.getRawBoneNode(n)), pecho = vrm.humanoid.getRawBoneNode("chest") ?? vrm.humanoid.getRawBoneNode("spine");
  const a = v(), b = v(), c = v(), donde = v();
  let nace = 0, listo = false;
  return {
    mover(dt, t) { // entre las dos manos, con un poco de pereza
      manos[0].getWorldPosition(a), manos[1].getWorldPosition(b);
      pecho.getWorldPosition(c).add(new THREE.Vector3(0, -0.1 * e, 0.24 * e));
      const suelta = THREE.MathUtils.smoothstep(a.distanceTo(b) / e, 0.26, 0.42); // con una mano en otra cosa, se queda flotando delante
      a.add(b).multiplyScalar(0.5).add(b.set(0, h * 0.62, 0.05 * e)).lerp(c, suelta);
      if (!listo) donde.copy(a), listo = true;
      donde.lerp(a, 1 - Math.exp(-9 * dt));
      nace = Math.min(1, nace + dt * 2);
      grupo.position.copy(donde).y += quieto ? 0 : Math.abs(Math.sin(t * 2.2)) * 0.006 * e;
      grupo.scale.setScalar(1 - (1 - nace) ** 3);
      grupo.rotation.set(0.1, quieto ? 0 : Math.sin(t * 0.9) * 0.05, 0);
    },
    quitar: () => soltar(grupo),
  };
}

const COSAS = { gafas, vendas, libro, caja };
export const crearAccesorio = (cual, con) => COSAS[cual]?.(con) ?? null;

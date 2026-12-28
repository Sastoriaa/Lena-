// Lo que se pone en fechas especiales y lo que cae a su alrededor. Todo está dibujado aquí, con formas simples.
import * as THREE from "./lib/three.module.js";
import { MToonMaterial } from "./lib/three-vrm.js";

const ROJO = 0xc4283a, PELUSA = 0xfbf4ee;
const MORADO = 0x3a2a52, DORADO = 0xe3b04b;
const CONFETI = [0xff4d6d, 0xffc857, 0x5bc0eb, 0x9bde7e, 0xf6eff0, 0xb48cf2].map((c) => new THREE.Color(c));

// El mismo tipo de sombreado que usa el modelo, para que no parezca pegado encima.
export function pintura(color, sombra = 0.62, opciones = {}) {
  const c = new THREE.Color(color);
  const m = new MToonMaterial({
    color: c, shadeColorFactor: c.clone().multiply(new THREE.Color(sombra, sombra * 0.88, sombra * 0.98)),
    shadingToonyFactor: 0.72, shadingShiftFactor: -0.12, giEqualizationFactor: 0.9, ...opciones,
  });
  m.side = THREE.DoubleSide;
  return m;
}

// Un tubo que sigue una curva y se puede volver a doblar en cada cuadro. `ancho(s)`: su radio de la base (0) a la punta (1).
function capucha(ancho, material, { largo = 22, vuelta = 30, fondo = 1.16 } = {}) {
  const g = new THREE.BufferGeometry(), pos = new Float32Array((largo + 1) * (vuelta + 1) * 3), uv = [], caras = [];
  for (let i = 0; i <= largo; i++) for (let j = 0; j <= vuelta; j++) {
    uv.push(j / vuelta, i / largo);
    if (i < largo && j < vuelta) {
      const a = i * (vuelta + 1) + j, b = a + vuelta + 1;
      caras.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(caras);
  const malla = new THREE.Mesh(g, material), c = new THREE.Vector3(), t = new THREE.Vector3(), antes = new THREE.Vector3();
  const x = new THREE.Vector3(), z = new THREE.Vector3(), giro = new THREE.Quaternion();
  malla.doblar = (puntos) => {
    const curva = new THREE.CatmullRomCurve3(puntos, false, "centripetal");
    x.set(1, 0, 0), z.set(0, 0, 1), antes.set(0, 1, 0);
    for (let i = 0; i <= largo; i++) {
      const s = i / largo, r = ancho(s);
      curva.getPoint(s, c);
      if (i) {
        giro.setFromUnitVectors(antes, curva.getTangent(s, t));
        x.applyQuaternion(giro), z.applyQuaternion(giro), antes.copy(t);
      }
      for (let j = 0; j <= vuelta; j++) {
        const a = j / vuelta * Math.PI * 2, f = 1 + (fondo - 1) * (1 - s), k = (i * (vuelta + 1) + j) * 3;
        for (let e = 0; e < 3; e++) pos[k + e] = c.getComponent(e) + r * (Math.cos(a) * x.getComponent(e) + Math.sin(a) * f * z.getComponent(e));
      }
    }
    g.attributes.position.needsUpdate = true;
    g.computeVertexNormals();
    // La costura: el primer punto y el último de cada vuelta son el mismo.
    const n = g.attributes.normal;
    for (let i = 0; i <= largo; i++) {
      const a = i * (vuelta + 1), b = a + vuelta;
      t.set(n.getX(a) + n.getX(b), n.getY(a) + n.getY(b), n.getZ(a) + n.getZ(b)).normalize();
      n.setXYZ(a, t.x, t.y, t.z), n.setXYZ(b, t.x, t.y, t.z);
    }
  };
  return malla;
}

// Deforma una figura para que se vea mullida.
function mullida(g, cuanto) {
  const p = g.attributes.position, n = g.attributes.normal;
  for (let i = 0; i < p.count; i++) {
    const [x, y, z] = [p.getX(i), p.getY(i), p.getZ(i)];
    const k = cuanto * (Math.sin(x * 210 + z * 90) * Math.sin(y * 260 + x * 40) + Math.sin(z * 230 - x * 120) * 0.8);
    p.setXYZ(i, x + n.getX(i) * k, y + n.getY(i) * k, z + n.getZ(i) * k);
  }
  g.computeVertexNormals();
  return g;
}

function aro(radio, grueso, material, fondo = 1.16, blando = 0) {
  const g = new THREE.TorusGeometry(radio, grueso, 14, 72);
  g.rotateX(Math.PI / 2);
  g.scale(1, 1, fondo);
  g.computeVertexNormals();
  return new THREE.Mesh(blando ? mullida(g, blando) : g, material);
}

const v = (...a) => new THREE.Vector3(...a);

const GORROS = {
  navidad() {
    const grupo = new THREE.Group(), tela = pintura(ROJO, 0.55), pelusa = pintura(PELUSA, 0.8);
    const cono = capucha((s) => 0.099 * (1 - s) ** 0.8 + 0.011 + 0.0035 * Math.sin(s * 15) * s, tela);
    const pompon = new THREE.Mesh(mullida(new THREE.IcosahedronGeometry(0.026, 5), 0.0016), pelusa);
    grupo.add(cono, aro(0.103, 0.0185, pelusa, 1.16, 0.0014), pompon);
    // La punta cuelga hacia un lado y se queda atrás cuando mueve la cabeza.
    return { grupo, colgar(x, y, z) {
      const punta = v(0.142 + x, 0.012 + y, 0.03 + z);
      cono.doblar([v(0, -0.004, 0), v(0.004, 0.05, -0.008), v(0.04 + x * 0.2, 0.092, -0.008), v(0.1 + x * 0.6, 0.078 + y * 0.5, 0.012 + z * 0.5), punta]);
      pompon.position.copy(punta).add(v(0.004, -0.014, 0));
    } };
  },
  bruja() {
    const grupo = new THREE.Group(), tela = pintura(MORADO, 0.55), cinta = pintura(0xd9772b, 0.62), hebilla = pintura(DORADO, 0.7);
    const cono = capucha((s) => 0.094 * (1 - s) ** 0.9 + 0.006 + 0.004 * Math.sin(s * 13) * s, tela);
    const perfil = [[0.086, 0.004], [0.114, 0], [0.14, -0.005], [0.166, -0.004], [0.184, 0.002], [0.185, 0.005], [0.166, 0], [0.14, -0.001], [0.114, 0.005], [0.086, 0.011]];
    const g = new THREE.LatheGeometry(perfil.map(([x, y]) => new THREE.Vector2(x, y)), 64), p = g.attributes.position;
    for (let i = 0; i < p.count; i++) { // el ala, algo ondulada
      const a = Math.atan2(p.getZ(i), p.getX(i)), r = Math.hypot(p.getX(i), p.getZ(i));
      p.setY(i, p.getY(i) + (r - 0.094) * 0.13 * Math.sin(a * 3 + 0.6));
    }
    g.scale(1, 1, 1.13);
    g.computeVertexNormals();
    cinta.side = THREE.FrontSide; // que no se asome por debajo del ala
    const banda = capucha((s) => 0.0975 - s * 0.0075, cinta, { largo: 3 });
    banda.doblar([v(0, 0.014, 0), v(0, 0.024, -0.001), v(0, 0.034, -0.002)]);
    const marco = new THREE.Mesh(new THREE.TorusGeometry(0.0125, 0.0028, 8, 4), hebilla);
    marco.rotation.set(-0.16, 0, Math.PI / 4), marco.position.set(0, 0.024, 0.1065);
    grupo.add(cono, new THREE.Mesh(g, tela), banda, marco);
    return { grupo, colgar(x, y, z) {
      cono.doblar([v(0, 0, 0), v(0, 0.05, -0.004), v(0.012 + x * 0.2, 0.093, -0.012), v(0.05 + x * 0.5, 0.112 + y * 0.3, -0.018 + z * 0.3), v(0.086 + x, 0.098 + y, -0.014 + z)]);
    } };
  },
  ano_nuevo: () => cucurucho("#221d2e", "#e3b04b", DORADO, "estrellas"),
  cumple: () => cucurucho("#ff6b88", "#fff3f0", 0xffd166, "rayas"),
};

function cucurucho(fondo, adorno, pompon, dibujo) {
  const lienzo = Object.assign(document.createElement("canvas"), { width: 512, height: 256 }), x = lienzo.getContext("2d");
  x.fillStyle = fondo, x.fillRect(0, 0, 512, 256), x.fillStyle = adorno;
  if (dibujo === "rayas") for (let i = -4; i < 12; i++) {
    x.beginPath(), x.moveTo(i * 64, 256), x.lineTo(i * 64 + 30, 256), x.lineTo(i * 64 + 286, 0), x.lineTo(i * 64 + 256, 0), x.fill();
  } else for (let i = 0; i < 26; i++) {
    const cx = (i * 137) % 512, cy = 26 + (i * 71) % 220, r = 9 + i % 3 * 5;
    x.beginPath();
    for (let k = 0; k < 10; k++) { const a = k * Math.PI / 5 - Math.PI / 2, l = k % 2 ? r * 0.42 : r; x.lineTo(cx + Math.cos(a) * l, cy + Math.sin(a) * l * 1.2); }
    x.fill();
  }
  const mapa = new THREE.CanvasTexture(lienzo);
  mapa.colorSpace = THREE.SRGBColorSpace;
  const papel = pintura(0xffffff, 0.66, { map: mapa, shadeMultiplyTexture: mapa }), brillo = pintura(pompon, 0.75);
  const grupo = new THREE.Group(), cono = capucha((s) => 0.05 * (1 - s) + 0.002, papel, { largo: 10, fondo: 1 });
  cono.doblar([v(0, 0, 0), v(0, 0.05, 0), v(0, 0.112, 0)]);
  const bola = new THREE.Mesh(mullida(new THREE.IcosahedronGeometry(0.0165, 4), 0.0016), brillo);
  bola.position.y = 0.114;
  const dentro = new THREE.Group();
  dentro.add(cono, aro(0.05, 0.0055, brillo, 1, 0.0008), bola);
  dentro.position.set(0.034, 0.05, 0.012), dentro.rotation.set(0.1, 0, -0.34); // ladeado, como se queda siempre
  grupo.add(dentro);
  return { grupo, colgar() {} };
}

// El gorro ya puesto en la cabeza. `quieta`: dónde estaba ese hueso con ella derecha; `alto`: de ahí a la coronilla.
export function crearGorro(cual, cabeza, quieta, alto) {
  const gorro = GORROS[cual]?.();
  if (!gorro) return null;
  const { grupo, colgar } = gorro, escala = alto / 0.2;
  grupo.traverse((o) => { o.frustumCulled = false; });
  grupo.position.setFromMatrixPosition(quieta).add(v(0, cual === "bruja" ? 0.166 : 0.134, cual === "bruja" ? -0.028 : -0.03).multiplyScalar(escala));
  grupo.rotation.set(-0.2, 0, cual === "navidad" ? -0.05 : 0); // más alto por delante, para no taparle el flequillo
  grupo.scale.setScalar(escala);
  grupo.updateMatrix();
  grupo.applyMatrix4(quieta.clone().invert());
  cabeza.add(grupo);
  colgar(0, 0, 0);
  // La punta es un peso colgado: se queda atrás, se pasa y vuelve.
  const antes = v(), ahora = v(), rapidez = v(), previa = v(), tira = v(), x = v(), vel = v(), q = new THREE.Quaternion();
  let listo = false;
  return {
    mover(dt) {
      grupo.localToWorld(ahora.set(0.1, 0.06, 0));
      if (!listo) antes.copy(ahora), listo = true;
      rapidez.copy(ahora).sub(antes).divideScalar(dt);
      tira.copy(rapidez).sub(previa).divideScalar(dt).clampLength(0, 14);
      antes.copy(ahora), previa.copy(rapidez);
      grupo.getWorldQuaternion(q).invert();
      tira.applyQuaternion(q).multiplyScalar(-1);
      for (const e of ["x", "y", "z"]) {
        vel[e] += (tira[e] * 0.9 - 170 * x[e] - 9 * vel[e]) * Math.min(dt, 0.04);
        x[e] = THREE.MathUtils.clamp(x[e] + vel[e] * Math.min(dt, 0.04), -0.035, 0.035);
      }
      colgar(x.x, x.y, x.z);
    },
    quitar() { grupo.removeFromParent(); grupo.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); }); },
  };
}

// Nieve, confeti o corazones: unos pasan por delante de ella y otros por detrás. Se encogen al acercarse al borde, para
// que no se note dónde termina su ventana.
export function crearLluvia(cual, alto, suelo) {
  const N = { nieve: 34, confeti: 90, corazones: 9 }[cual];
  if (!N) return null;
  let g;
  if (cual === "nieve") g = new THREE.CircleGeometry(1, 14);
  else if (cual === "confeti") g = new THREE.PlaneGeometry(1.5, 1);
  else {
    const f = new THREE.Shape();
    f.moveTo(0, -1).bezierCurveTo(-0.35, -0.6, -1.15, -0.15, -1.1, 0.42).bezierCurveTo(-1.05, 0.95, -0.3, 1.05, 0, 0.5);
    f.bezierCurveTo(0.3, 1.05, 1.05, 0.95, 1.1, 0.42).bezierCurveTo(1.15, -0.15, 0.35, -0.6, 0, -1);
    g = new THREE.ShapeGeometry(f, 10);
  }
  const material = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }), malla = new THREE.InstancedMesh(g, material, N);
  malla.frustumCulled = false;
  const azar = (a, b) => a + Math.random() * (b - a), ancho = alto * 0.31, techo = suelo + alto * 1.03, piso = suelo + alto * 0.02;
  const nace = (o, desde) => Object.assign(o, {
    x: azar(-ancho, ancho), y: desde ?? azar(piso, techo), z: Math.random() < 0.5 ? azar(0.22, 0.6) : azar(-0.6, -0.25),
    fase: azar(0, 6.3), cae: azar(0.8, 1.2), tam: azar(0.6, 1.3), gira: [azar(-5, 5), azar(-5, 5), azar(-3, 3)], vivo: true,
  });
  const cosas = Array.from({ length: N }, () => ({ vivo: false })), o = new THREE.Object3D();
  cosas.forEach((c, i) => {
    malla.setColorAt(i, cual === "nieve" ? new THREE.Color(i % 4 ? 0xffffff : 0xdfeaf7) : cual === "corazones" ? new THREE.Color(i % 3 ? 0xff4d6d : 0xff8fa3) : CONFETI[i % CONFETI.length]);
    if (cual === "nieve") nace(c);
  });
  let fuerza = cual === "nieve" ? 1 : 0, proximo = 3; // los corazones salen a ratos
  return {
    malla,
    // Suelta el confeti, que es de una sola vez: cae y se acaba.
    soltar() {
      if (cual === "confeti") for (const c of cosas) nace(c, techo + azar(-0.05, 0.75) * alto * 0.5);
      if (cual === "corazones") proximo = 0;
    },
    mover(dt, t) {
      if (cual === "corazones" && (proximo -= dt) <= 0) {
        const libre = cosas.find((c) => !c.vivo);
        if (libre) nace(libre, piso + alto * azar(0.15, 0.5)), libre.x = Math.sign(libre.x) * azar(0.5, 0.95) * ancho, libre.nacio = t;
        fuerza = (fuerza + 1) % 6;
        proximo = fuerza ? azar(0.3, 0.9) : azar(25, 50);
      }
      cosas.forEach((c, i) => {
        o.scale.setScalar(0);
        if (c.vivo) {
          let tam;
          if (cual === "nieve") {
            c.y -= 0.105 * c.cae * dt * alto / 1.58;
            c.x += Math.sin(t * 0.7 + c.fase) * 0.022 * dt;
            tam = 0.0062 * c.tam;
          } else if (cual === "confeti") {
            c.y -= 0.34 * c.cae * dt;
            c.x += Math.sin(t * 2.2 + c.fase) * 0.09 * dt;
            o.rotation.set(c.fase + t * c.gira[0], t * c.gira[1], c.fase + t * c.gira[2]);
            tam = 0.0115 * c.tam;
          } else {
            c.y += 0.13 * c.cae * dt;
            c.x += Math.sin(t * 1.6 + c.fase) * 0.03 * dt;
            o.rotation.set(0, 0, Math.sin(t * 1.3 + c.fase) * 0.25);
            tam = 0.019 * c.tam * Math.min(1, (t - c.nacio) * 2.5);
          }
          if (c.y < piso || c.y > techo && cual === "corazones") {
            c.vivo = false;
            if (cual === "nieve") nace(c, techo);
          }
          const borde = Math.min(1, Math.max(0, (ancho * 1.12 - Math.abs(c.x)) / (ancho * 0.25))) * Math.min(1, Math.max(0, (c.y - piso) / (alto * 0.12))) * Math.min(1, Math.max(0, (techo - c.y) / (alto * 0.1)));
          o.position.set(c.x, c.y, c.z);
          o.scale.setScalar(Math.max(0, tam * borde));
        }
        o.updateMatrix();
        malla.setMatrixAt(i, o.matrix);
      });
      malla.instanceMatrix.needsUpdate = true;
    },
    quitar() { malla.removeFromParent(); g.dispose(); material.dispose(); malla.dispose(); },
  };
}

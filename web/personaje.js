// El personaje 3D: respira, parpadea, sigue el cursor, y reacciona a lo que pasa y a que la toquen.
import * as THREE from "./lib/three.module.js";
import { GLTFLoader } from "./lib/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils } from "./lib/three-vrm.js";
import { crearCapa, TORSO } from "./capa.js";
import { crearGorro, crearLluvia } from "./fiesta.js";
import { crearAccesorio } from "./accesorios.js";

const quieto = matchMedia("(prefers-reduced-motion: reduce)");
const CUADRO = 1000 / 30; // 30 por segundo: se ve fluido y deja libre la gráfica para otras cosas

// Giro de cada hueso en radianes [x, y, z, torsión]. En reposo los brazos bajan desde la pose en T.
const BASE = {
  leftUpperArm: [0.1, 0, -1.25], rightUpperArm: [0.1, 0, 1.25],
  leftLowerArm: [0, -0.25, -0.1], rightLowerArm: [0, 0.25, 0.1],
  leftHand: [0, 0, 0.08], rightHand: [0, 0, -0.08], leftShoulder: [0, 0, 0], rightShoulder: [0, 0, 0],
  hips: [0, 0, 0], spine: [0, 0, 0], chest: [0, 0, 0], neck: [0, 0, 0], head: [0, 0, 0],
  leftUpperLeg: [0, 0, 0], rightUpperLeg: [0, 0, 0], leftLowerLeg: [0, 0, 0], rightLowerLeg: [0, 0, 0],
  leftFoot: [0, 0, 0], rightFoot: [0, 0, 0],
};
// Cuánto se dobla cada dedo, del pulgar al meñique, y cuánto se separan entre sí.
const DEDOS = ["Thumb", "Index", "Middle", "Ring", "Little"];
const MANOS = {
  suelta: [0.3, 0.26, 0.4, 0.5, 0.56, 0.04],
  posada: [0.25, 0.2, 0.26, 0.32, 0.42, 0.05],
  abierta: [0.05, 0.06, 0.16, 0.24, 0.3, 0.1],
  saludo: [0, 0.03, 0.05, 0.1, 0.16, 0.16],
  menton: [0.35, 0.3, 0.95, 1.1, 1.15, 0],
  recogida: [0.5, 0.7, 0.85, 0.95, 1, 0],
  senala: [0.55, 0, 1.35, 1.45, 1.5, 0],
};

// Cada brazo: giro del hombro, cuánto dobla el codo, torsión del antebrazo y giro de la muñeca. Están calculados para
// que la mano llegue a un sitio concreto (el mentón, el regazo…), no puestos a ojo.
const izq = (hombro, codo, torsion, muneca) => ({ leftUpperArm: hombro, leftLowerArm: [0, codo, 0, torsion], leftHand: muneca });
const der = (hombro, codo, torsion, muneca) => ({ rightUpperArm: hombro, rightLowerArm: [0, codo, 0, torsion], rightHand: muneca });
const JUNTAS = { ...der([0.03, 1.04, 1.17], 0.7, 0, [0.11, 0.33, 0.38]), ...izq([-0.07, -0.94, -1.24], -0.68, 0.13, [0, -0.34, -0.48]), manos: ["posada", "posada"] };
const REGAZO = { ...der([0, 0.99, 1], 1.19, 0, [0.69, 0.06, 0]), ...izq([0.17, -0.79, -0.75], -1.36, 0.32, [0.34, -0.35, -0.08]), manos: ["posada", "posada"] };
const CRUZADOS = { ...der([0.04, 1.18, 0.95], 1.58, -0.27, [-0.11, 0.28, 0.43]), ...izq([-0.22, -1.1, -1.16], -1.53, -0.23, [-0.19, -0.2, -0.51]), manos: ["posada", "recogida"] };
const BOCA = der([-0.62, 0.34, 1.36], 2.27, -0.79, [-0.45, -0.34, 0.23]), BARRIGA = izq([0.35, -0.86, -0.81], -1.56, -0.24, [-0.23, -0.21, -0.65]);
const PELO = der([-0.96, 0, 0.66], 2.29, -0.74, [-0.45, 0.35, -0.04]);
const OFRECE_D = der([-0.33, 0.04, 1.2], 1.29, -0.35, [-0.85, 0.17, -0.07]);
const CARGA = { ...der([-0.12, 0.45, 1.15], 1.4, -0.35, [-0.6, 0.1, 0]), ...izq([-0.12, -0.45, -1.15], -1.4, -0.35, [-0.6, -0.1, 0]), manos: ["posada", "posada"] };
const BAJA_D = der([0.12, 0.54, 1], 1.09, -0.18, [-0.18, 0.25, 0]), BAJA_I = izq([0.08, -0.47, -1.06], -1.11, -0.23, [-0.06, -0.22, 0]);
const PECHO_D = der([0.26, 0.64, 0.8], 2.09, -0.4, [-0.38, 0.04, 0.61]);
const PECHOS = { ...PECHO_D, ...izq([0.26, -0.64, -0.8], -2.09, -0.4, [-0.38, -0.04, -0.61]), manos: ["posada", "posada"] };
const MENTON = der([-0.52, 0.31, 1.48], 2.29, -0.6, [-0.45, 0.07, 0.17]), APOYA = izq([0.06, -1.05, -1], -1.64, -0.59, [-0.45, 0.15, -0.37]);

const CAIDA = 1.4, LARGO = 0.6; // cuánto le pesa y cuánto crece la falda al sentarse, para cubrirle las piernas
// De frente, con la pierna derecha sobre la izquierda y las manos en el regazo.
const SENTADA = {
  hips: [-0.03, 0.2, 0], spine: [0.1, -0.08, 0], chest: [0.02, -0.04, 0], neck: [-0.03, -0.03, 0], head: [-0.04, -0.04, 0],
  leftUpperLeg: [-1.12, 0, -0.16], rightUpperLeg: [-1.34, 0, 0.55],
  leftLowerLeg: [1.2, 0, 0], rightLowerLeg: [1.1, 0, 0], leftFoot: [0.12, 0, 0], rightFoot: [0.5, 0, 0],
  ...REGAZO,
};
const POSTURAS = {
  pie: {},
  sentada: SENTADA,
  dormida: { ...SENTADA, spine: [0.15, -0.08, 0.02], neck: [0.14, -0.03, 0.04], head: [0.22, -0.04, 0.1] },
  colgando: {
    head: [0.1, 0, 0], spine: [-0.05, 0, 0],
    leftUpperArm: [0, 0, -0.95], rightUpperArm: [0, 0, 0.95], leftLowerArm: [0, -0.5, -0.35], rightLowerArm: [0, 0.5, 0.35],
    leftUpperLeg: [-0.4, 0, 0.05], rightUpperLeg: [-0.12, 0, -0.05], leftLowerLeg: [0.75, 0, 0], rightLowerLeg: [0.45, 0, 0],
    leftFoot: [0.5, 0, 0], rightFoot: [0.55, 0, 0],
  },
};
// Lo que añade cada estado de la conversación, esté de pie o sentada.
// `brazos` es solo para cuando está de pie: sentada deja las manos en el regazo.
const OJOS = 1.6; // cuántos grados tiene que mirar a un lado por cada uno que giran los ojos
const POSES = {
  reposo: {},
  atenta: { head: [0.06, 0, 0.13], spine: [0.07, 0, 0], brazos: JUNTAS },
  pensando: {
    head: [-0.06, 0.16, 0.1], ...MENTON, manos: ["posada", "menton"], brazos: APOYA,
  },
  hablando: {},
  permiso: { head: [0.02, 0, -0.12], ...OFRECE_D, manos: [, "abierta"], brazos: BAJA_I },
};
// Mientras habla mueve las manos con estos movimientos grabados; entre uno y otro las deja aquí.
const HABLA = ["hablar1", "hablar2", "hablar3", "hablar4"];
const LISTAS = { ...BAJA_D, ...BAJA_I, manos: ["suelta", "suelta"] };
// «happy» entrecierra los ojos; «relaxed» sonríe con ellos abiertos.
const CARAS = {
  reposo: { relaxed: 0.4 }, atenta: { MTH_Fun: 0.8, BRW_Joy: 0.6, EYE_Spread: 0.35 }, pensando: { MTH_Small: 0.55, BRW_Angry: 0.35 }, hablando: { relaxed: 0.5 }, permiso: { surprised: 0.2 },
};
// Caras hechas con partes sueltas de la suya: cejas (BRW), ojos (EYE) y boca (MTH). El flequillo casi le tapa las
// cejas, así que lo que más se lee son los ojos y la boca.
const DENTRO = new THREE.Color(0.62, 0.36, 0.38);
const FELIZ = { MTH_Fun: 0.9, BRW_Joy: 1, EYE_Spread: 0.4 }, OJITOS = { MTH_Fun: 0.9, BRW_Joy: 1, EYE_Joy: 1 };
const TRISTE = { EYE_Sorrow: 0.7, MTH_Angry: 0.8, BRW_Sorrow: 1 }, SERIA = { EYE_Angry: 0.7, MTH_Angry: 0.4, BRW_Angry: 0.8 };
const PICARA = { EYE_Fun: 0.8, MTH_Fun: 1, BRW_Fun: 1 }, TIMIDA = { MTH_Fun: 0.5, MTH_Small: 0.4, BRW_Sorrow: 1, EYE_Fun: 0.3 };
const TIERNA = { relaxed: 0.7, BRW_Sorrow: 0.5 }, SORPRENDIDA = { EYE_Spread: 0.8, BRW_Surprised: 1, MTH_Small: 0.3 }, DUDOSA = { MTH_Small: 0.6, BRW_Sorrow: 0.6 };
const PARTES = [...new Set([FELIZ, OJITOS, TRISTE, SERIA, PICARA, TIMIDA, TIERNA, SORPRENDIDA, DUDOSA].flatMap(Object.keys)), "EYE_Joy_L"].filter((n) => n.includes("_"));
// Lo que siente al hablar, que Claude marca en cada frase: el gesto con que empieza y, mientras dura, la cara, la
// cabeza, hacia dónde se le va la mirada ([lado, arriba], en grados), qué movimientos de hablar le van y cuánto descansan las manos entre ellos.
const ANIMOS = {
  normal: { cara: CARAS.hablando },
  saludo: { gesto: "saludo", salto: true, cara: FELIZ },
  alegre: { gesto: "contenta", salto: true, cara: FELIZ, habla: ["hablar1", "hablar2"], descansa: 0.3 },
  celebra: { gesto: "aplauso", salto: true, cara: FELIZ, habla: ["hablar1", "hablar2"], descansa: 0.2 },
  risa: { gesto: "risa", cara: FELIZ },
  tierna: { gesto: "corazon", cara: TIERNA, pose: { head: [0.05, 0, 0.12] }, habla: ["hablar3", "hablar4"], descansa: 2 },
  timida: { gesto: "timida", cara: TIMIDA, pose: { head: [0.1, 0.12, 0.06] }, mira: [13, -11], habla: ["hablar4"], descansa: 3 },
  picara: { gesto: "guino", cara: PICARA, pose: { head: [0.02, 0.08, -0.1] }, habla: ["hablar3", "hablar1"] },
  sorpresa: { gesto: "sorpresa", salto: true, cara: SORPRENDIDA, habla: ["hablar1", "hablar2"] },
  triste: { gesto: "triste", cara: TRISTE, pose: { head: [0.08, 0, 0.06], spine: [0.04, 0, 0] }, mira: [5, -9], habla: ["hablar4"], descansa: 4 },
  seria: { gesto: "seria", cara: SERIA, habla: ["hablar4", "hablar3"], descansa: 1.5 },
  duda: { gesto: "duda", cara: DUDOSA, pose: { head: [-0.02, 0.06, 0.12] }, habla: ["hablar3", "hablar2"] },
};
// Movimientos grabados de personas, ya con el estilo de Lena (los prepara movimientos.py). «aire» es el que la mueve
// cuando no hace nada en especial.
const GRABADOS = ["aire", "estirarse", "cuello", "bostezo", "mirar", "saludo", "risa", "aplauso", ...HABLA, "sentarse", "pararse"];
// Con música se mueve al pulso, con todo el cuerpo a la vez y sin gestos grandes. Cada paso dice cuánto pone de cada cosa:
// mecer la cadera de lado, flexionar las rodillas, asentir, ladear la cabeza, girar el torso, subir los hombros y mover los
// brazos. `lento`: desde cuántos segundos entre golpes le va; `rapido`: hasta cuántos.
const QUIETO = { mece: 0, baja: 0, asiente: 0, ladea: 0, gira: 0, hombros: 0, brazos: 0 };
const ALTAS = { ...der([-0.12, 0.42, 1.12], 1.75, -0.3, [-0.2, 0.1, 0.12]), ...izq([-0.12, -0.42, -1.12], -1.75, -0.3, [-0.2, -0.1, -0.12]), manos: ["recogida", "recogida"] };
const PASOS = [
  { mece: 1, baja: 0.7, asiente: 0.35, ladea: 0.8, gira: 0.25, hombros: 0.3, brazos: 0.8, pose: LISTAS, rapido: 0.9 },
  { mece: 0.55, baja: 0.8, asiente: 1, ladea: 0.3, gira: 0.15, hombros: 0.25, brazos: 0.4, pose: JUNTAS, rapido: 0.8 },
  { mece: 0.6, baja: 0.9, asiente: 0.4, ladea: 0.5, gira: 0.9, hombros: 0.9, brazos: 1, pose: ALTAS, rapido: 0.68 },
  { mece: 0.9, baja: 0.35, asiente: 0.15, ladea: 1, gira: 0.35, hombros: 0.15, brazos: 0.35, pose: PECHOS, cara: { relaxed: 0.8, MTH_Fun: 0.4, ojos: 0.95 }, lento: 0.68 },
  { mece: 1, baja: 0.45, asiente: 0.25, ladea: 0.9, gira: 0.3, hombros: 0.2, brazos: 0.6, pose: LISTAS, lento: 0.68 },
];
const AL_BAILAR = { relaxed: 0.6, MTH_Fun: 0.8, BRW_Joy: 1 };
const PUNTAS = 0.12; // cuánto abre las puntas de los pies
// Movimientos cortos: pasos de [segundos, huesos, cara, movimiento grabado y segundo en que empieza]. Los huesos que no
// trae el grabado se quedan en los del paso; entre uno y otro se llega con suavidad.
const ABIERTA = { manos: [, "saludo"] };
const COSQUILLAS = { ...BOCA, ...BARRIGA, manos: ["posada", "posada"] }; // se tapa la boca al reír
const GESTOS = {
  caricia: [[1.3, { head: [0.2, 0, 0.1], neck: [0.08, 0, 0] }, { relaxed: 1, ojos: 1 }], [0.7, { head: [0.08, 0, 0.12] }, { relaxed: 1 }]],
  mimos: [[0.5, { head: [0.18, 0, 0.13], neck: [0.06, 0, 0.03] }, { relaxed: 1, ojos: 1 }], [0.5, { head: [0.18, 0, 0.05], neck: [0.06, 0, 0] }, { relaxed: 1, ojos: 1 }]],
  picada: [[0.5, { head: [-0.14, 0, 0], neck: [-0.06, 0, 0] }, { surprised: 0.7 }], [1.1, { head: [0.05, 0, -0.12], ...PECHO_D, manos: [, "posada"] }, { angry: 0.25, relaxed: 0.2 }]],
  molesta: [[0.4, { head: [-0.05, 0, 0] }, { surprised: 0.4 }], [2.6, { head: [-0.04, 0.6, 0.05], ...CRUZADOS }, { angry: 0.6 }]],
  cosquillas: [
    [0.5, COSQUILLAS, { happy: 1 }, ["risa", 0.6]], [2, COSQUILLAS, { happy: 1 }], [0.7, , { happy: 0.5, relaxed: 0.5 }], [0.6, , { relaxed: 0.9 }],
  ],
  risa: [[1.7, { ...BOCA, manos: [, "posada"] }, { happy: 0.9 }, ["risa", 0.6]], [0.6, , OJITOS]],
  aplauso: [[0.4, , OJITOS, ["aplauso", 0]], [2, , { happy: 0.75 }], [0.5, , FELIZ]],
  contenta: [[0.3, { ...PECHOS, head: [-0.05, 0, 0] }, FELIZ], [1.3, { ...PECHOS, head: [0.02, 0, 0.13] }, OJITOS], [0.5, , FELIZ]],
  corazon: [[0.5, { ...PECHO_D, head: [0.04, 0, 0.1], manos: [, "posada"] }, TIERNA], [1.6, { ...PECHO_D, head: [0.08, 0, 0.16], manos: [, "posada"] }, { ...TIERNA, EYE_Joy: 0.3 }]],
  timida: [
    [0.6, { ...PELO, head: [0.08, 0.16, 0.02], manos: [, "abierta"] }, TIMIDA],
    [1.1, { ...PELO, rightUpperArm: [-0.8, 0, 0.72], rightHand: [-0.3, 0.1, 0.25], head: [0.14, 0.26, 0.02], manos: [, "posada"] }, { ...TIMIDA, ojos: 0.15 }],
    [0.6, { head: [0.1, 0.16, 0.06] }, TIMIDA],
  ],
  guino: [[0.35, { head: [0.03, 0.1, -0.08], spine: [0.05, 0, 0] }, PICARA], [0.75, { head: [0.05, 0.1, -0.2], spine: [0.08, 0, 0] }, { EYE_Joy_L: 1, EYE_Fun: 0.4, MTH_Fun: 1, BRW_Fun: 1 }], [0.5, { head: [0.02, 0.05, -0.1] }, PICARA]],
  sorpresa: [[0.9, { ...BOCA, head: [-0.1, 0, 0], spine: [-0.04, 0, 0], manos: [, "abierta"] }, { surprised: 0.9 }], [0.8, { ...PECHO_D, head: [-0.02, 0, 0.08], manos: [, "posada"] }, SORPRENDIDA]],
  triste: [[0.7, { brazos: JUNTAS, head: [0.08, 0, 0.05], spine: [0.04, 0, 0] }, TRISTE], [1.8, { brazos: JUNTAS, head: [0.16, 0, 0.1], neck: [0.03, 0, 0], spine: [0.06, 0, 0] }, TRISTE]],
  seria: [[0.45, { brazos: JUNTAS, head: [-0.03, 0, 0] }, SERIA], [0.4, { brazos: JUNTAS, head: [0.12, 0, 0] }, SERIA], [1.1, { brazos: JUNTAS, head: [0.01, 0, 0] }, SERIA]],
  duda: [[1.9, { ...MENTON, brazos: APOYA, head: [-0.05, 0.14, 0.14], manos: ["posada", "menton"] }, DUDOSA], [0.5, { head: [0, 0.04, 0.1] }, DUDOSA]],
  botas: [[1.1, { head: [0.38, 0, 0], neck: [0.14, 0, 0], spine: [0.08, 0, 0] }, { surprised: 0.3 }], [0.7, { head: [0, 0, 0.1] }, { relaxed: 0.7 }]],
  saludo: [[0.5, ABIERTA, { relaxed: 0.7 }, ["saludo", 0]], [1.4, ABIERTA, { happy: 0.75 }], [1.2, , { relaxed: 0.9 }]],
  cuello: [[1.4, , { ojos: 0.9, relaxed: 0.5 }, ["cuello", 0]], [0.6, , { ojos: 0.5, relaxed: 0.4 }], [1.3, , { ojos: 0.95, relaxed: 0.5 }], [0.8, , { relaxed: 0.9 }]],
  estirarse: [ // primero un brazo, luego el otro, y los sacude
    [1.1, , { relaxed: 0.4 }, ["estirarse", 0]], [1.3, , { ojos: 1, relaxed: 0.2 }], [1, , { relaxed: 0.6 }],
    [1.3, , { ojos: 1, relaxed: 0.2 }], [0.9, , { relaxed: 0.5 }], [1.6, , { relaxed: 0.9 }],
  ],
  pelo: [
    [0.7, { ...PELO, head: [0.05, 0, 0.1], manos: [, "abierta"] }, { relaxed: 0.5 }],
    [0.6, { ...PELO, rightUpperArm: [-0.8, 0, 0.72], rightHand: [-0.3, 0.1, 0.25], head: [0.05, 0, 0.14], manos: [, "posada"] }, { relaxed: 0.8 }],
    [0.4, { head: [0, 0, 0.04] }, { relaxed: 0.8 }],
  ],
  acercarse: [[0.7, { spine: [0.17, 0, 0.02], neck: [0.05, 0, 0], head: [-0.04, 0.05, 0.16] }, { EYE_Spread: 0.3, MTH_Small: 0.4, BRW_Joy: 0.5 }], [1.4, { spine: [0.19, 0, 0.02], neck: [0.05, 0, 0], head: [-0.04, 0.05, 0.19] }, { relaxed: 0.6 }]],
  curiosa: [[0.8, { spine: [0.07, 0.05, 0], head: [-0.02, 0.1, 0.17] }, { EYE_Spread: 0.35, BRW_Surprised: 0.6 }], [1.3, { spine: [0.09, 0.05, 0], head: [0, 0.12, 0.21] }, { EYE_Spread: 0.2, MTH_Small: 0.3, BRW_Joy: 0.5 }]],
  mirar: [[2, , { relaxed: 0.3 }, ["mirar", 0]], [2, , { surprised: 0.15, relaxed: 0.2 }], [2, , { relaxed: 0.4 }], [1.4, , { relaxed: 0.7 }]],
  ladear: [[1.8, { head: [0.03, 0, 0.24], neck: [0, 0, 0.05] }, { relaxed: 0.8 }]],
  bostezo: [
    [0.6, , { ojos: 0.5, bostezo: 0.25 }, ["bostezo", 0]], [1.8, { ...BOCA, manos: [, "posada"] }, { ojos: 1, bostezo: 0.85 }],
    [0.6, , { ojos: 0.6, bostezo: 0.1 }], [0.9, , { ojos: 0.2, relaxed: 0.5 }],
  ],
};
// Sentada solo se estira: sin bajar los brazos, que tocarían el puf.
const SENTADA_HACE = { estirarse: [[0.8, , { relaxed: 0.4 }, ["estirarse", 0.3]], ...GESTOS.estirarse.slice(1, 4), [0.2, , { relaxed: 0.5 }]] };
GESTOS.despertar = [...SENTADA_HACE.estirarse, ...GESTOS.saludo];
const AL_AZAR = ["mirar", "ladear", "pelo", "estirarse", "bostezo", "cuello"];

export async function crearPersonaje(lienzo, labios) {
  const render = new THREE.WebGLRenderer({ canvas: lienzo, alpha: true, antialias: true });
  render.setPixelRatio(Math.min(devicePixelRatio, 2));
  // La gráfica se reinició o le faltó memoria: three vuelve a montar todo solo, y queda anotado.
  lienzo.addEventListener("webglcontextlost", () => console.warn("La gráfica me soltó"));
  lienzo.addEventListener("webglcontextrestored", () => console.warn("La gráfica volvió"));
  const escena = new THREE.Scene();
  const camara = new THREE.PerspectiveCamera(22, 1, 0.1, 20);
  escena.add(new THREE.AmbientLight(0xfff1f3, 1.05));
  const luz = new THREE.DirectionalLight(0xffffff, 1.55);
  luz.position.set(0.6, 1.6, 2);
  escena.add(luz);

  const cargador = new GLTFLoader();
  cargador.register((parser) => new VRMLoaderPlugin(parser));
  const vrm = (await cargador.loadAsync("personaje/lena.vrm")).userData.vrm;
  VRMUtils.rotateVRM0(vrm); // los VRM antiguos miran hacia atrás
  VRMUtils.removeUnnecessaryVertices(vrm.scene);
  vrm.scene.traverse((o) => { o.frustumCulled = false; });
  escena.add(vrm.scene);

  const grabados = {};
  await Promise.all(GRABADOS.map(async (n) => {
    try {
      const r = await fetch(`personaje/movimientos/${n}.json`);
      if (r.ok) grabados[n] = await r.json();
    } catch { /* sin él, el gesto se queda en la cara */ }
  }));

  const hueso = (n) => vrm.humanoid.getNormalizedBoneNode(n);
  const cabeza = vrm.humanoid.getRawBoneNode("head"), cadera = vrm.humanoid.getRawBoneNode("hips");
  const rodillas = ["left", "right"].map((l) => vrm.humanoid.getRawBoneNode(`${l}LowerLeg`));
  const resorte = (x) => ({ x, v: 0, meta: x });
  const actual = Object.fromEntries(Object.entries(BASE).filter(([n]) => hueso(n)).map(([n, v]) => [n, [...v, 0].map(resorte)]));
  const signo = vrm.meta?.metaVersion === "0" ? -1 : 1; // VRM 0 usa los ejes X y Z al revés
  const manos = [["left", -1], ["right", 1]].map(([lado, s]) => ({
    s, curvas: MANOS.suelta.map(resorte),
    huesos: DEDOS.map((d) => (d === "Thumb" ? ["Metacarpal", "Proximal", "Distal"] : ["Proximal", "Intermediate", "Distal"])
      .map((parte) => hueso(lado + d + parte))),
  }));
  // Las faldas y abrigos de VRoid casi no tienen freno: se quedan balanceando y se atraviesan entre sí.
  for (const j of vrm.springBoneManager?.joints ?? []) {
    if (!/skirt|coat/i.test(j.bone.name)) continue;
    j.settings.dragForce = Math.max(j.settings.dragForce, 0.5);
    j.settings.stiffness = Math.max(j.settings.stiffness, 2);
  }

  // Los lados de la falda cuelgan de la cadera: sin esto, al sentarse se quedarían arriba en vez de taparle las piernas.
  vrm.scene.updateMatrixWorld(true);
  const telas = [];
  vrm.scene.traverse((o) => { if (/^J_Sec_[LR]_Skirt(Front|Side)_\d+$/.test(o.name)) telas.push(o); });
  for (const tela of telas) if (tela.name.includes("Side")) vrm.humanoid.getRawBoneNode(tela.name.includes("_L_") ? "leftUpperLeg" : "rightUpperLeg").attach(tela);
  vrm.scene.updateMatrixWorld(true);
  if (telas.length) vrm.springBoneManager?.setInitState();

  const caidas = [...vrm.springBoneManager?.joints ?? []].filter((j) => telas.includes(j.bone));

  // Encuadre de cuerpo entero, sea cual sea la estatura del modelo.
  vrm.update(0);
  vrm.scene.updateMatrixWorld(true);
  const caja = new THREE.Box3().setFromObject(vrm.scene);
  const alto = caja.max.y - caja.min.y;
  const altura = (n) => vrm.humanoid.getRawBoneNode(n).getWorldPosition(new THREE.Vector3()).y;
  const craneo = caja.max.y - altura("head"), cabezaQuieta = cabeza.matrixWorld.clone();
  const ojosQuietos = ["left", "right"].map((l) => vrm.humanoid.getRawBoneNode(`${l}Eye`)?.getWorldPosition(new THREE.Vector3()));
  const baja = (altura("leftUpperLeg") - altura("leftLowerLeg")) * 0.55; // lo que desciende la cadera al sentarse
  const asiento = altura("leftUpperLeg") - baja - alto * 0.045;
  const cadera0 = hueso("hips").position.clone(), altoCadera = altura("hips") - caja.min.y;
  const piernas = [["left", 1], ["right", -1]].map(([lado, s]) => {
    const [muslo, pierna, pie] = ["UpperLeg", "LowerLeg", "Foot"].map((n) => hueso(lado + n));
    return { lado, muslo, pierna, pie, tobillo: cadera0.clone().add(muslo.position).add(pierna.position).add(pie.position),
      largos: [pierna.position.length(), pie.position.length()], punta: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), PUNTAS * s) };
  });

  // Aún está con los brazos en cruz, que es como viene cortada la capa: al bajarlos poco a poco, la tela cae sola encima.
  const capa = crearCapa(vrm);
  if (capa) {
    escena.add(capa.tela);
    for (let i = 1; i <= 75; i++) {
      const baja = Math.min(1, i / 45);
      for (const [n, v] of Object.entries(BASE)) if (/Arm/.test(n)) hueso(n)?.rotation.set(v[0] * baja * signo, v[1] * baja, v[2] * baja * signo);
      vrm.humanoid.update();
      vrm.scene.updateMatrixWorld(true);
      capa.mover(CUADRO / 1000);
    }
  }

  function encuadrar() {
    const { clientWidth: w, clientHeight: h } = lienzo;
    if (!w || !h) return;
    render.setSize(w, h, false);
    camara.aspect = w / h;
    const cabe = alto * (gorro ? 1.17 : 1.13); // con gorro, un poco más de aire arriba; los pies siguen donde estaban
    const distancia = cabe / (2 * Math.tan(THREE.MathUtils.degToRad(camara.fov / 2)));
    camara.position.set(0, caja.min.y - alto * 0.03 + cabe / 2, distancia);
    camara.updateProjectionMatrix();
    camara.updateMatrixWorld(); // apuntar() la usa, y puede llegar antes del primer cuadro
  }
  let gorro = null, lluvia = null, fecha = "", cosa = null, conCosa = "", bulto = null;
  let punto = null; // algo que apareció o que está señalando: lo mira un momento, y no al cursor
  addEventListener("resize", encuadrar);
  encuadrar();

  const cojin = crearCojin(asiento - caja.min.y, alto * 0.135);
  cojin.position.set(0, caja.min.y, -alto * 0.02);
  escena.add(cojin);

  const formas = {}; // dónde está cada cara suelta; un VRM que no las traiga se queda con las básicas
  vrm.scene.traverse((o) => {
    for (const n of PARTES) if (o.morphTargetDictionary?.[`Fcl_${n}`] >= 0) (formas[n] ??= []).push([o, o.morphTargetDictionary[`Fcl_${n}`]]);
  });
  // Por dentro la boca es casi del color de la piel, y al tamaño del escritorio no se veía abierta.
  vrm.scene.traverse((o) => {
    for (const m of [o.material ?? []].flat()) {
      if (!m.name?.includes("FaceMouth") || m.userData.oscura) continue;
      m.userData.oscura = true;
      m.color?.multiply(DENTRO);
      m.shadeColorFactor?.multiply(DENTRO);
    }
  });
  const mirada = new THREE.Object3D();
  escena.add(mirada);
  if (vrm.lookAt) {
    vrm.lookAt.target = mirada;
    // El modelo trae los ojos casi fijos: mirando 90° a un lado giran 10. Así giran lo que toca, hasta ese mismo tope.
    for (const eje of ["HorizontalInner", "HorizontalOuter", "VerticalDown", "VerticalUp"]) {
      const mapa = vrm.lookAt.applier[`rangeMap${eje}`];
      if (eje === "VerticalUp") mapa.outputScale *= 0.6; // más arriba, se le ve demasiado blanco
      mapa.inputMaxValue = Math.min(mapa.inputMaxValue, mapa.outputScale * OJOS);
    }
  }

  let estado = "reposo", postura = "pie", enCojin = false, salto = 0, boca = 0, vocales = [0, 0, 0, 0, 0], parpadeo = 2, cursor = { x: 0, y: 0 };
  let gesto = null, paso = 0, queda = 0, mimando = false, proximo = 12, ultimo = "", bajada = 0, tamano = 0;
  let planta = 1; // cuánto se apoya en el suelo
  let animo = ANIMOS.normal, siente = 0, repetido = 0, ultimoAnimo = ""; // lo que siente y cuánto le dura al callarse
  const ojos = [0, 0], sigueles = [0, 0];
  // En grados desde quien está frente a la pantalla: adónde van los ojos, dónde están, y la cabeza que los sigue.
  let vista = [0, 0], cambiaVista = 0, desvia = false, lado = 1, miraba = "";
  let danzando = null; // lo que suma el baile en este cuadro
  let pistas = [], habla = null, callar = 0, airea = Math.random() * 40, animada = 1, parada = 1; // los movimientos grabados que suenan a la vez
  let apoyo = 1, cambiarApoyo = 9, traslado = null; // en qué pie carga el peso; si se está sentando o parando, por dónde va
  const carga = resorte(0), cruce = resorte(0);
  // El ritmo de lo que suena (segundos entre golpes y cuándo cayó uno), en qué golpe va ella, y cuánto está bailando.
  let ritmo = null, compas = 0, baile = 0, danza = PASOS[0], cambiaPaso = 0, sola = 0;
  const pone = { ...QUIETO };
  let ladeo = 0, empuje = 0, juntas = false, cambiarBrazos = 0, ultimaCharla = "";
  const giro = { x: 0, y: 0 }, caras = {};
  const p = new THREE.Vector3(), q = new THREE.Vector3(), qa = new THREE.Quaternion(), qb = new THREE.Quaternion(), qc = new THREE.Vector3();
  const acercar = (a, b, rapidez, dt) => a + (b - a) * (1 - Math.exp(-rapidez * dt));
  // Como un músculo: arranca despacio, acelera y frena sin rebotar.
  function mover(r, meta, fuerza, dt) {
    const lejos = r.x - meta, e = Math.exp(-fuerza * dt), j = (r.v + fuerza * lejos) * dt;
    r.x = meta + (lejos + j) * e;
    r.v = (r.v - fuerza * j) * e;
    return r.x;
  }
  // Un vaivén que nunca se repite igual; `k` distingue una parte del cuerpo de otra.
  // Cuánto se acorta la pierna con el muslo y la rodilla doblados así.
  const cede = (muslo, rodilla) => piernas[0].largos[0] * (1 - Math.cos(muslo)) + piernas[0].largos[1] * (1 - Math.cos(muslo + rodilla));
  const vaiven = (t, k) => (Math.sin(t * 0.71 + k * 1.7) + 0.6 * Math.sin(t * 1.13 + k * 2.9) + 0.8 * Math.sin(t * 0.37 + k * 4.1)) / 2.4;

  function animarManos(cuales, dt, t, vida) {
    manos.forEach(({ s, curvas, huesos }, m) => {
      const forma = MANOS[cuales[m] ?? "suelta"], abre = mover(curvas[5], forma[5], 9, dt);
      huesos.forEach((partes, d) => {
        // El meñique llega un poco después que el índice: los dedos nunca se cierran a la vez.
        const curva = mover(curvas[d], forma[d], 11 - d * 1.2, dt) + vaiven(t * 1.3, m * 7 + d * 0.6) * 0.05 * vida;
        partes.forEach((h, i) => {
          if (!h) return;
          if (d === 0) h.rotation.set(0, -s * curva * [0.5, 0.7, 0.9][i], s * curva * [0.35, 0.1, 0][i] * signo);
          else h.rotation.set(0, i ? 0 : s * (2.2 - d) * abre, s * curva * [1, 1.3, 0.75][i] * signo);
        });
      });
    });
  }

  function empezar(nombre) {
    gesto = Array.isArray(nombre) ? nombre : postura === "sentada" && SENTADA_HACE[nombre] || GESTOS[nombre];
    paso = -1;
    queda = 0;
    for (const q of pistas) q.sale = true;
    seguir();
  }

  function seguir() {
    const [dura, , , graba] = gesto[++paso];
    queda += dura;
    if (graba) poner(...graba);
  }

  // Empieza un movimiento grabado; el que hubiera se va apagando debajo.
  function poner(nombre, desde = 0, entra = 0.45) {
    if (!grabados[nombre]) return null;
    for (const q of pistas) q.sale = true;
    const pista = { nombre, m: grabados[nombre], momento: desde, entra, peso: 0, sale: false };
    pistas.push(pista);
    return pista;
  }

  const suave = (x) => x * x * (3 - 2 * x);
  const deLaMano = (n) => DEDOS.some((d) => n.includes(d));

  // Lleva el cuerpo a lo que hizo la persona grabada, entrando y saliendo poco a poco.
  function reproducir(dt) {
    const libre = postura === "pie" || postura === "sentada";
    for (const q of pistas) {
      q.momento += dt;
      if (q.momento > q.m.cuadros / q.m.porSegundo - 0.6 || !libre || !gesto && q !== habla && q !== traslado?.pista) q.sale = true;
      q.peso = THREE.MathUtils.clamp(q.peso + dt / (q.sale ? -0.65 : q.entra), 0, 1);
    }
    pistas = pistas.filter((q) => q.peso || !q.sale);
    if (habla?.sale) habla = null;
    hueso("upperChest")?.quaternion.identity(); // este hueso solo lo mueven los grabados
    // Siempre hay algo de vida debajo: menos mientras hace un gesto, nada si duerme o la llevan arrastrada.
    const ocupada = Math.max(0, ...pistas.map((q) => suave(q.peso)));
    parada = acercar(parada, postura === "pie" && !traslado ? 1 : 0, 3, dt);
    animada = acercar(animada, libre && !quieto.matches ? 1 : 0, 2, dt);
    airea += dt;
    if (grabados.aire) aplicar(grabados.aire, airea % ((grabados.aire.cuadros - 1) / grabados.aire.porSegundo), animada * (1 - 0.7 * Math.max(ocupada, baile * 0.8)));
    let brazos = 0;
    for (const q of pistas) {
      aplicar(q.m, q.momento, suave(q.peso), q === habla || HABLA.includes(q.nombre));
      if (q.m.huesos.leftHand) brazos = Math.max(brazos, suave(q.peso));
    }
    if (falda) for (const lado of ["left", "right"]) apartar(lado, brazos, dt);
  }

  function aplicar(m, momento, cuanto, hablando = false) {
    const c = Math.min(momento * m.porSegundo, m.cuadros - 1), i = Math.floor(c), j = Math.min(i + 1, m.cuadros - 1);
    for (const [n, giros] of Object.entries(m.huesos)) {
      const h = hueso(n), tronco = /hips|spine|chest|neck|head/i.test(n);
      if (!h) continue;
      // Sentada, la cadera no se mueve, y al hablar solo usa la derecha: la otra sigue en el regazo.
      const w = n === "hips" || hablando && n.startsWith("left") ? cuanto * parada : cuanto;
      qa.fromArray(giros, i * 4).slerp(qb.fromArray(giros, j * 4), c - i);
      if (signo < 0) qa.set(-qa.x, qa.y, -qa.z, qa.w);
      // El tronco se suma a su postura y a dónde mira; los brazos la reemplazan; los dedos, a medias con los suyos.
      if (tronco) h.quaternion.multiply(qb.identity().slerp(qa, w));
      else h.quaternion.slerp(qa, w * (deLaMano(n) ? 0.5 : 1));
    }
    if (!m.cadera) return;
    const [x, y, z] = [0, 1, 2].map((k) => (m.cadera[i * 3 + k] * (1 - c + i) + m.cadera[j * 3 + k] * (c - i)) * altoCadera * cuanto * parada);
    cadera1.add(q.set(x * signo, y, z * signo));
  }

  // Cambia el peso de un pie al otro cada tanto: la cadera se corre, se ladea, y los hombros compensan.
  function apoyarse(dt, vida) {
    if ((cambiarApoyo -= dt) <= 0) {
      apoyo *= -1;
      cambiarApoyo = 9 + Math.random() * 14;
    }
    return mover(carga, postura === "pie" && !traslado ? apoyo * (estado === "hablando" ? 0.6 : 1 - baile) * vida : 0, 2.2, dt);
  }

  const DESCRUZA = 0.35; // segundos que se toma antes de levantarse
  // Sentarse y pararse: baja al ritmo de la persona grabada, y cruza la pierna cuando ya está sentada.
  function trasladarse(dt) {
    if (!traslado) return;
    const { baja: curva, porSegundo } = traslado.m, sentandose = traslado.a === "sentada";
    traslado.t += dt;
    const espera = sentandose ? 0 : DESCRUZA;
    const c = THREE.MathUtils.clamp((traslado.t - espera) * porSegundo, 0, curva.length - 1), i = Math.floor(c);
    traslado.baja = curva[i] + ((curva[i + 1] ?? curva[i]) - curva[i]) * (c - i);
    if (!sentandose && traslado.t >= espera && !traslado.pista) traslado.pista = poner("pararse", c / porSegundo, 0.3) ?? {};
    if (c >= curva.length - 1) traslado = null;
  }

  // La falda de Lena abulta más que la ropa de quien se grabó: si la mano quedaría dentro, separa el brazo hacia el lado
  // por el que le falta menos para salir.
  const falda = capa && TORSO.hips, separa = { left: new THREE.Vector3(), right: new THREE.Vector3() };
  function apartar(lado, cuanto, dt) {
    const brazo = hueso(`${lado}UpperArm`), mano = hueso(`${lado}MiddleProximal`) ?? hueso(`${lado}Hand`), cad = hueso("hips");
    cad.updateWorldMatrix(true, true);
    cad.worldToLocal(mano.getWorldPosition(p));
    cad.worldToLocal(brazo.getWorldPosition(q));
    const y = p.y + cadera0.y, k = y > falda[1][0] ? 1 : 0;
    const f = THREE.MathUtils.clamp((y - falda[k][0]) / (falda[k + 1][0] - falda[k][0]), 0, 1);
    const [ancho, atras, frente] = [1, 2, 3].map((n) => falda[k][n] + (falda[k + 1][n] - falda[k][n]) * f);
    const dentro = Math.hypot(p.x / (ancho + 0.035), p.z * signo / (p.z * signo > 0 ? frente + 0.035 : atras - 0.035));
    const fuera = y > falda[2][0] ? 0 : (1 / THREE.MathUtils.clamp(dentro, 0.4, 1) - 1) / Math.max(0.2, q.y - p.y);
    // Eje y ángulo a la vez: gira alrededor del hombro lo justo para que la mano recorra lo que le falta.
    const eje = separa[lado], meta = q.set(-p.z * fuera, 0, p.x * fuera).clampLength(0, 0.6).multiplyScalar(cuanto);
    eje.lerp(meta, 1 - Math.exp(-14 * dt));
    const angulo = eje.length();
    if (angulo < 1e-4) return;
    brazo.parent.getWorldQuaternion(qb).invert().multiply(cad.getWorldQuaternion(qa));
    brazo.quaternion.premultiply(qb.setFromAxisAngle(q.copy(eje).divideScalar(angulo).applyQuaternion(qb), angulo));
  }

  // De pie, los zapatos no se mueven del suelo aunque la cadera se balancee: las rodillas ceden lo que haga falta.
  const cadera1 = new THREE.Vector3(), va = new THREE.Vector3(), vb = new THREE.Vector3(), vc = new THREE.Vector3(), base1 = new THREE.Matrix4(), base2 = new THREE.Matrix4();
  // El giro que lleva un hueso de su dirección en reposo a otra, con la rodilla hacia `frente`.
  function orientar(salida, reposo, nueva, frente) {
    const ejes = (m, abajo, delante) => {
      const y = vb.copy(abajo).normalize().clone(), x = vc.crossVectors(y, delante).normalize().clone();
      return m.makeBasis(x, y, x.clone().cross(y));
    };
    return salida.setFromRotationMatrix(ejes(base1, nueva, frente).multiply(ejes(base2, reposo, FRENTE).transpose()));
  }
  const FRENTE = new THREE.Vector3(0, 0, signo);
  function plantar(dt) {
    // Al sentarse los suelta y al pararse los recupera cuando ya casi está de pie.
    planta = traslado ? suave(THREE.MathUtils.clamp(1 - traslado.baja / 0.3, 0, 1)) : acercar(planta, postura === "pie" ? 1 : 0, 9, dt);
    const cad = hueso("hips");
    const lado = carga.x + (danzando?.lateral ?? 0);
    cadera1.x += lado * 0.017 * alto;
    cadera1.y -= (0.0012 + Math.abs(lado) * 0.002 + (danzando?.baja ?? 0)) * alto;
    cad.position.copy(cadera0).addScaledVector(cadera1, planta);
    if (planta < 0.01) return;
    for (const { muslo, pierna, pie, tobillo, punta: giroPie, largos: [l1, l2] } of piernas) {
      const delante = FRENTE.clone().applyQuaternion(giroPie);
      const desde = va.copy(muslo.position).applyQuaternion(cad.quaternion).add(cad.position);
      const hacia = tobillo.clone().sub(desde), d = Math.min(hacia.length(), (l1 + l2) * 0.99995);
      hacia.normalize();
      const cos = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d), sen = Math.sqrt(Math.max(0, 1 - cos * cos));
      const lateral = delante.clone().addScaledVector(hacia, -delante.dot(hacia)).normalize();
      const rodilla = hacia.clone().multiplyScalar(cos * l1).addScaledVector(lateral, sen * l1);
      const g1 = orientar(new THREE.Quaternion(), pierna.position, rodilla, delante);
      const g2 = orientar(new THREE.Quaternion(), pie.position, hacia.multiplyScalar(d).sub(rodilla), delante);
      muslo.quaternion.slerp(qa.copy(cad.quaternion).invert().multiply(g1), planta);
      pierna.quaternion.slerp(qa.copy(g1).invert().multiply(g2), planta);
      pie.quaternion.slerp(qa.copy(g2).invert().multiply(giroPie), planta);
    }
  }

  function avanzarGesto(dt) {
    if (gesto && (queda -= dt) <= 0) {
      if (paso + 1 < gesto.length) seguir();
      else if (mimando) empezar("mimos");
      else gesto = null;
    }
    if (gesto || quieto.matches || estado !== "reposo" || !["pie", "sentada"].includes(postura)) return;
    if (ritmo) { proximo = Math.max(proximo, 6); return; } // bailando no bosteza
    if ((proximo -= dt) > 0) return;
    proximo = 14 + Math.random() * 22;
    const otros = AL_AZAR.filter((n) => n !== ultimo);
    empezar(ultimo = otros[Math.floor(Math.random() * otros.length)]);
  }

  // Al hablar acompaña con las manos y a ratos las deja quietas; callada, las junta o las suelta de vez en cuando.
  // Decide adónde mira. Nadie sostiene la mirada fija: al pensar se va a un lado, al hablar se escapa un momento y vuelve,
  // y mientras escucha casi no se mueve.
  function mirar(dt, contigo, vida) {
    const entre = (a, b) => a + Math.random() * (b - a), casa = siente && contigo && animo.mira || [0, 0];
    const ahora = `${contigo && estado}${casa}`;
    if (ahora !== miraba) [miraba, cambiaVista, desvia] = [ahora, 0, true];
    if (punto) { [vista, cambiaVista, desvia] = [[0, 0], 0, true]; return; }
    if (!vida) { vista = estado === "pensando" && contigo ? [14, 12] : casa; return; }
    if ((cambiaVista -= dt) > 0) return;
    const antes = vista;
    if (contigo && estado === "pensando") {
      if (Math.random() < 0.75) lado = -lado;
      vista = [lado * entre(10, 20), Math.random() < 0.75 ? entre(8, 16) : -entre(6, 11)];
      cambiaVista = entre(1, 2.6);
    } else {
      desvia = !desvia && Math.random() < (contigo ? (estado === "hablando" ? 0.45 : 0.08) : 0.18);
      if (!desvia) vista = [casa[0] + entre(-1.5, 1.5), casa[1] + entre(-1.2, 1.2)];
      else if (animo.mira && casa === animo.mira) vista = [0, 0]; // con pena, lo que se escapa es una mirada hacia ti
      else vista = [(Math.random() < 0.5 ? -1 : 1) * entre(8, 16), entre(-9, 5)];
      if (cosa?.lee && !contigo && Math.random() < 0.85) [vista, desvia] = [[entre(-7, 7), -entre(20, 26)], false]; // va leyendo, y a ratos levanta la vista
      cambiaVista = desvia ? entre(0.4, 1) : contigo ? entre(1, 2.8) : entre(1.2, 4);
    }
    // Con un cambio grande casi siempre se parpadea.
    if (Math.hypot(vista[0] - antes[0], vista[1] - antes[1]) > 10 && parpadeo > 0.3 && Math.random() < 0.6) parpadeo = 0;
  }

  // Lleva la cuenta de los golpes. Si el oído corrige el ritmo, lo alcanza poco a poco, sin saltos.
  function seguirRitmo(dt, t) {
    if (sola && (sola -= dt) <= 0) [sola, ritmo] = [0, null];
    const puede = ritmo && !quieto.matches && estado === "reposo" && !gesto && !traslado && (postura === "pie" || postura === "sentada");
    baile = acercar(baile, puede ? 1 : 0, puede ? 1.6 : 3.5, dt);
    if (ritmo) {
      const { periodo, golpe } = ritmo;
      compas += dt / periodo;
      const falta = (t - golpe) / periodo - compas;
      compas += (falta - Math.round(falta)) * (1 - Math.exp(-2.5 * dt));
      if ((cambiaPaso -= dt / periodo) <= 0) { // cada ocho golpes, o dieciséis
        const van = PASOS.filter((p) => periodo >= (p.lento ?? 0) && periodo <= (p.rapido ?? 9)), otros = van.filter((p) => p !== danza);
        danza = (otros.length ? otros : van)[Math.floor(Math.random() * (otros.length || van.length))] ?? PASOS[0];
        cambiaPaso = Math.random() < 0.5 ? 8 : 16;
      }
    }
    for (const n in pone) pone[n] = acercar(pone[n], baile * danza[n], 3, dt);
  }

  // Lo que suma el baile a cada hueso. Lo empieza la cadera y lo sigue el resto un poco después, como una persona.
  function bailar(t) {
    if (baile < 0.005) return null;
    const largo = ritmo?.periodo < 0.42 ? 2 : 1, sentada = postura === "sentada"; // muy rápida, se mece cada dos golpes
    const lado = (tarde) => Math.cos(Math.PI * (compas - tarde) / largo), cae = (tarde) => (0.5 + 0.5 * Math.cos(2 * Math.PI * (compas - tarde))) ** 1.4;
    const vivo = 1 + 0.18 * vaiven(t * 0.6, 31), b = Object.fromEntries(Object.entries(pone).map(([n, x]) => [n, x * vivo]));
    const l = lado(0), l1 = lado(0.1), l2 = lado(0.2), l3 = lado(0.3), c1 = cae(0.06), c2 = cae(0.12);
    return {
      lateral: sentada ? 0 : l * b.mece * 2, baja: sentada ? 0 : cae(0) * b.baja * 0.011,
      hips: [0, l1 * b.gira * 0.08, l * b.mece * 0.065],
      spine: [c1 * b.asiente * 0.02, -l1 * b.gira * 0.07, -l1 * b.mece * (sentada ? 0.05 : 0.06)],
      chest: [c1 * b.asiente * 0.025, -l2 * b.gira * 0.09, -l2 * b.mece * (sentada ? 0.04 : 0.03) + l1 * b.hombros * 0.025],
      neck: [c1 * b.asiente * 0.05, l2 * b.gira * 0.05, l2 * b.ladea * 0.05],
      head: [c2 * b.asiente * 0.15 - b.asiente * 0.05, l3 * b.gira * 0.07, l3 * b.ladea * 0.1],
      leftShoulder: [0, 0, Math.max(0, l1) * b.hombros * 0.17], rightShoulder: [0, 0, -Math.max(0, -l1) * b.hombros * 0.17],
      ...(sentada ? {
        leftHand: [0, 0, 0], rightHand: [c1 * 0.09 * b.brazos, 0, 0],
        rightFoot: [-c1 * 0.24 * baile, 0, 0], rightLowerLeg: [-c2 * 0.05 * baile, 0, 0],
      } : {
        leftUpperArm: [l2 * b.brazos * 0.15, 0, -c2 * b.brazos * 0.05], rightUpperArm: [-l2 * b.brazos * 0.15, 0, c2 * b.brazos * 0.05],
        leftLowerArm: [0, -(c2 * 0.15 + l3 * 0.12) * b.brazos, 0], rightLowerArm: [0, (c2 * 0.15 - l3 * 0.12) * b.brazos, 0],
        leftHand: [c2 * b.brazos * 0.09, 0, l3 * b.brazos * 0.07], rightHand: [c2 * b.brazos * 0.09, 0, l3 * b.brazos * 0.07],
      }),
    };
  }

  function conversar(dt) {
    const { brazos, ...pose } = POSES[estado], hablando = estado === "hablando" && !quieto.matches;
    if (!hablando && habla) habla.sale = true;
    if (hablando && !habla && !gesto && (callar -= dt) <= 0) {
      const van = animo.habla ?? HABLA, otros = van.length > 1 ? van.filter((n) => n !== ultimaCharla) : van;
      habla = poner(ultimaCharla = otros[Math.floor(Math.random() * otros.length)], 0, 0.6);
      callar = (animo.descansa ?? 0.4) + Math.random() * 1.4;
    }
    if ((cambiarBrazos -= dt) <= 0) {
      juntas = !juntas;
      cambiarBrazos = 25 + Math.random() * 25;
    }
    if (siente) Object.assign(pose, animo.pose);
    if (postura !== "pie") return pose;
    if (bulto) return { ...pose, ...CARGA };
    if (ritmo && estado === "reposo" && !quieto.matches) return { ...danza.pose, ...pose };
    return { ...(hablando ? LISTAS : estado === "reposo" && juntas ? JUNTAS : {}), ...brazos, ...pose };
  }

  // Las piernas al sentarse o pararse, según por dónde va. La derecha pasa por encima de la otra al final: estira la
  // rodilla en vez de subir el muslo, para que no se le levante la falda.
  const RECTA = { rightUpperLeg: [-1.12, 0, 0.16], rightLowerLeg: [1.2, 0, 0], rightFoot: [0.12, 0, 0] };
  const alCruzar = () => Math.sin(Math.PI * THREE.MathUtils.clamp(cruce.x, 0, 1));
  function piernasDe(n) {
    const recta = RECTA[n] ?? SENTADA[n], b = traslado ? traslado.baja : 1;
    return SENTADA[n].map((fin, k) => (recta[k] + (fin - recta[k]) * cruce.x - (n === "rightLowerLeg" && k === 0 ? 0.45 * alCruzar() : 0)) * b);
  }

  function animar(dt, t) {
    const vida = quieto.matches ? 0 : 1;
    avanzarGesto(dt);
    trasladarse(dt);
    seguirRitmo(dt, t);
    danzando = bailar(t);
    mover(cruce, postura === "pie" || traslado && (traslado.a === "pie" || traslado.baja < 0.97) ? 0 : 1, traslado || postura === "sentada" ? 7 : 12, dt);
    const libre = postura === "pie" || postura === "sentada";
    const [, { brazos: dePie = {}, ...propios } = {}, cara = {}] = gesto?.[paso] ?? [];
    const huesos = postura === "pie" ? { ...dePie, ...propios } : propios; // sentada, esas manos siguen en el regazo
    siente = estado === "hablando" ? 1.5 : Math.max(0, siente - dt);
    repetido = Math.max(0, repetido - dt);
    if (!siente) animo = ANIMOS.normal;
    const base = POSTURAS[postura], pose = libre ? conversar(dt) : {};
    animarManos([0, 1].map((m) => huesos.manos?.[m] ?? pose.manos?.[m] ?? base.manos?.[m]), dt, t, vida);
    const dormida = postura === "dormida", sigue = dormida ? 0 : 1;
    // Si está contigo, te mira a ti; si no, sigue el cursor.
    if (punto && (punto.queda -= dt) <= 0) punto = null;
    const foco = punto ?? cursor, contigo = libre && estado !== "reposo", curioso = sigue * (contigo && !punto ? 0.3 : 1);
    const haciaX = THREE.MathUtils.clamp(foco.y * 0.22, -0.25, 0.3) * curioso, haciaY = THREE.MathUtils.clamp(foco.x * 0.35, -0.55, 0.55) * curioso;
    giro.x = acercar(giro.x, haciaX, 4, dt);
    giro.y = acercar(giro.y, haciaY, 4, dt);
    mirar(dt, contigo, vida);
    const acompana = gesto ? 0 : estado === "pensando" ? 0.2 : 0.4;
    for (const i of [0, 1]) sigueles[i] = acercar(sigueles[i], vista[i] * acompana * Math.PI / 180, 3.5, dt);
    ladeo = acercar(ladeo, postura === "colgando" ? THREE.MathUtils.clamp(empuje, -0.45, 0.45) : 0, 6, dt);
    empuje *= Math.exp(-5 * dt);
    const respira = Math.sin(t * (dormida ? 1.1 : 1.7)) * vida * (dormida ? 1.8 : 1), peso = apoyarse(dt, vida);
    const enfasis = estado === "hablando" ? vida : 0, cuelga = postura === "colgando" ? vida : 0;
    const extra = {
      hips: [0, 0, peso * 0.05 + ladeo], spine: [respira * 0.012, giro.y * 0.12, -peso * 0.055 - ladeo * 0.3],
      chest: [respira * 0.018, giro.y * 0.12, -peso * 0.02],
      neck: [giro.x * 0.35 - sigueles[1] * 0.35, giro.y * 0.3 + sigueles[0] * 0.35, 0],
      head: [giro.x * 0.65 - sigueles[1] * 0.65 + boca * 0.05 * enfasis, giro.y * 0.55 + sigueles[0] * 0.65, peso * 0.035 - ladeo * 0.4],
      leftShoulder: [0, 0, respira * 0.012], rightShoulder: [0, 0, -respira * 0.012],
      ...Object.fromEntries([["left", 0], ["right", 5]].flatMap(([lado, k]) => [
        [`${lado}UpperArm`, [vaiven(t, k) * 0.02 * vida, 0, vaiven(t, k + 1) * 0.015 * vida]],
        [`${lado}LowerArm`, [0, vaiven(t, k + 2) * (0.03 + 0.05 * enfasis) * vida, 0]],
        [`${lado}Hand`, [0, vaiven(t, k + 3) * 0.05 * vida, vaiven(t * 1.2, k + 4) * (0.06 + 0.08 * enfasis) * vida]],
      ])),
      leftUpperLeg: [Math.sin(t * 5) * 0.16 * cuelga, 0, 0], rightUpperLeg: [-Math.sin(t * 5) * 0.16 * cuelga, 0, 0],
      // Mece el pie que le queda en el aire; el otro solo si cuelga del borde de una ventana.
      rightLowerLeg: [postura === "sentada" ? vaiven(t * 1.6, 9) * 0.09 * vida : 0, 0, 0],
      rightFoot: [postura === "sentada" ? vaiven(t * 1.6 - 0.5, 9) * 0.14 * vida : 0, 0, 0],
      leftLowerLeg: [postura === "sentada" && !enCojin ? vaiven(t, 12) * 0.06 * vida : 0, 0, 0],
    };
    for (const [n, a] of Object.entries(actual)) {
      const pierna = /Leg|Foot/.test(n) && (traslado || postura === "sentada" || dormida);
      const deLaPostura = pierna ? piernasDe(n) : base[n] ?? BASE[n], suma = extra[n] ?? [0, 0, 0];
      // La cabeza y el tronco suman lo suyo a la postura; brazos y manos la reemplazan.
      const suyo = huesos[n] ?? pose[n], sumar = /head|neck|spine/.test(n);
      // El hombro empieza y la muñeca lo sigue: si todo llega a la vez, parece una máquina.
      const fuerza = pierna && traslado ? 30 : (/Hand/.test(n) ? 9 : /LowerArm/.test(n) ? 10.5 : /Arm/.test(n) ? 12 : 9) * (gesto ? 0.95 : 0.7);
      const g = a.map((r, i) => {
        const meta = suyo ? (suyo[i] ?? 0) + (sumar ? deLaPostura[i] ?? 0 : 0) : deLaPostura[i] ?? 0;
        r.meta = pierna ? meta : acercar(r.meta, meta, 9, dt); // la orden llega poco a poco: así arranca sin tirón
        return mover(r, r.meta, fuerza, dt);
      });
      const h = hueso(n), d = danzando?.[n];
      if (d) for (const i of [0, 1, 2]) g[i] += d[i];
      h.rotation.set((g[0] + suma[0]) * signo, g[1] + suma[1], (g[2] + suma[2]) * signo);
      if (g[3]) h.rotateX(g[3] * signo);
    }
    cadera1.set(0, 0, 0);
    reproducir(dt);
    plantar(dt);
    salto = Math.max(0, salto - dt * 2.6);
    const sentada = postura === "sentada" || dormida;
    // Baja justo lo que ceden las piernas, para que los pies no se hundan ni floten.
    if (traslado) bajada = baja * cede(actual.leftUpperLeg[0].x, actual.leftLowerLeg[0].x) / cede(SENTADA.leftUpperLeg[0], SENTADA.leftLowerLeg[0]);
    else bajada = acercar(bajada, sentada ? baja : 0, 6, dt);
    // Doblada sobre los muslos, la falda se queda corta: se alarga lo que hace falta para cubrirlos.
    for (const tela of telas) tela.scale.y = 1 + LARGO * bajada / baja;
    for (const j of caidas) j.settings.gravityPower = CAIDA * bajada / baja;
    vrm.scene.position.y = Math.sin(salto * Math.PI) * 0.035 * vida - bajada;
    tamano = acercar(tamano, traslado || sentada && enCojin ? 1 : 0, sentada || traslado ? 12 : 7, dt);
    cojin.visible = tamano > 0.02;
    cojin.scale.setScalar(Math.max(tamano, 0.001));

    const expresiones = vrm.expressionManager;
    if (expresiones) {
      const gestoCara = gesto ? cara : dormida ? { ojos: 1, relaxed: 0.3 } : postura === "colgando" ? { surprised: 0.45 } : siente ? animo.cara : ritmo && baile > 0.4 ? danza.cara ?? AL_BAILAR : CARAS[estado];
      for (const n of ["happy", "relaxed", "surprised", "angry", "sad", "ojos", "bostezo", ...PARTES]) {
        caras[n] = acercar(caras[n] ?? 0, gestoCara[n] ?? (dormida && n === "ojos" ? 1 : 0), gesto ? 10 : 5, dt);
        // La sonrisa le deja sitio a lo que está diciendo.
        if (formas[n]) formas[n].forEach(([malla, k]) => { malla.morphTargetInfluences[k] = caras[n] * (n.startsWith("MTH") ? 1 - 0.5 * boca : 1); });
        else if (n !== "ojos" && n !== "bostezo") expresiones.setValue(n, caras[n]);
      }
      const dice = estado === "hablando" ? labios(Math.min(0.15, Math.max(0, tarda - CUADRO) / 1000)) : [];
      ["aa", "ih", "ou", "ee", "oh"].forEach((n, i) => {
        vocales[i] = acercar(vocales[i], dice[i] ?? 0, 70, dt); // boca.py ya las trae suavizadas
        expresiones.setValue(n, Math.max(vocales[i], n === "aa" ? caras.bostezo : 0));
      });
      boca = Math.min(1, vocales.reduce((a, b) => a + b));
      parpadeo -= dt;
      const va = -parpadeo; // cierra rápido y abre más despacio; a veces parpadea dos veces
      const cierra = va <= 0 ? 0 : va < 0.06 ? va / 0.06 : va < 0.09 ? 1 : Math.max(0, 1 - (va - 0.09) / 0.13);
      if (va > 0.22) parpadeo = Math.random() < 0.15 ? 0.08 : (estado === "hablando" ? 1.4 : 2.4) + Math.random() * 3.4;
      const baja = Math.min(1, Math.max(0, -ojos[1] - 3) / 12) * 0.22; // al mirar abajo, el párpado acompaña
      expresiones.setValue("blink", Math.max(caras.ojos, cierra, baja) * (1 - Math.min(1, Math.max(caras.happy, caras.EYE_Joy, caras.EYE_Joy_L) * 1.5))); // ya los tiene cerrados
    }
    cabeza.getWorldPosition(p);
    // Al seguir el cursor los ojos llegan antes y más lejos que la cabeza. En un gesto suyo van con ella, salvo que esté contigo.
    q.set(0, 0, signo).applyQuaternion(hueso("head").getWorldQuaternion(qb));
    const llega = gesto && !contigo && !punto ? [Math.atan2(q.x, q.z) * 57 + vista[0] * 0.5, Math.asin(q.y) * 57 + vista[1] * 0.5]
      : [vista[0] + haciaY * 80, vista[1] - haciaX * 80];
    for (const i of [0, 1]) ojos[i] = acercar(ojos[i], llega[i], 24, dt);
    const [mx, my] = ojos.map((g) => 3 * Math.tan(THREE.MathUtils.clamp(g, -60, 60) * Math.PI / 180));
    mirada.position.set(p.x + mx, p.y + my, p.z + 3);
    vrm.update(dt);
    if (gorro || lluvia || cosa || bulto) {
      vrm.scene.updateMatrixWorld();
      cosa?.mover(dt, t, postura === "sentada" || dormida);
      bulto?.mover(dt, t);
      gorro?.mover(dt);
      lluvia?.mover(dt, t);
    }
    if (capa) {
      vrm.scene.updateMatrixWorld();
      // Una brisa muy leve, y el tirón cuando la arrastran por la pantalla.
      capa.mover(dt, { x: vaiven(t * 0.8, 21) * 0.35 * vida - empuje * 6, z: vaiven(t * 0.6, 27) * 0.3 * vida });
    }
  }

  let antes = performance.now(), quietud = false, pedido = 0;
  let tarda = CUADRO, hablado = null; // lo que tarda cada dibujo, y la cuenta de los que hizo mientras habla
  function cuadro(ahora) {
    pedido = requestAnimationFrame(cuadro);
    const paso = ahora - antes;
    if (paso < CUADRO * (postura === "dormida" ? 2 : 1) - 2) return; // dormida se mueve poco: gasta la mitad
    antes = ahora;
    tarda += (Math.min(paso, 300) - tarda) * 0.15;
    if (estado !== "hablando") hablado = null;
    else if (hablado) [hablado.n, hablado.peor] = [hablado.n + 1, Math.max(hablado.peor, paso)];
    else hablado = { n: 0, desde: ahora, peor: 0 };
    animar(Math.min(paso / 1000, 0.1), ahora / 1000);
    render.render(escena, camara);
  }
  pedido = requestAnimationFrame(cuadro);

  const enPantalla = (v) => {
    v.project(camara);
    return [(1 + v.x) / 2 * lienzo.clientWidth, (1 - v.y) / 2 * lienzo.clientHeight];
  };
  const libreDe = () => ["pie", "sentada"].includes(postura);
  const fijarse = (x, y, queda) => {
    const [cx, cy] = enPantalla(cabeza.getWorldPosition(p).add(q.set(0, craneo * 0.5, 0)));
    punto = { x: (x - cx) / lienzo.clientWidth, y: (y - cy) / lienzo.clientHeight, queda };
  };
  const accesorio = (cual) => (ojosQuietos.every(Boolean) ? crearAccesorio(cual, { vrm, escena, cabeza, quieta: cabezaQuieta, ojos: ojosQuietos, craneo, alto, quieto: quieto.matches }) : null);
  const ponerse = () => { cosa?.quitar(); cosa = bulto && conCosa === "libro" ? null : accesorio(conCosa); cambiaVista = 0; }; // con las manos ocupadas no lee
  return {
    // Detrás de un juego nadie la ve: dibujarla solo le quitaría fuerza al juego.
    parar(si) {
      if (si === quietud) return;
      quietud = si;
      cancelAnimationFrame(pedido);
      if (!si) { antes = performance.now(); pedido = requestAnimationFrame(cuadro); }
    },
    // Cómo se dibujó mientras hablaba: por segundo, y los milisegundos del que más tardó. Nada si habló muy poco.
    fluidez() {
      const s = hablado ? (antes - hablado.desde) / 1000 : 0;
      return s > 1.5 ? { porSegundo: Math.round(hablado.n / s), peor: Math.round(hablado.peor) } : null;
    },
    // Algo acaba de aparecer ahí, en puntos de la página, aunque quede fuera de ella.
    mirarA(x, y) { if (libreDe() && !punto) fijarse(x, y, 1.6); },
    // Lo apunta con la mano de ese lado. El brazo va un poco hacia delante: estirado del todo no cabe en su ventana.
    senalar(x, y) {
      if (!libreDe()) return;
      fijarse(x, y, 4.4);
      const s = punto.x < 0 ? 1 : -1, lado = s > 0 ? "right" : "left", frente = 0.75; // su mano derecha queda a la izquierda de quien la ve
      const sube = THREE.MathUtils.clamp(Math.atan2(-punto.y * lienzo.clientHeight, Math.abs(punto.x) * lienzo.clientWidth), -1.1, 1.1);
      const brazo = { [`${lado}UpperArm`]: [0, s * frente, -s * Math.atan(Math.tan(sube) * Math.cos(frente))], [`${lado}LowerArm`]: [0, s * 0.12, 0], [`${lado}Hand`]: [0, 0, 0],
        manos: s > 0 ? [, "senala"] : ["senala"] };
      empezar([[0.5, brazo, { relaxed: 0.4, BRW_Joy: 0.6 }], [3.5, brazo, { relaxed: 0.4, BRW_Joy: 1, MTH_Fun: 0.6 }], [0.4, , { relaxed: 0.6 }]]);
      proximo = 20;
    },
    // Lo que se está descargando.
    cargar(si) {
      if (si === Boolean(bulto)) return;
      bulto?.quitar();
      bulto = si ? accesorio("caja") : null;
      if (conCosa === "libro") ponerse();
    },
    cambiar(nuevo) {
      if (nuevo !== estado && nuevo !== "reposo" && AL_AZAR.includes(ultimo)) { gesto = null; ultimo = ""; }
      if (nuevo !== estado) [cambiarBrazos, callar] = [25, 0];
      estado = nuevo;
    },
    saludar() { salto = 1; },
    gesto(nombre) { empezar(nombre); proximo = 20; },
    // Lo mismo, por algo que acaba de pasar. Si enseguida habla con ese ánimo, no repite el gesto.
    reaccionar(nombre) {
      if (!GESTOS[nombre] || !["pie", "sentada"].includes(postura)) return;
      const suyo = Object.keys(ANIMOS).find((a) => ANIMOS[a].gesto === nombre);
      if (suyo) [ultimoAnimo, repetido] = [suyo, 10];
      empezar(nombre);
      proximo = 20;
    },
    // Empieza a sonar una frase. `actua`: es la primera con ese ánimo, y la acompaña con el cuerpo.
    sentir(nuevo, actua) {
      animo = ANIMOS[nuevo] ?? ANIMOS.normal;
      siente = 1.5;
      if (!actua || !animo.gesto || !["pie", "sentada"].includes(postura) || nuevo === ultimoAnimo && repetido) return;
      [ultimoAnimo, repetido] = [nuevo, 10]; // dos saludos seguidos sobran
      if (animo.salto) salto = 1;
      empezar(animo.gesto);
    },
    mimar(si) {
      if (si && !mimando) empezar("mimos");
      mimando = si;
      proximo = 20;
    },
    postura(nueva, sobreCojin = false) {
      if (nueva !== postura) {
        gesto = null;
        const seSienta = postura === "pie" && nueva === "sentada" && sobreCojin, sePara = postura === "sentada" && nueva === "pie" && enCojin;
        const m = grabados[seSienta ? "sentarse" : "pararse"];
        if (m && !quieto.matches && (seSienta || sePara)) {
          // Si se arrepiente a medio camino, sigue desde la altura en que va.
          const va = traslado?.baja ?? (seSienta ? 0 : 1), i = Math.max(0, m.baja.findIndex((b) => (seSienta ? b >= va : b <= va)));
          traslado = { a: nueva, m, t: i / m.porSegundo + (traslado && sePara ? DESCRUZA : 0), baja: va, pista: seSienta ? poner("sentarse", i / m.porSegundo, 0.3) : null };
        } else traslado = null;
      }
      [postura, enCojin] = [nueva, sobreCojin];
    },
    empujar(dx) { empuje += dx * 0.012; },
    // `periodo`: segundos entre golpes, 0 si ya no suena; `golpe`: en qué momento cayó uno, en segundos de performance.now.
    musica(periodo, golpe) {
      if (!periodo) { if (!sola) ritmo = null; return; }
      if (!ritmo) [compas, cambiaPaso] = [Math.floor(compas), 0];
      [ritmo, sola] = [{ periodo, golpe }, 0];
    },
    // Se lo pidieron: si no suena nada, baila un rato con la música que se imagina.
    bailar(si) {
      if (!si) [ritmo, sola] = [null, 0];
      else if (!ritmo) [ritmo, sola, cambiaPaso] = [{ periodo: 0.52, golpe: performance.now() / 1000 }, 20, 0];
    },
    bailando: () => baile > 0.6,
    // Lo que lleva por ser una fecha especial. `festejar` suelta el confeti.
    arreglar(cual, cae) {
      if (fecha === `${cual},${cae}`) return;
      fecha = `${cual},${cae}`;
      gorro?.quitar();
      lluvia?.quitar();
      gorro = crearGorro(cual, cabeza, cabezaQuieta, craneo);
      encuadrar();
      lluvia = quieto.matches ? null : crearLluvia(cae, alto, caja.min.y);
      if (lluvia) { escena.add(lluvia.malla); lluvia.soltar(); }
    },
    festejar() { lluvia?.soltar(); },
    // Lo que se pone para acompañarte: gafas, libro o vendas.
    llevar(cual) {
      if (conCosa === cual) return;
      conCosa = cual;
      ponerse();
    },
    // La altura, en la página, de la línea donde se sienta.
    asiento: () => enPantalla(p.set(0, asiento, 0))[1],
    cabeza() { cabeza.getWorldPosition(p); p.y += craneo * 0.5; return enPantalla(p); },
    // Devuelve qué parte de su cuerpo hay bajo el cursor, y de paso hace que lo mire.
    apuntar(x, y) {
      const w = lienzo.clientWidth, h = lienzo.clientHeight;
      cabeza.getWorldPosition(p);
      const [cx, cuello] = enPantalla(q.copy(p));
      const [, coronilla] = enPantalla(q.set(p.x, p.y + craneo, p.z));
      const grande = cuello - coronilla;
      if (!(grande > 0)) return "";
      const cy = cuello - grande * 0.5;
      cursor = { x: (x - cx) / w, y: (y - cy) / h };
      if (Math.hypot(x - cx, (y - cy) * 0.9) < grande * 0.62) return y < cy ? "cabeza" : "cara";
      const [tx, talle] = enPantalla(cadera.getWorldPosition(q));
      const [, suelo] = enPantalla(q.set(0, caja.min.y, 0));
      const ancho = (suelo - coronilla) * 0.13;
      const [[ax, medio], [bx]] = rodillas.map((r) => enPantalla(r.getWorldPosition(q)));
      const rx = (ax + bx) / 2;
      if (y < cuello || y > suelo) return "";
      if (y > medio) return Math.abs(x - rx) < ancho ? "botas" : "";
      return x > tx - ancho && x < tx + ancho || y > talle && (x - tx) * (x - rx) < 0 ? "cuerpo" : "";
    },
  };
}

// Un puf donde sentarse, a juego con la interfaz.
function crearCojin(alto, radio) {
  const r = alto * 0.16, perfil = [[0, 0], [radio * 0.86, 0], [radio * 0.97, r * 0.5], [radio, alto * 0.45], [radio * 0.98, alto - r], [radio * 0.88, alto - r * 0.25], [radio * 0.6, alto], [0, alto]];
  const curva = new THREE.SplineCurve(perfil.slice(1, -1).map(([x, y]) => new THREE.Vector2(x, y))).getPoints(28);
  const tela = new THREE.Mesh(new THREE.LatheGeometry([new THREE.Vector2(0, 0), ...curva, new THREE.Vector2(0, alto)], 48),
    new THREE.MeshStandardMaterial({ color: 0x4a2a36, roughness: 0.95 }));
  const grupo = new THREE.Group();
  grupo.add(tela);
  for (const y of [alto - r * 0.8, r * 0.8]) {
    const cordon = new THREE.Mesh(new THREE.TorusGeometry(radio * 0.985, radio * 0.025, 8, 48),
      new THREE.MeshStandardMaterial({ color: 0xb08a4a, roughness: 0.6 }));
    cordon.rotation.x = Math.PI / 2;
    cordon.position.y = y;
    grupo.add(cordon);
  }
  return grupo;
}

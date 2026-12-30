import { crearPersonaje } from "./personaje.js";

const $ = (id) => document.getElementById(id);
const ACCIONES = {
  poner_musica: "Poner música", reconocer_cancion: "Reconocer la canción", reconocer_voz: "Reconocer tu voz", estado_pc: "Consultar el estado del PC", memoria_ram: "Cuidar la memoria del PC", buscar_archivos: "Buscar archivos",
  listar_carpeta: "Ver una carpeta", leer_archivo: "Leer un archivo",
  abrir_aplicacion: "Abrir un programa", abrir_web: "Abrir una página", abrir_archivo: "Abrir un archivo",
  escribir_archivo: "Guardar un archivo", mover_archivo: "Mover un archivo",
  archivos_seleccionados: "Ver qué archivos marcaste", mover_varios: "Mover archivos", comprimir: "Comprimir archivos",
  descomprimir: "Descomprimir", convertir_a_pdf: "Pasar a PDF", guardar_captura: "Guardar una captura", pegar_archivos: "Pegar archivos",
  enviar_a_papelera: "Enviar a la papelera", controlar_sonido: "Controlar el sonido",
  ajustar_volumen: "Cambiar el volumen", volumen_musica: "Cambiar el volumen de la música", ventanas_abiertas: "Ver qué está abierto",
  controlar_ventana: "Manejar una ventana", ver_pantalla: "Mirar tu pantalla",
  leer_portapapeles: "Leer lo que copiaste", leer_seleccion: "Leer lo que marcaste", navegador: "Mirar tu navegador", copiar_texto: "Copiar un texto", escribir_texto: "Escribir por ti", usar_raton: "Usar el mouse", atajo_teclado: "Pulsar un atajo",
  abrir_configuracion: "Abrir la configuración", energia: "Energía del PC",
  recuperar_version: "Recuperar la versión anterior", enviar_whatsapp: "Enviar un WhatsApp",
  consultar_apuntes: "Buscar en tus apuntes", abrir_apunte: "Abrir un apunte",
  anotar_repaso: "Anotar cómo te fue", que_repasar: "Ver qué te toca repasar",
  jugar: "Jugar", pensar_vgc: "Pensar la partida", grabar_clase: "Grabar la clase", resumir_clase: "Resumir la clase",
  agregar_apunte: "Agregar a tus apuntes", quitar_apunte: "Quitar de tus apuntes",
  poner_recordatorio: "Poner un recordatorio", anotar_pendiente: "Anotar para preguntarte después", ver_recordatorios: "Ver los recordatorios",
  quitar_recordatorio: "Quitar un recordatorio", pausar_avisos: "Pausar los avisos",
  encargo: "Encargo largo", regla: "Dejar algo para después", mesa: "Lo que tienes abierto", anotar_fallo: "Anotar lo que salió mal", mandar_al_celular: "Mandar a tu celular",
  deshacer: "Deshacer lo último", activar_modo: "Cambiar de modo", guardar_modo: "Guardar un modo", quitar_modo: "Quitar un modo",
  resumen_del_dia: "Ver cómo viene el día", cierre_del_dia: "Cerrar el día", tareas: "Tus tareas", horario: "Tu horario", gastos: "Tus gastos",
  historia: "El cuaderno de tu historia", lectura: "El club de lectura", consultar_medicina: "Buscar en fuentes médicas", clima: "Consultar el clima",
  recordar_charlas: "Repasar lo que hablamos", olvidar_charlas: "Borrar charlas",
  recordar: "Recordar algo de ti", olvidar: "Olvidar algo de ti",
  guardar_contacto: "Guardar un contacto", ver_contactos: "Ver los contactos",
  gmail: "Gmail", calendario: "Calendario", drive: "Drive",
  copiar_archivo: "Copiar un archivo", crear_carpeta: "Crear una carpeta",
  arreglarse: "Cambiar cómo se ve", ejecutar_comando: "Ejecutar un comando", truco: "Un truco suyo", programas: "Ver qué programas tiene", delegar: "Pasárselo a un ayudante", usar_programa: "Usar otro programa", buscar_web: "Buscar en internet",
};
const ESTADOS = { espera: "Espera tu permiso", en_curso: "En curso", hecha: "Hecho", negada: "No permitido",
                  fallo: "No se pudo", interrumpida: "Interrumpido" };

let canal, personaje, s = null; // s: último estado que mandó el servidor
let permisoId = null, respuesta = null, turno = 0, atentaHasta = 0, relojGlobo = 0, relojAtenta = 0;
const mandar = (m) => canal?.readyState === 1 && canal.send(JSON.stringify(m));

// ----- Voz: reproduce las frases en orden y mide su volumen para mover la boca -----
const audio = new AudioContext();
// En un juego Lena queda detrás: un sonido corto dice «te oí».
function campana() {
  audio.resume();
  [[660, 0], [880, 0.09]].forEach(([tono, cuando]) => {
    const nota = audio.createOscillator(), volumen = audio.createGain(), t = audio.currentTime + cuando;
    nota.frequency.value = tono;
    volumen.gain.setValueAtTime(0, t);
    volumen.gain.linearRampToValueAtTime(0.12, t + 0.015);
    volumen.gain.exponentialRampToValueAtTime(0.001, t + 0.22);
    nota.connect(volumen).connect(audio.destination);
    nota.start(t);
    nota.stop(t + 0.25);
  });
}
let luce = ""; // lo último que se le contó a la barra
let pausada = false; // a media frase, porque le están hablando encima
const salida = audio.createGain();
salida.connect(audio.destination);
let fuentes = [], finAudio = 0, cadena = Promise.resolve();

// Cuánto hace ahora de cada forma de boca (a, i, u, e, o). La calcula boca.py: 60 momentos por segundo, de 0 a 255.
// `atraso`: segundos de más que tarda en verse cada dibujo cuando el PC está muy ocupado.
function labios(atraso = 0) {
  // Los labios se adelantan un poquito al sonido, y con audífonos inalámbricos el sonido llega más tarde.
  const t = audio.currentTime - (audio.outputLatency || 0) + 0.04 + atraso;
  const f = fuentes.find((f) => t >= f.empieza && t < f.empieza + f.buffer.duration);
  if (!f) return [0, 0, 0, 0, 0];
  const momento = (t - f.empieza) * 60, i = Math.floor(momento), k = momento - i;
  return [0, 1, 2, 3, 4].map((v) => ((f.boca[i * 5 + v] ?? 0) * (1 - k) + (f.boca[i * 5 + 5 + v] ?? 0) * k) / 255);
}

async function reproducir({ wav, turno: suyo, volumen = 1, animo, gesto, boca }) {
  const bytes = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const datos = await audio.decodeAudioData(bytes(wav).buffer);
  if (suyo !== turno) return;
  if (!pausada) await audio.resume();
  const fuente = audio.createBufferSource();
  fuente.buffer = datos;
  fuente.boca = bytes(boca);
  fuente.connect(salida);
  salida.gain.value = volumen;
  fuente.onended = () => {
    fuentes = fuentes.filter((f) => f !== fuente);
    if (!fuentes.length) porToque = false;
    if (!fuentes.length && suyo === turno) { mandar({ tipo: "hablando", si: false, turno, dibujo: personaje?.fluidez() }); actualizar(); }
  };
  finAudio = Math.max(finAudio, audio.currentTime + 0.02);
  fuente.start(fuente.empieza = finAudio);
  // La cara cambia un poco antes de que suene: así parece que la frase le sale de adentro.
  fuente.reloj = setTimeout(() => personaje?.sentir(animo, gesto), (finAudio - audio.currentTime) * 1000 - 120);
  finAudio += datos.duration + 0.12;
  if (!fuentes.length) mandar({ tipo: "hablando", si: true });
  fuentes.push(fuente);
  actualizar();
}

function seguir() {
  if (pausada) audio.resume();
  pausada = false;
}

function callar() {
  porToque = false;
  const sonando = fuentes;
  fuentes = [];
  finAudio = 0;
  for (const f of sonando) { clearTimeout(f.reloj); f.onended = null; f.stop(); }
  seguir();
  if (sonando.length) personaje?.sentir("normal");
}

// ----- Interfaz -----
function actualizar() {
  const atenta = performance.now() < atentaHasta;
  const nombre = s?.ajustes.nombre ?? "Lena";
  const [estado, texto] =
    !s ? ["reposo", "Despertando"] :
    permisoId ? ["permiso", "Necesita tu permiso"] :
    !$("clase").hidden ? ["atenta", "Te escucha"] :
    s.dicta ? ["atenta", "Dictando"] :
    pausada ? ["atenta", "Te escucha"] :
    fuentes.length ? ["hablando", "Hablando"] :
    s.ocupada ? ["pensando", "Pensando"] :
    s.prepara ? ["pensando", "Preparando la voz"] :
    !s.ajustes.microfono ? ["reposo", "Micrófono apagado"] :
    atenta ? ["atenta", "Te escucha"] :
    ["reposo", `Di «${nombre}»`];
  document.body.dataset.estado = estado;
  const ahora = estado === "reposo" && s && !s.ajustes.microfono ? "apagada" : estado;
  if (ahora !== luce && canal?.readyState === 1) mandar({ tipo: "luce", estado: luce = ahora });
  $("estado").textContent = texto;
  personaje?.cambiar(estado);
  $("detener").hidden = !(s?.ocupada || s?.prepara || fuentes.length);
  colocarMenu(); // el texto del estado le cambia el ancho
  if (!s) return;
  const micro = s.ajustes.microfono;
  $("microfono").classList.toggle("apagado", !micro);
  $("microfono").setAttribute("aria-pressed", micro);
  $("microfono").querySelector("use").setAttribute("href", `iconos.svg#${micro ? "micro" : "micro-no"}`);
  $("cuenta-texto").textContent = s.conectando ? "Termina de entrar en la página que se abrió en tu navegador."
    : !s.con_plan ? (s.conectada ? "Usa tu cuenta de API de Claude, que cobra por uso."
      : "Ahora solo entiende órdenes simples. Conecta tu cuenta de Claude Console para que piense con Claude: cobra por uso, y no sirve la suscripción de claude.ai.")
    : s.conectada ? "Usa tu cuenta de Claude. Comparte los límites de tu plan, sin clave de API."
    : "Ahora solo entiende órdenes simples. Conecta tu cuenta para que piense con Claude, usando los límites de tu plan.";
  personaje?.arreglar(s.lleva.gorro, s.lleva.cae);
  personaje?.llevar(s.lleva.cosa ?? "");
  personaje?.cargar(Boolean(s.carga));
  $("a-avisos").checked = s.ajustes.avisos;
  $("a-baila").checked = s.ajustes.baila;
  $("a-gustos").checked = s.ajustes.gustos;
  $("a-charlas").checked = s.ajustes.charlas;
  $("a-inicia").checked = s.ajustes.inicia;
  $("a-reacciona").checked = s.ajustes.reacciona;
  $("a-discreta").checked = s.ajustes.discreta;
  $("a-fallos").checked = s.ajustes.fallos;
  const t = s.telegram;
  $("a-telegram-nota").textContent = t.vinculado ? `Puedes hablarle desde el celular, en tu chat con @${t.bot}: texto, notas de voz, fotos y archivos. Solo te hace caso a ti.`
    : t.conectado ? `Abre @${t.bot} en Telegram, en tu celular, y mándale este código. Vale por 15 minutos.`
    : "Hablarle desde el celular, por Telegram. En la app, busca BotFather, escríbele /newbot, ponle un nombre y copia aquí la clave que te da. Queda cifrada en tu PC. Lo que le escribas pasa por los servidores de Telegram: no mandes por ahí datos de pacientes ni contraseñas.";
  $("a-telegram-campo").hidden = t.conectado;
  $("a-telegram-codigo").hidden = !t.codigo;
  $("a-telegram-codigo").textContent = t.codigo.replace(/(...)(...)/, "$1 $2");
  $("a-telegram-fallo").hidden = !t.fallo;
  $("a-telegram-fallo").textContent = t.fallo;
  $("otro-codigo").hidden = !t.conectado || t.vinculado;
  $("salir-telegram").hidden = !t.conectado;
  $("a-dictar-campo").hidden = $("a-dictar-nota").hidden = !s.puede_dictar;
  const d = s.tocadiscos;
  $("a-disco-nota").textContent = !d.hace_falta && d.donde === "Pear" ? (d.suya ? "La música suena en Pear, por detrás y con tu cuenta de YouTube Music: tus listas y tus me gusta son los de siempre."
      : "La música suena en Pear, por detrás. Falta que entres a tu cuenta para usar tu Premium: dile a Lena «abre Pear» y entra ahí. La contraseña la escribes en la página de Google; Lena no la ve.")
    : !d.hace_falta && !d.entrando ? "La música suena en Nuclear, por detrás y sin anuncios. Tus listas y tus me gusta están en este PC: no hace falta ninguna cuenta."
    : !d.puede ? "Para poner música falta instalar Zen."
    : d.entrando ? "Entra a tu cuenta en la ventana de Zen que se abrió. Cuando termines se cierra sola."
    : d.cuenta ? "La música suena por detrás, con tu cuenta, sin abrir ventanas ni pestañas. También puede dar me gusta, armar tus listas y ver qué has oído."
    : "La música suena por detrás, sin abrir ventanas ni pestañas. Entra a tu cuenta una vez para que use tu Premium: sin ella salen anuncios, y no puede poner ni armar tus listas ni dar me gusta. La contraseña la escribes en la página de Google; Lena no la ve.";
  $("entrar-disco").hidden = !d.hace_falta || !d.puede || d.cuenta || d.entrando;
  $("salir-disco").hidden = !d.cuenta;
  $("a-se-arregla").checked = s.ajustes.se_arregla;
  $("a-tu-voz").hidden = !s.puede_conocerla;
  $("a-solo-dueno").checked = s.ajustes.solo_dueno;
  $("a-solo-dueno").disabled = !s.conoce_voz;
  $("a-solo-dueno-nota").textContent = !s.conoce_voz
    ? "Todavía no conoce tu voz. Lee ocho frases y podrás interrumpirla, seguir la charla sin repetir su nombre, y no le hará caso a la tele. Guarda números, no el audio."
    : s.ajustes.solo_dueno ? "Ignora la tele, las canciones y a otras personas." : "Le hace caso a cualquiera que la llame por su nombre.";
  $("aprender-voz").textContent = s.conoce_voz ? "Enseñarle mi voz otra vez" : "Enseñarle mi voz";
  $("olvidar-voz").hidden = !s.conoce_voz;
  const { faltan, de, sabe } = s.pronuncia;
  $("a-pronuncia-nota").textContent = faltan === de
    ? "Léele unos textos en español y en inglés, a tu manera, y aprende cómo dices tú cada cosa: si «Pride» te suena «prai», sabrá que es Pride. Guarda palabras, no el audio."
    : faltan ? `Le has leído ${de - faltan} de ${de} frases. Puedes seguir donde quedaste.` : "Ya le leíste todo. Otra vuelta la afina más.";
  $("aprender-pronuncia").textContent = faltan === de ? "Enseñarle cómo pronuncio" : faltan ? "Seguir enseñándole cómo pronuncio" : "Leerle los textos otra vez";
  $("olvidar-pronuncia").hidden = !sabe;
  const leido = s.lecturas.es + s.lecturas.en, e = s.entrena, bien = (x) => Math.round(100 * (1 - x));
  $("a-lectura-nota").textContent = leido < 1
    ? "Léele en voz alta una novela o tu historia: te sigue y al final la comentan. Guarda la grabación solo en este PC, para entrenar su oído con tu voz."
    : `Le has leído ${duracion(leido)}${s.lecturas.en >= 30 ? `, ${duracion(s.lecturas.en)} de eso en inglés` : ""}. ` + (e.ahora ? "Está entrenando: puedes seguir usando el PC."
      : e.ultimo.mejoro !== null && leido < e.ultimo.leido + 300 ? (e.suyo ? `Ya usa el oído entrenado con tu voz: de cada 100 palabras te entendía ${bien(e.ultimo.antes)}, y ahora ${bien(e.ultimo.despues)}.`
        : e.ultimo.mejoro ? "Volvió al oído de antes. Puedes entrenarlo otra vez cuando quieras."
        : "El último entrenamiento no le sirvió. Con más lecturas puede probar otra vez.")
      : leido < e.minimo ? "Desde 10 minutos puede entrenar su oído; con 20 o 30 aprende más." : "Ya puede entrenar su oído. El PC queda más lento mientras tanto, y si no mejora sigue con el de ahora.")
      + " Las grabaciones están solo en este PC.";
  $("entrenar-oido").hidden = !e.puede || e.ahora || leido < e.minimo;
  $("oido-de-antes").hidden = !e.suyo || e.ahora;
  $("borrar-lecturas").hidden = leido < 1;
  $("a-avisos-nota").textContent = !s.ajustes.avisos ? "Los recordatorios que le pidas siguen sonando."
    : !s.con_plan ? "Avisa de los correos de Outlook, apenas sale su notificación. Google Calendar y Gmail necesitan una cuenta de claude.ai, y aquí se usa la API."
    : !s.conectada ? "Necesita tu cuenta de Claude, con Google conectado."
    : `${s.revisado || "Aún no ha revisado."} Mira cada 15 minutos mientras usas el PC. Los de Outlook, apenas sale su notificación.`;
  $("conectar").hidden = s.conectada;
  $("conectar").disabled = s.conectando;
}

function globo(texto, clase = "") {
  clearTimeout(relojGlobo);
  $("globo").className = `tarjeta ${clase}`;
  $("globo").textContent = texto.trim();
  $("globo").hidden = !texto.trim() || !$("panel").hidden;
  $("globo").scrollTop = $("globo").scrollHeight;
  esconderGlobo();
}

function esconderGlobo() {
  clearTimeout(relojGlobo);
  relojGlobo = setTimeout(() => {
    if (fuentes.length || s?.ocupada || s?.prepara) esconderGlobo(); else $("globo").hidden = true;
  }, 6000);
}

function anotar(clase, texto) {
  const li = document.createElement("li");
  li.className = clase;
  li.textContent = texto;
  $("registro").append(li);
  while ($("registro").children.length > 300) $("registro").firstChild.remove();
  $("registro").scrollTop = $("registro").scrollHeight;
  return li;
}

function anotarAccion({ id, nombre, resumen, estado }) {
  let li = document.getElementById(`accion-${id}`);
  if (!li) {
    li = anotar("accion", "");
    li.id = `accion-${id}`;
    li.append(...["titulo", "resultado", "resumen"].map((c) => Object.assign(document.createElement("span"), { className: c })));
    li.children[0].textContent = ACCIONES[nombre] ?? nombre;
    li.children[2].textContent = resumen;
    respuesta = null; // lo que diga después va debajo de la acción
  }
  li.dataset.estado = estado;
  li.children[1].textContent = ESTADOS[estado];
  if (estado === "hecha" && ["recordar", "olvidar"].includes(nombre)) mandar({ tipo: "memoria" });
  if (estado === "en_curso") globo(`${ACCIONES[nombre] ?? nombre}…`, "aparte");
}

function cerrarPermiso() {
  permisoId = null;
  $("permiso").hidden = true;
}

function abrirPanel(cual) {
  const abierto = !$("panel").hidden && !$(cual).hidden;
  $("panel").hidden = abierto;
  if (abierto) return;
  $("registro").hidden = cual !== "registro";
  $("ajustes").hidden = cual !== "ajustes";
  $("dia").hidden = cual !== "dia";
  if (cual === "dia") mandar({ tipo: "dia", orden: "hoy" });
  if (cual === "ajustes") mandar({ tipo: "gasto_voz" });
  $("panel-titulo").textContent = { registro: "Historial", ajustes: "Ajustes", dia: "Mi día" }[cual];
  $("globo").hidden = true;
  $("a-nombre").value = s?.ajustes.nombre ?? "";
  $("a-velocidad").value = s?.ajustes.velocidad ?? 1;
  if (s) {
    $("a-idioma").value = s.ajustes.idioma;
    $("a-minutos").value = s.ajustes.avisos_minutos;
    $("a-desde").value = s.ajustes.silencio_desde;
    $("a-hasta").value = s.ajustes.silencio_hasta;
    $("a-descanso").value = s.ajustes.descanso_minutos;
    $("a-dictar").value = s.ajustes.dictar;
    $("a-correos").value = s.ajustes.correos_de.join("\n");
  }
  $("registro").scrollTop = $("registro").scrollHeight;
  if (cual !== "registro") mandar({ tipo: "ventana", orden: "teclado" }); // para poder escribir en lo que se abrió
  if (cual !== "ajustes") return;
  mandar({ tipo: "memoria" });
}

let vocesPuestas = "";
function ponerVoces({ voces, ajustes, clave_voz: hayClave }) {
  const huella = JSON.stringify([voces, ajustes.voz, ajustes.voz_cubre, hayClave]);
  if (huella === vocesPuestas) return; // rehacer la lista la cerraría mientras se usa
  vocesPuestas = huella;
  const opciones = [{ id: "", nombre: "Básica (del PC, sin internet)" }, ...voces];
  $("a-voz").replaceChildren(...opciones.map(({ id, nombre }) => new Option(nombre, id, false, id === ajustes.voz)));
  $("a-voz-campo").hidden = !voces.length;
  const suplentes = voces.filter(({ id }) => !id.startsWith("fish-"));
  $("a-voz-cubre").replaceChildren(...[{ id: "", nombre: "La que escoge Lena (Larissa)" }, ...suplentes].map(({ id, nombre }) => new Option(nombre, id, false, id === ajustes.voz_cubre)));
  $("a-voz-cubre-campo").hidden = $("a-voz-cubre-nota").hidden = !ajustes.voz.startsWith("fish-") || !suplentes.length;
  $("olvidar-clave").hidden = !hayClave;
}

let fichasPuestas = "";
function ponerFichas(fichas) {
  const huella = JSON.stringify(fichas);
  if (huella === fichasPuestas) return;
  fichasPuestas = huella;
  $("fichas").hidden = !fichas.length;
  $("fichas").replaceChildren(...fichas.map(({ id, texto, quitar, viva }) => {
    const li = Object.assign(document.createElement("li"), { className: viva ? "tarjeta viva" : "tarjeta", textContent: texto });
    if (!quitar) return li;
    const boton = Object.assign(document.createElement("button"), { type: "button", className: "icono", title: quitar });
    boton.setAttribute("aria-label", quitar);
    boton.innerHTML = '<svg><use href="iconos.svg#cerrar"/></svg>';
    boton.onclick = () => mandar({ tipo: "quitar_ficha", id });
    li.append(boton);
    return li;
  }));
}

const duracion = (seg) => seg < 60 ? `${Math.round(seg)} segundos` : seg < 90 ? "1 minuto" : `${Math.round(seg / 60)} minutos`;

// El modo lectura: el libro en pantalla, y por dónde va. Los mensajes de avance solo traen `va`.
let palabras = [], primera = 0;
function leyendo({ libros, capitulos, libro, titulo, desde, parrafos, va, leido = 0, guardado, perdido, fin, error, cerrada }) {
  if (parrafos === undefined && va !== undefined) {
    if (!palabras.length) return;
    marcarLectura(va);
    $("clase-graba").textContent = perdido ? "Me perdí. Sigue leyendo desde lo subrayado." : `Grabando en este PC · ${duracion(leido)}`;
    return;
  }
  $("clase").hidden = Boolean(cerrada);
  palabras = [];
  if (cerrada) return;
  $("panel").hidden = $("globo").hidden = $("escribir").hidden = $("clase-fallas").hidden = true;
  const escoge = libros ?? capitulos;
  $("clase-titulo").textContent = error ? "No se puede todavía" : libros ? "Modo lectura" : fin ? "Gracias por leerme" : titulo;
  $("clase-frase").hidden = Boolean(parrafos);
  $("clase-frase").textContent = error ?? (capitulos ? "¿Desde dónde empiezas?" : fin ? `Me leíste ${duracion(leido)} con claridad.`
    : libros?.length ? "¿Qué me vas a leer?" : "No encontré libros. Pon un EPUB en Descargas, o dime cuál archivo quieres leerme.");
  $("clase-nota").textContent = libros ? "Mientras lees guardo tu voz, solo en este PC, para entrenar mi oído. La borras en Ajustes cuando quieras."
    : fin ? `En total llevas ${duracion(guardado)}. ${guardado < 1200 ? "Con 20 o 30 minutos ya hay para entrenar mi oído." : "Ya hay para entrenar mi oído."}` : "";
  $("clase-grupos").hidden = !escoge?.length;
  $("clase-grupos").className = "lista";
  $("clase-grupos").replaceChildren(...(escoge ?? []).map((x) => {
    const b = Object.assign(document.createElement("button"), { type: "button", textContent: x.nombre });
    if (x.nota) b.append(Object.assign(document.createElement("span"), { textContent: x.nota }));
    b.onclick = () => mandar({ tipo: "lectura", orden: "empezar", libro: libro ?? x.id, ...(capitulos && { desde: x.desde }) });
    return b;
  }));
  $("clase-libro").hidden = $("clase-graba").hidden = !parrafos;
  $("saltar-clase").hidden = !parrafos;
  $("saltar-clase").textContent = "Saltar párrafo";
  $("otro-texto").hidden = true;
  $("saltar-clase").dataset.canal = $("cerrar-clase").dataset.canal = "lectura";
  $("cerrar-clase").textContent = parrafos ? "Dejar aquí" : escoge ? "Cerrar" : "Listo";
  $("cerrar-clase").dataset.orden = parrafos ? "dejar" : "";
  if (!parrafos) return;
  primera = desde;
  $("clase-libro").replaceChildren(...parrafos.map((texto) => {
    const p = document.createElement("p");
    for (const palabra of texto.split(" ")) {
      const w = Object.assign(document.createElement("span"), { textContent: palabra });
      palabras.push(w);
      p.append(w, " ");
    }
    return p;
  }));
  $("clase-libro").scrollTop = 0;
  $("clase-graba").textContent = "Lee cuando quieras, como hablas siempre. Te sigo.";
  marcarLectura(va);
}
function marcarLectura(va) {
  const aqui = va - primera;
  palabras.forEach((w, i) => { w.className = i < aqui ? "leida" : i < aqui + 3 ? "sigue" : ""; });
  const caja = $("clase-libro"), w = palabras[aqui];
  if (w) caja.scrollTo({ top: w.offsetTop - caja.clientHeight / 3, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}
const crear = (etiqueta, clase, texto = "") => Object.assign(document.createElement(etiqueta), { className: clase, textContent: texto });
function equis(que, alPulsar) {
  const boton = crear("button", "icono");
  boton.type = "button";
  boton.title = que;
  boton.setAttribute("aria-label", que);
  boton.innerHTML = '<svg><use href="iconos.svg#cerrar"/></svg>';
  boton.onclick = alPulsar;
  return boton;
}
const DE = { calendario: "Calendario", recordatorio: "Recordatorio" };
function ponerDia({ titulo, dia, bloques, tareas, gastos }) {
  $("dia-titulo").textContent = titulo;
  const ahora = new Date(), hora = ahora.toTimeString().slice(0, 5);
  const esHoy = dia === new Date(ahora - ahora.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
  $("dia-bloques").replaceChildren(...bloques.map((b) => {
    const li = crear("li", esHoy && b.hasta && b.desde <= hora && hora < b.hasta ? "ahora" : esHoy && b.desde && (b.hasta || b.desde) < hora ? "ya" : "");
    li.append(crear("span", "hora", b.desde ? (b.hasta ? `${b.desde} – ${b.hasta}` : b.desde) : "Todo el día"), crear("span", "que", b.que));
    if (DE[b.de]) li.lastChild.append(crear("small", "", DE[b.de]));
    if (b.n) li.append(equis(`Quitar ${b.que} de este día`, () => mandar({ tipo: "dia", orden: "quitar_bloque", n: b.n })));
    return li;
  }));
  $("dia-tareas").replaceChildren(...tareas.map((t) => {
    const li = crear("li", t.hecha ? "hecha" : ""), marca = crear("label", ""), caja = document.createElement("input");
    caja.type = "checkbox";
    caja.checked = t.hecha;
    caja.onchange = () => mandar({ tipo: "dia", orden: "marcar", n: t.n, hecha: caja.checked });
    marca.append(caja, crear("span", "que", t.que));
    if (t.para && !t.hecha) marca.lastChild.append(crear("small", t.atrasada ? "tarde" : "", t.atrasada ? `Era para el ${t.para}` : t.para));
    li.append(marca);
    return li;
  }));
  $("dia-gastos").hidden = !gastos.total;
  $("dia-mes").textContent = `Gastos de ${gastos.mes}`;
  $("dia-total").textContent = gastos.presupuesto ? `${gastos.total} de ${gastos.presupuesto}` : gastos.total;
  $("dia-total").className = gastos.se_paso ? "tarde" : "";
  $("dia-gastos").lastElementChild.replaceChildren(...gastos.categorias.map((c) => {
    const li = crear("li", ""), barra = crear("i", "");
    barra.style.width = `${c.parte}%`;
    li.append(crear("span", "", c.nombre), crear("span", "valor", c.valor), barra);
    return li;
  }));
}

const recibir = {
  dia(m) {
    ponerDia(m);
    if (m.abrir && ($("panel").hidden || $("dia").hidden)) { abrirPanel("dia"); if (!m.titulo.startsWith("Hoy")) ponerDia(m); }
  },
  estado(m) {
    s = m;
    turno = m.turno;
    atentaHasta = performance.now() + m.atenta * 1000;
    clearTimeout(relojAtenta);
    relojAtenta = setTimeout(actualizar, m.atenta * 1000 + 50);
    document.title = m.ajustes.nombre;
    ponerVoces(m);
    ponerFichas(m.fichas ?? []);
  },
  usuario({ texto }) { respuesta = null; anotar("usuario", texto); globo(`«${texto}»`, "aparte"); },
  memoria({ texto }) { if (document.activeElement !== $("a-memoria")) $("a-memoria").value = texto; },
  aviso({ texto, detalle, en_voz: enVoz }) {
    respuesta = null;
    const todo = detalle ? `${texto}\n${detalle}` : texto;
    anotar("asistente", todo);
    globo(todo);
    personaje?.saludar();
    if (enVoz) campana();
  },
  felicitar({ texto, en_voz: enVoz }) {
    anotar("asistente", texto);
    globo(texto);
    personaje?.festejar();
    if (!enVoz) personaje?.gesto("aplauso");
  },
  // El golpe se oye un poco después de que el PC lo manda, y con audífonos inalámbricos bastante después.
  musica({ periodo, hace }) {
    const ahora = performance.now();
    if (periodo && !sonando && ahora - sonaba > 60_000 && postura !== "dormida") ultimoTrato = ahora; // se levanta a bailarla
    sonando = periodo > 0;
    sonaba = ahora;
    personaje?.musica(periodo, performance.now() / 1000 - hace + (audio.outputLatency || 0.03));
  },
  gasto_voz({ texto }) { $("a-voz-gasto").textContent = texto; $("a-voz-gasto").hidden = !texto; },
  cuentas({ fallos, tarda }) {
    $("a-fallos-nota").textContent = "Cuando dices «eso salió mal», repites algo o una orden falla, guarda qué oyó y qué hizo. Se queda en tu PC, sin audio."
      + (fallos ? ` Van ${fallos}. Para oírlos: «¿qué te ha salido mal?».` : "");
    $("borrar-fallos").hidden = !fallos;
    const seg = (x) => x.toLocaleString("es-CO", { maximumFractionDigits: 1 });
    $("a-tarda").hidden = !tarda.veces;
    if (tarda.veces) $("a-tarda").textContent = `Casi siempre te contesta en unos ${seg(tarda.total)} segundos desde que te callas: `
      + [["oir", "entenderte"], ["pensar", "pensar"], ["voz", "preparar la voz"]].filter(([k]) => k in tarda).map(([k, que]) => `${seg(tarda[k])} en ${que}`).join(", ") + ".";
  },
  bailar({ si }) { ultimoTrato = performance.now(); personaje?.bailar(si); },
  gesto({ cual, texto }) {
    personaje?.reaccionar(cual);
    if (texto && !fuentes.length && !s?.ocupada) globo(texto, "aparte");
  },
  quedo({ texto }) { setTimeout(() => globo(texto, "aparte"), 300); }, // la orden acaba de terminar y no contesta nada
  toque({ texto }) { porToque = true; globo(texto); },
  toma({ texto }) { // le soltaron algo encima, y queda oyendo qué hacer con eso
    personaje?.reaccionar("contenta");
    globo(texto);
    if (s?.ajustes.microfono) campana(); else if ($("escribir").hidden) $("abrir-texto").click();
  },
  // Va explicando algo y paró a pensar: se le muestra que lo sigue, sin contestarle.
  escuchando({ texto, espera }) {
    atentaHasta = performance.now() + (espera + 1) * 1000;
    clearTimeout(relojAtenta);
    relojAtenta = setTimeout(actualizar, (espera + 1) * 1000 + 50);
    globo(`…${texto.replace(/^\S*\s/, "")}…`, "aparte");
    actualizar();
  },
  abrir({ cual }) { // desde su botón en la barra
    if (cual !== "escribir") return abrirPanel(cual);
    if ($("escribir").hidden) return $("abrir-texto").click();
    mandar({ tipo: "ventana", orden: "teclado" });
    $("texto").focus();
  },
  llamada() { personaje?.saludar(); $("globo").hidden = true; campana(); },
  texto({ texto }) {
    if (!respuesta && !texto.trim()) return;
    respuesta ??= anotar("asistente", "");
    respuesta.textContent += texto;
    globo(respuesta.textContent);
  },
  audio(m) {
    cadena = cadena.then(() => reproducir(m)).catch((e) => console.error("audio:", e.message))
      .then(() => { if (s && m.turno === turno) s.prepara = m.faltan > 0; });
  },
  pausa() { pausada = true; audio.suspend(); },
  sigue() { seguir(); },
  extrano({ texto }) { if (!fuentes.length && !s?.ocupada) globo(texto, "aparte"); },
  clase({ n, de, frase, nota, error, cerrada, fin, aprendio, bien, fallas = [], pronuncia, grupo, grupos, leidas, faltan, habitos = [] }) {
    $("clase").hidden = Boolean(cerrada);
    if (cerrada) return;
    const canal = pronuncia ? "pronunciacion" : "aprender_voz";
    $("clase-libro").hidden = $("clase-graba").hidden = true;
    $("clase-frase").hidden = false;
    $("clase-grupos").className = "";
    $("saltar-clase").textContent = "Saltar esta";
    $("saltar-clase").dataset.canal = $("otro-texto").dataset.canal = canal;
    $("saltar-clase").hidden = !pronuncia || Boolean(fin || error || grupos);
    $("otro-texto").hidden = !(pronuncia && fin);
    $("clase-grupos").hidden = !grupos;
    $("clase-grupos").replaceChildren(...(grupos ?? []).map((g) => {
      const b = Object.assign(document.createElement("button"), { type: "button", textContent: g.nombre });
      b.append(Object.assign(document.createElement("span"), { textContent: g.leidas === g.de ? "Leído" : `${g.leidas} de ${g.de}` }));
      b.onclick = () => mandar({ tipo: "pronunciacion", orden: "empezar", grupo: g.nombre });
      return b;
    }));
    $("panel").hidden = $("globo").hidden = $("escribir").hidden = true;
    $("clase-titulo").textContent = error ? "No se puede todavía" : grupos ? "Aprender cómo pronuncias" : pronuncia && fin ? "Ya sé mejor cómo hablas"
      : pronuncia ? `${grupo} · ${n} de ${de}. Léelo a tu manera, sin corregirte` : !fin ? `Léelo en voz alta, como hablas siempre · ${n} de ${de}`
      : aprendio ? "Ya conozco tu voz" : "No me quedó clara tu voz";
    const aprendido = fallas.length ? "Esto me sonó distinto, y ya lo tengo en cuenta:" : `Gracias. Ya tengo ${leidas === 1 ? "una frase" : `${leidas} frases`} más de cómo hablas.`;
    if (pronuncia && fin)
      nota = [habitos.length && `Al final de una sílaba suavizas ${habitos.join(", ")}.`, faltan && `De este texto ${faltan === 1 ? "queda una frase" : `quedan ${faltan} frases`} para otro rato.`].filter(Boolean).join(" ");
    $("clase-frase").textContent = error ?? (grupos ? "¿Qué me quieres leer? A tu manera, sin corregirte." : !fin ? frase : pronuncia ? aprendido : aprendio ? `De cada 100 palabras te entendí ${bien}.` : "Las frases sonaron muy distintas entre sí. Prueba de nuevo, sin ruido alrededor.");
    $("clase-fallas").replaceChildren(...fallas.map((f) => {
      const li = Object.assign(document.createElement("li"), { textContent: pronuncia ? `«${f.oyo}» es ${f.frase}` : `Leíste: ${f.frase}` });
      if (pronuncia) return li;
      li.append(Object.assign(document.createElement("span"), { textContent: `Oí: ${f.oyo || "nada"}` }));
      return li;
    }));
    $("clase-fallas").hidden = !fallas.length;
    $("clase-nota").textContent = nota ?? "";
    $("cerrar-clase").textContent = fin || error ? "Listo" : grupos ? "Cerrar" : pronuncia ? "Dejar aquí" : "Cancelar";
    $("cerrar-clase").dataset.orden = fin || error || grupos ? "" : pronuncia ? "dejar" : "cancelar";
    $("cerrar-clase").dataset.canal = canal;
  },
  leyendo,
  callar(m) {
    turno = m.turno;
    if (s) s.prepara = false;
    respuesta = null;
    callar();
    for (const li of document.querySelectorAll(".accion:is([data-estado=en_curso], [data-estado=espera])")) {
      li.dataset.estado = "interrumpida";
      li.children[1].textContent = ESTADOS.interrumpida;
    }
  },
  accion: anotarAccion,
  permiso({ id, titulo, motivo, detalle }) {
    permisoId = id;
    $("permiso-titulo").textContent = titulo;
    $("permiso-motivo").textContent = motivo;
    $("permiso-detalle").textContent = detalle;
    $("permiso").hidden = false;
    $("panel").hidden = $("globo").hidden = true;
    personaje?.saludar();
  },
  permiso_cerrado({ id }) { if (id === permisoId) cerrarPermiso(); },
  error({ texto }) { anotar("error", texto); globo(texto, "error"); },
};

function conectar() {
  canal = new WebSocket(`ws://${location.host}/canal`);
  canal.onmessage = (e) => { const m = JSON.parse(e.data); recibir[m.tipo]?.(m); actualizar(); };
  canal.onclose = () => { s = null; luce = ""; callar(); cerrarPermiso(); actualizar(); setTimeout(conectar, 1500); };
}

// ----- El menú: clic derecho sobre ella -----
let menuEn = [0, 0], menuHasta = 0;
function colocarMenu() {
  const m = $("barra"), [x, y] = menuEn;
  if (m.hidden) return;
  const debajo = y + 14 + m.offsetHeight + 8 <= innerHeight;
  m.style.left = `${Math.max(8, Math.min(x - m.offsetWidth / 2, innerWidth - m.offsetWidth - 8))}px`;
  m.style.top = `${debajo ? y + 14 : y - 14 - m.offsetHeight}px`;
}
const cerrarMenu = () => { $("barra").hidden = true; };
addEventListener("contextmenu", (e) => {
  if (e.target.closest(".tarjeta")) return;
  e.preventDefault();
  $("barra").hidden = !$("barra").hidden;
  menuEn = [e.clientX, e.clientY];
  menuHasta = performance.now() + 4000;
  colocarMenu();
});
addEventListener("blur", cerrarMenu); // pulsaron en otra ventana
// El del micrófono lo deja abierto, para que se vea cómo quedó.
$("barra").addEventListener("click", (e) => { if (e.target.closest("button:not(#microfono)")) cerrarMenu(); });

// ----- Controles -----
$("escribir").onsubmit = (e) => { e.preventDefault(); mandar({ tipo: "mensaje", texto: $("texto").value }); $("texto").value = ""; };
$("abrir-texto").onclick = () => {
  $("escribir").hidden = !$("escribir").hidden;
  if (!$("escribir").hidden) { mandar({ tipo: "ventana", orden: "teclado" }); $("texto").focus(); }
};
$("detener").onclick = () => mandar({ tipo: "detener" });
$("microfono").onclick = () => mandar({ tipo: "ajustes", microfono: !s?.ajustes.microfono });
$("abrir-dia").onclick = () => abrirPanel("dia");
$("dia-antes").onclick = () => mandar({ tipo: "dia", orden: "mover", n: -1 });
$("dia-despues").onclick = () => mandar({ tipo: "dia", orden: "mover", n: 1 });
$("dia-nueva").onsubmit = (e) => { e.preventDefault(); mandar({ tipo: "dia", orden: "agregar", que: $("dia-que").value }); $("dia-que").value = ""; };
$("abrir-registro").onclick = () => abrirPanel("registro");
$("abrir-ajustes").onclick = () => abrirPanel("ajustes");
$("cerrar-panel").onclick = () => { $("panel").hidden = true; };
$("ocultar").onclick = () => mandar({ tipo: "ventana", orden: "ocultar" });
$("conectar").onclick = () => mandar({ tipo: "conectar" });
$("nueva").onclick = () => { mandar({ tipo: "nueva" }); $("registro").replaceChildren(); $("panel").hidden = true; };
$("ajustes").onsubmit = (e) => { e.preventDefault(); document.activeElement.blur(); };
$("a-nombre").onchange = () => mandar({ tipo: "ajustes", nombre: $("a-nombre").value });
$("a-memoria").onchange = () => mandar({ tipo: "memoria", texto: $("a-memoria").value });
$("a-avisos").onchange = () => mandar({ tipo: "ajustes", avisos: $("a-avisos").checked });
$("a-baila").onchange = () => mandar({ tipo: "ajustes", baila: $("a-baila").checked });
$("a-solo-dueno").onchange = () => mandar({ tipo: "ajustes", solo_dueno: $("a-solo-dueno").checked });
$("aprender-voz").onclick = () => mandar({ tipo: "aprender_voz", orden: "empezar" });
$("aprender-pronuncia").onclick = () => mandar({ tipo: "pronunciacion", orden: "empezar" });
$("olvidar-pronuncia").onclick = () => mandar({ tipo: "pronunciacion", orden: "olvidar" });
$("otro-texto").onclick = () => mandar({ tipo: $("otro-texto").dataset.canal, orden: "empezar" });
$("saltar-clase").onclick = () => mandar({ tipo: $("saltar-clase").dataset.canal, orden: "saltar" });
$("abrir-lectura").onclick = () => mandar({ tipo: "lectura", orden: "empezar" });
$("entrenar-oido").onclick = () => mandar({ tipo: "lectura", orden: "entrenar" });
$("oido-de-antes").onclick = () => mandar({ tipo: "lectura", orden: "oido_de_antes" });
$("borrar-lecturas").onclick = () => { // no se pueden recuperar: se toca dos veces
  const b = $("borrar-lecturas");
  if (b.dataset.seguro) mandar({ tipo: "lectura", orden: "borrar" });
  b.dataset.seguro = b.dataset.seguro ? "" : "1";
  b.textContent = b.dataset.seguro ? "¿Seguro? Toca otra vez para borrarlas" : "Borrar mis grabaciones";
};
$("borrar-lecturas").onblur = () => { $("borrar-lecturas").dataset.seguro = ""; $("borrar-lecturas").textContent = "Borrar mis grabaciones"; };
$("olvidar-voz").onclick = () => mandar({ tipo: "aprender_voz", orden: "olvidar" });
$("cerrar-clase").onclick = () => {
  $("clase").hidden = true;
  if ($("cerrar-clase").dataset.orden) mandar({ tipo: $("cerrar-clase").dataset.canal, orden: $("cerrar-clase").dataset.orden });
  actualizar();
};
$("a-charlas").onchange = () => mandar({ tipo: "ajustes", charlas: $("a-charlas").checked });
$("a-inicia").onchange = () => mandar({ tipo: "ajustes", inicia: $("a-inicia").checked });
$("a-discreta").onchange = () => mandar({ tipo: "ajustes", discreta: $("a-discreta").checked });
$("a-reacciona").onchange = () => mandar({ tipo: "ajustes", reacciona: $("a-reacciona").checked });
$("a-fallos").onchange = () => mandar({ tipo: "ajustes", fallos: $("a-fallos").checked });
$("borrar-fallos").onclick = () => mandar({ tipo: "borrar_fallos" });
$("a-telegram").onchange = () => { mandar({ tipo: "telegram", orden: "conectar", clave: $("a-telegram").value }); $("a-telegram").value = ""; };
$("otro-codigo").onclick = () => mandar({ tipo: "telegram", orden: "codigo" });
$("salir-telegram").onclick = () => mandar({ tipo: "telegram", orden: "desconectar" });
$("a-gustos").onchange = () => mandar({ tipo: "ajustes", gustos: $("a-gustos").checked });
$("entrar-disco").onclick = () => mandar({ tipo: "tocadiscos", orden: "entrar" });
$("salir-disco").onclick = () => mandar({ tipo: "tocadiscos", orden: "salir" });
$("a-se-arregla").onchange = () => mandar({ tipo: "ajustes", se_arregla: $("a-se-arregla").checked });
for (const id of ["a-desde", "a-hasta"]) {
  $(id).append(...Array.from({ length: 24 }, (_, h) => new Option(new Date(2000, 0, 1, h).toLocaleTimeString("es-CO", { hour: "numeric" }), h)));
}
for (const [id, ajuste] of [["a-minutos", "avisos_minutos"], ["a-desde", "silencio_desde"], ["a-hasta", "silencio_hasta"], ["a-descanso", "descanso_minutos"]]) {
  $(id).onchange = () => mandar({ tipo: "ajustes", [ajuste]: Number($(id).value) });
}
$("a-correos").onchange = () => mandar({ tipo: "ajustes", correos_de: $("a-correos").value });
$("a-dictar").onchange = () => mandar({ tipo: "ajustes", dictar: $("a-dictar").value });
$("a-idioma").onchange = () => mandar({ tipo: "ajustes", idioma: $("a-idioma").value });
$("a-voz").onchange = () => mandar({ tipo: "ajustes", voz: $("a-voz").value });
$("a-voz-cubre").onchange = () => mandar({ tipo: "ajustes", voz_cubre: $("a-voz-cubre").value });
$("a-clave").onchange = () => { mandar({ tipo: "clave_voz", clave: $("a-clave").value }); $("a-clave").value = ""; };
$("olvidar-clave").onclick = () => mandar({ tipo: "clave_voz", clave: "" });
$("a-velocidad").onchange = () => mandar({ tipo: "ajustes", velocidad: Number($("a-velocidad").value) });
for (const [boton, permitido] of [["permitir", true], ["negar", false]]) {
  $(boton).onclick = () => { mandar({ tipo: "permiso", id: permisoId, permitido }); cerrarPermiso(); actualizar(); };
}
addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("clase").hidden) { $("cerrar-clase").click(); return; }
  const abierto = ["barra", "panel"].find((id) => !$(id).hidden);
  if (abierto) $(abierto).hidden = true;
  else if (s?.ocupada || fuentes.length) mandar({ tipo: "detener" });
  else $("escribir").hidden = true;
});

// ----- Tocarla, cargarla y dejarla sola -----
const SENTARSE = 90, CANSARSE = 240, DORMIRSE = 300; // segundos sin tratarla (bailando aguanta más), y sin que nadie toque el PC
let zona = "", agarrada = null, postura = "pie", ultimoTrato = performance.now(), porToque = false;
let sonando = false, sonaba = -Infinity, proximaNota = 0;
let toques = [], vaivenes = [], sentido = 0, xAntes = 0, movido = 0, mimando = false, proximoCorazon = 0;

function flotar(textContent, separado) {
  const [x, y] = personaje.cabeza();
  const uno = Object.assign(document.createElement("span"), { className: "corazon", textContent });
  uno.style.left = `${x + separado}px`;
  uno.style.top = `${y - 40 - Math.random() * 30}px`;
  uno.onanimationend = () => uno.remove();
  $("adornos").append(uno);
}

function tocar(donde) {
  const ahora = performance.now(), mimo = donde === "cabeza";
  toques = [...toques.filter((t) => ahora - t.cuando < 6000), { cuando: ahora, mimo }];
  const insiste = toques.filter((t) => t.mimo === mimo).length > 4;
  const gesto = mimo ? (insiste ? "cosquillas" : "caricia") : insiste ? "molesta" : donde === "botas" ? "botas" : "picada";
  personaje.gesto(gesto);
  if (mimo) flotar("♥", (Math.random() - 0.5) * 110);
  mandar({ tipo: "tocar", gesto });
}

// Pasarle el cursor de un lado a otro por la cabeza, sin pulsar, es acariciarla.
function rozar(x, encima) {
  const ahora = performance.now(), paso = x - xAntes;
  xAntes = x;
  if (!encima || !["cabeza", "cara"].includes(zona) || agarrada || postura === "colgando") vaivenes = [];
  else if (Math.abs(paso) > 2) {
    movido = ahora;
    if (Math.sign(paso) !== sentido) { sentido = Math.sign(paso); vaivenes.push(ahora); }
  }
  vaivenes = vaivenes.filter((t) => ahora - t < 1500);
  const mimo = ahora - movido < 900 && (mimando ? vaivenes.length > 0 : vaivenes.length > 3);
  if (mimo && !mimando) mandar({ tipo: "tocar", gesto: "caricia" });
  if (mimo !== mimando) personaje.mimar(mimando = mimo);
  if (mimo && ahora > proximoCorazon) { flotar("♥", (Math.random() - 0.5) * 110); proximoCorazon = ahora + 700; }
}

function acomodar(ausente, lugar) {
  const ahora = performance.now();
  if (document.body.dataset.estado !== "reposo" && !porToque || lugar === "aire") ultimoTrato = ahora;
  const sola = (ahora - ultimoTrato) / 1000;
  const nueva = lugar === "aire" ? "colgando" : Math.min(sola, ausente) > DORMIRSE ? "dormida"
    : lugar === "ventana" || sola > (sonando ? CANSARSE : SENTARSE) ? "sentada" : "pie";
  personaje.postura(nueva, lugar !== "ventana");
  if (nueva === postura) return;
  if (postura === "dormida" && nueva === "sentada") personaje.gesto("despertar");
  postura = nueva;
  $("sueno").hidden = true;
  if (nueva === "dormida") setTimeout(() => {
    if (postura !== "dormida") return;
    const [x, y] = personaje.cabeza();
    Object.assign($("sueno").style, { left: `${x + 40}px`, top: `${y - 90}px` });
    $("sueno").hidden = false;
  }, 1500);
}

$("personaje").onpointerdown = (e) => {
  if (e.button || !zona) return;
  if (!$("barra").hidden) { cerrarMenu(); return; }
  agarrada = { x: e.clientX, y: e.clientY, zona };
  $("personaje").setPointerCapture(e.pointerId);
};
$("personaje").onpointermove = (e) => {
  if (!agarrada || Math.hypot(e.clientX - agarrada.x, e.clientY - agarrada.y) < 7) return;
  agarrada = null;
  mandar({ tipo: "ventana", orden: "arrastrar" });
};
$("personaje").onpointerup = () => { if (agarrada) tocar(agarrada.zona); agarrada = null; };
$("personaje").onpointercancel = () => { agarrada = null; };

// Si tapa la ventana que él usa, se vuelve transparente al pasarle el cursor y los clics siguen de largo. Si se queda
// quieto encima es que la busca a ella. Con la rueda quería mover la página: ya no vuelve hasta que el cursor salga.
let paso = "", dentro = -Infinity;
const cediendo = () => paso === "libre" || paso === "fija";
function ceder(estorba, ausente, apretado) {
  const ahora = performance.now();
  if (zona) dentro = ahora;
  if (!estorba || !s?.ajustes.discreta || !$("barra").hidden || agarrada || ahora - dentro > 250) paso = "";
  else if (!paso) paso = apretado ? "suya" : "libre"; // con el botón apretado puede traerle algo
  else if (paso === "libre" && ausente > 0.7) paso = "suya";
  $("personaje").classList.toggle("tenue", cediendo());
  return cediendo();
}
$("personaje").addEventListener("wheel", () => { if (paso === "suya") paso = "fija"; }, { passive: true });

// Algo apareció en la pantalla, o le está mostrando dónde queda algo. Los puntos se cuentan desde la esquina de esta página.
window.oculta = (si) => personaje?.parar(si);
window.mira = (x, y) => { if (s?.ajustes.reacciona) personaje?.mirarA(x, y); };
window.senala = (x, y) => personaje?.senalar(x, y);

window.recibir = () => globo("Suéltamelo.", "aparte");

// La ventana de escritorio la llama 25 veces por segundo: ver lena.py. `ausente`: segundos sin tocar el PC;
// `lugar`: "", "aire" mientras la cargan o "ventana" si está sentada en una; `encima`: nada tapa lo que hay bajo el
// cursor; `empuje`: cuánto la acaban de mover; `estorba`: ahí debajo está la ventana que él usa. Responde si ahí hay algo
// suyo, a qué altura queda sentada y si está dejando pasar los clics.
window.cursor = (x, y, ausente = 0, lugar = "", encima = true, empuje = 0, estorba = false, apretado = false) => {
  if (!personaje) return [false, 0];
  const asiento = personaje.asiento(), ahora = performance.now();
  zona = personaje.apuntar(x, y);
  // Las piernas le cuelgan sobre la ventana en que se sentó: ahí los clics son para esa ventana.
  if (lugar === "ventana" && y > asiento) zona = "";
  const cede = ceder(estorba && lugar !== "aire", ausente, apretado);
  if (cede) zona = "";
  $("personaje").classList.toggle("agarrable", Boolean(zona));
  acomodar(ausente, lugar);
  rozar(x, encima);
  if (empuje) personaje.empujar(empuje);
  if (personaje.bailando() && ahora > proximaNota) {
    flotar(Math.random() < 0.5 ? "♪" : "♫", (Math.random() < 0.5 ? -1 : 1) * (62 + Math.random() * 30));
    proximaNota = ahora + 5000 + Math.random() * 6000;
  }
  const tarjeta = document.elementFromPoint(x, y)?.closest(".tarjeta");
  if (encima && (zona || tarjeta)) menuHasta = Math.max(menuHasta, ahora + 2500);
  if (ahora > menuHasta) cerrarMenu(); // el cursor se fue a otra cosa
  return [Boolean(zona || tarjeta), asiento, cede];
};

conectar();
actualizar();
crearPersonaje($("personaje"), labios)
  .then((p) => { personaje = p; p.saludar(); actualizar(); })
  .catch((e) => { console.error("personaje:", e.message); globo("No pude cargar mi personaje. Revisa web/personaje/lena.vrm.", "error"); });

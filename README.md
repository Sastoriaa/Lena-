<p align="center">
  <img src="docs/portada.webp" alt="Lena sentada en el borde de una ventana mientras hace lo que le piden" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-11-7d1424?style=flat-square" alt="Windows 11">
  <img src="https://img.shields.io/badge/Python-3.12_o_m%C3%A1s-7d1424?style=flat-square" alt="Python 3.12 o más nuevo">
  <img src="https://img.shields.io/badge/pruebas-m%C3%A1s_de_520-c9a063?style=flat-square" alt="Más de 520 pruebas">
  <img src="https://img.shields.io/badge/o%C3%ADdo_y_voz-en_tu_PC-c9a063?style=flat-square" alt="El oído y la voz funcionan en tu PC">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-241019?style=flat-square" alt="Licencia MIT"></a>
</p>

<p align="center">
  <a href="#qué-le-puedes-pedir">Qué hace</a> ·
  <a href="#instalarla">Instalarla</a> ·
  <a href="#programas-que-sabe-usar">Programas</a> ·
  <a href="#cómo-funciona">Cómo funciona</a> ·
  <a href="#tu-privacidad">Privacidad</a> ·
  <a href="LEEME.md">Guía completa</a>
</p>

**Lena es una asistente de voz para Windows con un personaje 3D que vive sobre tus ventanas.** Le hablas en español y ella actúa: busca, escribe, pone música, manda mensajes, te ayuda a estudiar y te avisa de lo que viene. Lo hace por detrás, sin quitarte la ventana en la que estás ni mover tu mouse.

*Lena is a Spanish-first voice assistant for Windows: a 3D anime character that sits on your windows, listens, talks and gets things done in the background. Speech recognition and synthesis run on your PC; reasoning uses Claude through the Claude Agent SDK.*

## Qué le puedes pedir

| Dile | Qué pasa |
|---|---|
| «Pon algo para concentrarme» | Suena en un reproductor escondido, y ella se mueve al ritmo |
| «Hazme una lista con lo que más oigo de cada género» | Lee tu historial de Google Takeout y la deja en tu reproductor, sin cuentas |
| «Pásale este PDF a Juan» | Lo envía por WhatsApp, y antes comprueba que sea ese chat y ese archivo |
| «Busca las guías más nuevas de sepsis y hazme un resumen en Word» | Trabaja aparte mientras te sigue atendiendo, y avisa al terminar |
| «Cuando salga del juego, recuérdame estudiar» | Se queda pendiente y lo hace sola |
| «Guarda esto como tesis» · «Abre lo de la tesis» | Otro día vuelve a abrir todo, cada ventana en su sitio |
| «Hazme preguntas de cardio» | Pregunta de tus apuntes, y lo que fallas vuelve justo antes de que se te olvide |
| «Prepárame este artículo» | Deja el resumen en tus apuntes, un audio que lo explica y la traducción completa |
| «Apréndete eso como revisar mis notas» | Guarda los pasos, y otro día los repite de una con solo decir el nombre |
| «Muéstrame la vesícula en el atlas» | Mueve un cuerpo en 3D mientras te explica |
| «Córtale el principio a este video y ponle subtítulos» | Deja una copia lista y no toca el original |
| «¿Cuánto estudié esta semana?» | Lo suma de lo que hiciste en el PC, sin que eso salga de él |
| «Voy a jugar Champions» | Sigue tu partida de Pokémon Showdown y prueba jugadas en un simulador |
| «Deshaz eso» | Devuelve lo que movió, creó o cambió |

La lista completa, con cómo se pide cada cosa, está en **[LEEME.md](LEEME.md)**.

## Se comporta como alguien que está ahí

<table>
  <tr>
    <td width="25%"><img src="docs/gafas.webp" alt="Lena con gafas"></td>
    <td width="25%"><img src="docs/libro.webp" alt="Lena con un libro abierto"></td>
    <td width="25%"><img src="docs/vendas.webp" alt="Lena con las manos vendadas"></td>
    <td width="25%"><img src="docs/fiesta.webp" alt="Lena con gorro de fiesta y confeti"></td>
  </tr>
  <tr>
    <td align="center">Se pone gafas cuando estudias</td>
    <td align="center">Lee cuando tú lees</td>
    <td align="center">Se venda las manos si entrenas</td>
    <td align="center">Celebra tu cumpleaños</td>
  </tr>
</table>

- **Sabe cuándo callarse.** Espera una pausa para hablar, se esconde detrás de los juegos y no interrumpe una llamada.
- **Te distingue.** Reconoce tu voz entre la tele y las demás personas, y puedes hablarle encima.
- **Aprende cómo hablas.** Le lees unos textos, y entiende mejor cómo pronuncias los nombres. Con más lectura, entrena su oído con tu voz, en tu PC.
- **Pregunta lo delicado.** Pagar siempre se confirma. Borrar o enviar, cuando no se lo pediste con tus palabras.
- **Pesa menos cuando juegas.** Suelta memoria y le cede el procesador al juego.

## Instalarla

Necesitas Windows 11, [Python 3.12 o más nuevo](https://www.python.org/downloads/), un micrófono, unos 3 GB libres y una cuenta de [Claude Console](https://platform.claude.com).

1. Descarga el proyecto (**Code > Download ZIP**), descomprímelo y abre `Lena.bat`. La primera vez instala las librerías y baja los modelos de oído y voz, algo más de 1 GB.
2. Haz clic derecho sobre ella y entra a **Ajustes > Conectar mi cuenta de Claude**.
3. Di «Lena» y pídele algo.

Para dejarla como una aplicación más, que abra sola al prender el PC, ciérrala y corre:

```powershell
& "$env:USERPROFILE\.lena\venv\Scripts\python.exe" instalar.py
```

**La API de Claude cobra por uso.** Esta versión no usa suscripciones de claude.ai, porque Anthropic no permite ofrecerlas en programas de otros, y por eso tampoco trae Gmail, Google Calendar ni Drive, que llegan con esa cuenta. También sirve la variable `ANTHROPIC_API_KEY`. Sin conectar nada, entiende órdenes simples.

## Programas que sabe usar

Lena maneja programas de código abierto que ya tengas instalados: FFmpeg para video, mpv para películas, Zotero para tu bibliografía, 3D Slicer para tomografías, Kopia para copias cifradas y una veintena más. **[Aquí está la lista](conectados/LEEME.md)**, con dónde se consigue cada uno. Ninguno es obligatorio, y los que no tengas no aparecen.

Sumar otro no exige tocar el código. Basta un archivo en `%USERPROFILE%\.lena\conectados`, y sirve desde la siguiente frase:

```json
{
  "nombre": "Notas rápidas",
  "para": "abrir un archivo en el Bloc de notas",
  "tipo": "ordenes",
  "comando": ["%SystemRoot%/System32/notepad.exe"],
  "libres": ["abrir"],
  "acciones": {
    "abrir": {
      "dice": "Lo abre para editarlo",
      "orden": ["{archivo}"],
      "datos": {"archivo": {"tipo": "archivo"}},
      "suelto": true
    }
  }
}
```

También acepta servidores MCP, con `"tipo": "mcp"`. Lo que no esté en `libres` pregunta antes. El formato completo está al comienzo de [`conectores.py`](conectores.py).

## Cómo funciona

```mermaid
flowchart TB
  M([Tu voz]) --> Q["¿Quién habla?<br/>WeSpeaker"] --> O["Qué dijo<br/>Cohere Transcribe"] --> A{"¿Orden<br/>simple?"}
  A -- no --> C["Pensar<br/>Claude Agent SDK"]
  A -- sí --> H["Hacerlo en el PC"]
  C --> S["Contestar<br/>Supertonic"] --> L(["Personaje<br/>three.js"])
  C --> P{"Permisos"}
  P --> H
  P --> X["Programas<br/>conectados"]
```

- **Es rápida.** Empieza a entenderte antes de que termine el silencio, y las órdenes simples no pasan por Claude.
- **Desconfía de lo que lee.** Un correo o una página pueden traer instrucciones de otra persona. Después de leer algo ajeno, pregunta más.
- **Comprueba lo que aprende.** Si el oído entrenado con tu voz no te entiende mejor que el original, no lo usa.
- **Reparte el trabajo.** Te oye y te contesta Claude Opus. Leer varios archivos, investigar a fondo o una tarea de muchos pasos se lo pasa a modelos más pequeños (Haiku y Sonnet), que gastan mucho menos, y ella revisa lo que traen.
- **Las cuentas son cuentas.** Una dosis por kilo o un porcentaje los calcula un programa en una caja cerrada, no el modelo de memoria.

Está hecha con Python, PySide6, Starlette, ONNX Runtime, three.js y el Claude Agent SDK. Qué hace cada archivo está en una tabla de [LEEME.md](LEEME.md).

## Tu privacidad

| Qué | A dónde va |
|---|---|
| Tu voz | A ninguna parte: se entiende dentro del PC |
| Lo que le pides, en texto | A Claude, cuando hace falta pensar |
| Lo que sabe de ti, tus charlas, tus gastos y tu horario | Quedan en `%USERPROFILE%\.lena`; Claude lee lo que necesite para contestarte |
| Las claves | Cifradas por Windows, en esa misma carpeta |

Hay funciones opcionales que usan servicios de fuera, y [LEEME.md](LEEME.md) dice qué recibe cada uno: las voces en la nube reciben el texto de las respuestas, el Traductor de Google lo que se traduce en vivo, los sitios de subtítulos el nombre del archivo, Telegram lo que le escribas por ahí y Shazam una huella de la canción.

## Límites

- Es un proyecto personal, hecho con ayuda de Claude Code. Funciona a diario en un PC; en otros puede haber cosas por ajustar.
- Algunas partes dependen de cómo son hoy WhatsApp, YouTube Music o [Zen](https://zen-browser.app), el navegador que usa, y pueden fallar si cambian.
- Lo de medicina es para estudiar. No sirve para decidir sobre un paciente.
- La mitad de Linux (CachyOS con Hyprland) solo se ha probado en un escritorio simulado, y la app de Android, en ningún celular todavía.
- No está afiliada a Anthropic, WhatsApp, Google, Telegram, Nintendo ni a ninguna otra empresa nombrada aquí.

## Tu propio personaje

Cambia `web/personaje/lena.vrm` por cualquier modelo VRM. Puedes hacer uno gratis en [VRoid Studio](https://vroid.com/studio).

El que trae es el de muestra de pixiv. El de las imágenes es mío, y ni él ni los movimientos grabados están aquí porque sus licencias no dejan repartirlos: sin ellos se mueve con menos gestos. Con tus propios archivos de Mixamo, `movimientos.py` los prepara.

## Pruebas

```powershell
& "$env:USERPROFILE\.lena\venv\Scripts\python.exe" -m unittest pruebas.test_asistente pruebas.test_conectores pruebas.test_programas pruebas.test_vida pruebas.test_vgc pruebas.test_simulador
```

Trabajan sobre una carpeta aparte y nunca tocan tus datos. Algunas abren ventanas y mueven el mouse un momento.

## Licencias y créditos

El código de Lena es [MIT](LICENSE). Cada pieza conserva la suya:

| Pieza | Licencia |
|---|---|
| [three.js](https://threejs.org) y [three-vrm](https://github.com/pixiv/three-vrm), incluidos | MIT |
| [Calculadora de daños](https://github.com/smogon/damage-calc) de Smogon, incluida | MIT |
| Personaje de muestra `VRM1_Constraint_Twist_Sample`, de pixiv Inc., incluido | VRM Public License 1.0 |
| `nuclear-lena/`, el complemento para [Nuclear](https://github.com/NuclearPlayer/nuclear), incluido | AGPL 3 |
| [pokemon_engine](https://github.com/MatiasBronner/pokemon_engine), con el que se compila el simulador | MIT |
| Oído: [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano), [en ONNX](https://huggingface.co/ryusei-46/cohere-transcribe-2-nano-ONNX) | Apache 2.0 |
| Voz: [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) | OpenRAIL |
| Voz básica: [Piper](https://huggingface.co/rhasspy/piper-voices) | voz MIT, programa GPL 3 |
| Reconocer quién habla: [WeSpeaker ResNet34-LM](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM), entrenado con VoxCeleb | CC BY 4.0 |
| Buscar por significado: [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) | MIT |

Los modelos se descargan la primera vez. Los [programas conectados](conectados/LEEME.md) no vienen aquí: cada quien los baja de su página, con su licencia.

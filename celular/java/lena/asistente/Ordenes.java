package lena.asistente;

import java.text.Normalizer;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Qué se le pidió a Lena. No usa nada de Android, para poder probarlo en el PC. */
final class Ordenes {
    enum Accion { LLAMADA, SIGUIENTE, ANTERIOR, PAUSAR, SEGUIR, SUBIR, BAJAR, VOLUMEN, PONER, NO_SE }

    static final class Orden {
        final Accion accion;
        final String que;

        Orden(Accion accion, String que) {
            this.accion = accion;
            this.que = que;
        }

        @Override public String toString() {
            return accion + (que.isEmpty() ? "" : " «" + que + "»");
        }
    }

    private static final Pattern PALABRA = Pattern.compile("[\\p{L}\\p{N}]+");
    private static final Set<String> SALUDOS = palabras("oye hola hey ey ok eh y a");
    private static final Set<String> NOMBRE = palabras("lena lenna linna leena lenah");
    // Así escribe el reconocedor su nombre cuando no lo oye bien, pero también son otras palabras: solo valen si detrás viene una orden.
    private static final Set<String> CASI = palabras("lina elena helena leina laina lana lema lenas plena llena len lenia lenne");
    private static final Set<String> VERBOS = palabras("pasa pasala pasame salta saltala siguiente proxima cambia cambiala cambiale otra anterior devuelve devuelvete "
            + "vuelve regresa pausa pausala para parala deten detente quita callate silencio sigue continua reanuda dale reproduce sube subele baja bajale "
            + "volumen mas menos quiero toca ponme pon pone next play stop");
    // «Pon» pegado o mal oído: «pomplide», «ponin», «bond blinding», «con música».
    private static final Pattern PON = Pattern.compile("^(?:ponme|poneme|pone|ponle|pon|pom|bond|bon|con|reproduce(?:me)?|toca|quiero (?:oir|escuchar))\\b\\s*");
    private static final Pattern PON_PEGADO = Pattern.compile("^[pb][ou][nm][gds]?\\s*(?=\\p{L}{3})");
    private static final Pattern RELLENO = Pattern.compile("(?i)^(?:(?:la|una|esa|el|un)\\s+)?(?:canci[oó]n|tema|m[uú]sica|algo|[aá]lbum|disco)(?:\\s+(?:llamada|que se llama))?(?:\\s+de\\b)?\\s+");

    private Ordenes() {}

    private static Set<String> palabras(String todas) {
        return new HashSet<>(Arrays.asList(todas.split(" ")));
    }

    static String normalizar(String t) {
        return Normalizer.normalize(t.toLowerCase(), Normalizer.Form.NFD).replaceAll("\\p{Mn}", "");
    }

    /** Lo que sigue a su nombre, o null si no era con ella. */
    static String separarNombre(String texto) {
        Matcher comienzos = Pattern.compile("(?:^|[.!?…]\\s)").matcher(texto);
        while (comienzos.find()) {
            Matcher m = PALABRA.matcher(texto);
            int desde = comienzos.end();
            for (int n = 0; n < 3 && m.find(desde); n++) {
                String dicha = normalizar(m.group()), resto = limpiar(texto.substring(m.end()));
                if (NOMBRE.contains(dicha) || CASI.contains(dicha) && esOrden(resto)) return resto;
                if (!SALUDOS.contains(dicha)) break;
                desde = m.end();
            }
        }
        // «Pasa la canción, Lena»
        Matcher ultima = Pattern.compile("^(.+?)[\\s,]+lena\\W*$", Pattern.CASE_INSENSITIVE).matcher(texto);
        return ultima.find() && esOrden(ultima.group(1)) ? limpiar(ultima.group(1)) : null;
    }

    private static boolean esOrden(String t) {
        String n = normalizar(t);
        Matcher m = PALABRA.matcher(n);
        return m.find() && (VERBOS.contains(m.group()) || PON_PEGADO.matcher(n).find());
    }

    private static String limpiar(String t) {
        return t.replaceAll("^[\\s,.;:!¡¿?]+|[\\s,.;:!¡¿?]+$", "");
    }

    /** Falso si hay que oír la frase otra vez con un reconocedor mejor: es un nombre propio, o no se entendió. */
    static boolean clara(Orden o) {
        return o.accion != Accion.PONER && o.accion != Accion.NO_SE;
    }

    static Orden entender(String orden) {
        String dicho = limpiar(orden), n = normalizar(dicho).replaceAll("[^\\p{L}\\p{N} ]", " ").replaceAll("\\s+", " ").trim();
        if (n.isEmpty()) return new Orden(Accion.LLAMADA, "");
        Matcher pon = PON.matcher(n);
        if (pon.find()) {
            String que = n.substring(pon.end());
            if (que.isEmpty() || que.matches("(?:la |mi |algo de |un poco de )?(?:musica|cancion)")) return new Orden(Accion.SEGUIR, "");
            if (que.matches("(?:la |una )?(?:siguiente|proxima|otra)(?: cancion)?|otra(?: cancion)?")) return new Orden(Accion.SIGUIENTE, "");
            if (que.matches("(?:la )?(?:anterior|de antes|cancion anterior)")) return new Orden(Accion.ANTERIOR, "");
            if (que.matches("(?:en )?pausa")) return new Orden(Accion.PAUSAR, "");
            Orden volumen = volumen(que);
            if (volumen != null) return volumen;
            // Las tildes y mayúsculas sirven para buscar: se corta el texto original por la misma palabra.
            Matcher quitada = PALABRA.matcher(pon.group()), m = PALABRA.matcher(dicho);
            int corte = 0;
            while (quitada.find() && m.find()) corte = m.end();
            String cancion = limpiar(dicho.substring(corte));
            String sinRelleno = RELLENO.matcher(cancion).replaceFirst("");
            return new Orden(Accion.PONER, sinRelleno.isEmpty() ? cancion : sinRelleno);
        }
        if (n.split(" ").length > 7) return new Orden(Accion.NO_SE, dicho);
        Orden volumen = volumen(n);
        if (volumen != null) return volumen;
        if (n.matches("(?:siguiente|proxima|next|otra|salta\\w*|pasa\\w*|cambia\\w*)\\b.*")) return new Orden(Accion.SIGUIENTE, "");
        if (n.matches("(?:la )?anterior\\b.*|(?:devuelve\\w*|vuelve|regresa)\\b.*(?:anterior|antes|atras|cancion).*|devuelve\\w*")) return new Orden(Accion.ANTERIOR, "");
        if (n.matches("(?:pausa\\w*|para|parala|deten\\w*|quita\\w*|callate|silencio|stop)\\b.*")) return new Orden(Accion.PAUSAR, "");
        if (n.matches("(?:sigue|continua|reanuda|play|dale)\\b.*|(?:\\w+ ){1,2}play")) return new Orden(Accion.SEGUIR, "");
        return new Orden(Accion.NO_SE, dicho);
    }

    /** Cuando ni la segunda oída lo aclara, algo como «pomparti de Bad Bunny» casi siempre es «pon»: el buscador perdona lo demás. */
    static Orden adivinar(Orden o) {
        String n = normalizar(o.que);
        Matcher m = PON_PEGADO.matcher(n);
        return o.accion == Accion.NO_SE && n.contains(" ") && m.find() ? new Orden(Accion.PONER, limpiar(n.substring(m.end()))) : o;
    }

    private static Orden volumen(String n) {
        Matcher numero = Pattern.compile("volumen\\D*(\\d{1,3})").matcher(n);
        if (numero.find()) return new Orden(Accion.VOLUMEN, String.valueOf(Math.min(100, Integer.parseInt(numero.group(1)))));
        if (n.matches("(?:sube\\w*|mas (?:duro|alto|fuerte|volumen))\\b.*|s\\w+ (?:el )?volumen")) return new Orden(Accion.SUBIR, "");
        if (n.matches("(?:baja\\w*|mas (?:bajo|bajito|suave|pasito)|menos volumen)\\b.*")) return new Orden(Accion.BAJAR, "");
        return null;
    }
}

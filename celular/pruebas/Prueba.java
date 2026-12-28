package lena.asistente;

import java.io.PrintStream;
import java.nio.file.Files;
import java.nio.file.Path;

/** Se corre en el PC con construir.py. «java … Prueba canciones.txt» además busca de verdad cada renglón. */
final class Prueba {
    static int fallas;

    static void igual(String dicho, String espera) {
        String orden = Ordenes.separarNombre(dicho), salio = orden == null ? "no era con ella" : Ordenes.entender(orden).toString();
        if (!salio.equals(espera)) {
            fallas++;
            System.out.println("MAL: " + dicho + " -> " + salio + ", y era " + espera);
        }
    }

    public static void main(String[] a) throws Exception {
        System.setOut(new PrintStream(System.out, true, "UTF-8"));
        igual("Lena, pon PRIDE de Kendrick Lamar.", "PONER «PRIDE de Kendrick Lamar»");
        igual("Lena pasa la canción", "SIGUIENTE");
        igual("Oye, Lena, siguiente.", "SIGUIENTE");
        igual("Pasa la canción, Lena.", "SIGUIENTE");
        igual("Lena.", "LLAMADA");
        igual("¿Lena?", "LLAMADA");
        igual("Lena, ponme la canción Hawái de Maluma", "PONER «Hawái de Maluma»");
        igual("Lena, pon música de Feid.", "PONER «Feid»");
        igual("Lena, pon algo de Queen", "PONER «Queen»");
        igual("Lena, pon música", "SEGUIR");
        igual("Lena, pon la siguiente", "SIGUIENTE");
        igual("Lena, pon Para siempre de Vicente Fernández", "PONER «Para siempre de Vicente Fernández»");
        igual("Lena, pon Sigue bailando", "PONER «Sigue bailando»");
        igual("Lena, quiero escuchar Eres de Café Tacvba", "PONER «Eres de Café Tacvba»");
        igual("Lena, pausa la música", "PAUSAR");
        igual("Lena, para.", "PAUSAR");
        igual("Lena, sube el volumen", "SUBIR");
        igual("Lena, bájale", "BAJAR");
        igual("Lena, volumen al 40", "VOLUMEN «40»");
        igual("Lena, pon el volumen al 200%", "VOLUMEN «100»");
        igual("Lena, dale play", "SEGUIR");
        igual("Lena, vuelve a la canción anterior", "ANTERIOR");
        igual("Lena, ¿cuánto es dos más dos?", "NO_SE «cuánto es dos más dos»");
        igual("Linna, pongosy booms de Travis Scott.", "NO_SE «pongosy booms de Travis Scott»");  // va al reconocedor bueno
        igual("Elena, pasa la canción", "SIGUIENTE");
        igual("Lenna, con música de Faith.", "PONER «Faith»");
        igual("Lena they'll play.", "SEGUIR");
        igual("Lena, suel volumen.", "SUBIR");
        for (String[] p : new String[][] {{"pomparti de Bad Bunny", "PONER «parti de bad bunny»"}, {"born in the end of Linkin Park", "NO_SE «born in the end of Linkin Park»"},
                {"bond blinding lights", "PONER «blinding lights»"}, {"cuánto es dos más dos", "NO_SE «cuánto es dos más dos»"}, {"poneres de café Tacuba", "PONER «eres de cafe tacuba»"}}) {
            String salio = Ordenes.adivinar(new Ordenes.Orden(Ordenes.Accion.NO_SE, p[0])).toString();
            if (!salio.equals(p[1])) {
                fallas++;
                System.out.println("MAL al adivinar: " + p[0] + " -> " + salio);
            }
        }
        igual("Elena viene a cenar.", "no era con ella");
        igual("Vamos a comer algo.", "no era con ella");
        igual("No sé. Lena, pausa.", "PAUSAR");
        igual("Le dije a Lena que viniera", "no era con ella");
        igual("La luna llena es bonita", "no era con ella");
        igual("", "no era con ella");
        if (a.length > 0) for (String q : Files.readAllLines(Path.of(a[0]))) {
            Buscador.Cancion c = Buscador.buscar(q);
            System.out.println(q + "\t" + (c == null ? "" : c.id + "\t" + c.titulo + "\t" + c.detalle));
        }
        System.out.println(fallas == 0 ? "Todo bien." : fallas + " mal.");
        System.exit(fallas);
    }
}

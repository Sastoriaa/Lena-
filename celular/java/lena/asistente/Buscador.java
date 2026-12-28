package lena.asistente;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** La primera canción que da YouTube Music, igual que la busca Lena en el PC. No usa nada de Android. */
final class Buscador {
    static final class Cancion {
        final String id, titulo, detalle;

        Cancion(String id, String titulo, String detalle) {
            this.id = id;
            this.titulo = titulo;
            this.detalle = detalle;
        }

        /** Termina en su radio: cuando acaba, sigue con parecidas. */
        String url() {
            return "https://music.youtube.com/watch?v=" + id + "&list=RDAMVM" + id;
        }

        String artista() {
            return detalle.split(" • ")[0];
        }
    }

    private static final Pattern ID = Pattern.compile("\"playlistItemData\":\\{\"videoId\":\"([\\w-]{11})\"");
    private static final Pattern TEXTO = Pattern.compile("\\{\"text\":\"((?:\\\\.|[^\"\\\\])*)\"");

    private Buscador() {}

    static Cancion buscar(String que) throws IOException {
        String pedido = "{\"query\":\"" + que.replaceAll("[\"\\\\\\p{Cntrl}]", " ") + "\",\"params\":\"EgWKAQIIAWoKEAkQBRAKEAMQBA==\","  // solo canciones
                + "\"context\":{\"client\":{\"clientName\":\"WEB_REMIX\",\"clientVersion\":\"1.20261201.01.00\",\"hl\":\"es\"}}}";
        HttpURLConnection c = (HttpURLConnection) new URL("https://music.youtube.com/youtubei/v1/search?prettyPrint=false").openConnection();
        c.setConnectTimeout(6000);
        c.setReadTimeout(8000);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/json");
        c.setRequestProperty("User-Agent", "Mozilla/5.0");
        c.setRequestProperty("Origin", "https://music.youtube.com");
        try {
            try (OutputStream sale = c.getOutputStream()) {
                sale.write(pedido.getBytes(StandardCharsets.UTF_8));
            }
            try (InputStream entra = c.getInputStream()) {
                ByteArrayOutputStream todo = new ByteArrayOutputStream();
                byte[] trozo = new byte[16384];
                for (int n; (n = entra.read(trozo)) > 0; ) todo.write(trozo, 0, n);
                return primera(new String(todo.toByteArray(), StandardCharsets.UTF_8));
            }
        } finally {
            c.disconnect();
        }
    }

    static Cancion primera(String json) {
        for (String fila : json.split("\"musicResponsiveListItemRenderer\":\\{")) {
            Matcher id = ID.matcher(fila);
            if (!id.find()) continue;
            List<String> columnas = new ArrayList<>();
            String[] partes = fila.split("\"musicResponsiveListItemFlexColumnRenderer\":\\{");
            for (int i = 1; i < partes.length; i++) {
                int fin = partes[i].indexOf("\"displayPriority\"");
                Matcher t = TEXTO.matcher(fin < 0 ? partes[i] : partes[i].substring(0, fin));
                StringBuilder s = new StringBuilder();
                while (t.find()) s.append(sinEscapes(t.group(1)));
                columnas.add(s.toString());
            }
            if (columnas.size() >= 2) return new Cancion(id.group(1), columnas.get(0), columnas.get(1));
        }
        return null;
    }

    private static String sinEscapes(String t) {
        Matcher m = Pattern.compile("\\\\(?:u([0-9a-fA-F]{4})|(.))").matcher(t);
        StringBuffer s = new StringBuffer();
        while (m.find()) {
            String letra = m.group(1) != null ? String.valueOf((char) Integer.parseInt(m.group(1), 16))
                    : m.group(2).equals("n") || m.group(2).equals("t") ? " " : m.group(2);
            m.appendReplacement(s, Matcher.quoteReplacement(letra));
        }
        return m.appendTail(s).toString();
    }
}

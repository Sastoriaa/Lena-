package lena.asistente;

import android.content.Context;
import android.util.Log;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** Lo último que le pediste y qué pasó. Lo que no va con ella no se anota. */
final class Diario {
    private static final int RENGLONES = 60;

    private Diario() {}

    private static File archivo(Context c) {
        return new File(c.getFilesDir(), "diario.txt");
    }

    static synchronized List<String> leer(Context c) {
        try {
            return new ArrayList<>(Files.readAllLines(archivo(c).toPath(), StandardCharsets.UTF_8));
        } catch (IOException e) {
            return new ArrayList<>();
        }
    }

    static synchronized void anotar(Context c, String que) {
        Log.i("Lena", que);
        List<String> todo = leer(c);
        todo.add(new SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(new Date()) + "  " + que.replace('\n', ' '));
        try {
            Files.write(archivo(c).toPath(), todo.subList(Math.max(0, todo.size() - RENGLONES), todo.size()), StandardCharsets.UTF_8);
        } catch (IOException e) {
            Log.w("Lena", "No pude anotar", e);
        }
    }
}

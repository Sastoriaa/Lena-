package lena.asistente;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import java.io.File;
import java.io.IOException;
import java.nio.file.Files;

/** Para probarla desde el PC: una orden escrita, o una grabación que se atiende como si llegara del micrófono. */
public final class Cable extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i) {
        Oido oido = Oido.encendida;
        if (oido == null) {
            Diario.anotar(c, "Llegó una prueba por cable, pero estoy apagada.");
            return;
        }
        String orden = i.getStringExtra("orden"), audio = i.getStringExtra("audio");
        if (orden != null) oido.encolar(() -> oido.obedecer(Ordenes.entender(orden)));
        if (audio != null) oido.encolar(() -> {
            try {
                byte[] b = Files.readAllBytes(new File(c.getExternalFilesDir(null), new File(audio).getName()).toPath());
                float[] voz = new float[(b.length - 44) / 2];  // WAV de 16 kHz, un canal
                for (int k = 0; k < voz.length; k++) voz[k] = (short) (b[44 + 2 * k] & 0xFF | b[45 + 2 * k] << 8) / 32768f;
                oido.atender(voz);
            } catch (IOException e) {
                Diario.anotar(c, "No pude leer la prueba: " + e);
            }
        });
    }
}

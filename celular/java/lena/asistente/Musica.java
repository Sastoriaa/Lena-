package lena.asistente;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.provider.Settings;
import android.view.KeyEvent;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** Maneja el reproductor, también con el celular bloqueado. */
final class Musica {
    static final String YOUTUBE_MUSIC = "com.google.android.apps.youtube.music";
    // Formas de pedirle una canción. Cuál acepta solo se sabe probando: la que sirve queda de primera.
    private static final List<String> FORMAS = Arrays.asList("dirección", "búsqueda", "identificador", "abrirla");

    private final Context app;
    private final AudioManager audio;

    Musica(Context c) {
        app = c.getApplicationContext();
        audio = app.getSystemService(AudioManager.class);
    }

    /** Lo que salió mal, o null si se pudo. No se llama desde el hilo de la pantalla. */
    String hacer(Ordenes.Orden o) {
        switch (o.accion) {
            case SIGUIENTE: return tecla(KeyEvent.KEYCODE_MEDIA_NEXT);
            case ANTERIOR: return tecla(KeyEvent.KEYCODE_MEDIA_PREVIOUS);
            case PAUSAR: return tecla(KeyEvent.KEYCODE_MEDIA_PAUSE);
            case SEGUIR: return tecla(KeyEvent.KEYCODE_MEDIA_PLAY);
            case SUBIR: return volumen(audio.getStreamVolume(AudioManager.STREAM_MUSIC) + paso());
            case BAJAR: return volumen(audio.getStreamVolume(AudioManager.STREAM_MUSIC) - paso());
            case VOLUMEN: return volumen(Math.round(Integer.parseInt(o.que) * audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC) / 100f));
            case PONER: return poner(o.que);
            default: return "No entendí qué hacer.";
        }
    }

    private String tecla(int cual) {
        audio.dispatchMediaKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, cual));
        audio.dispatchMediaKeyEvent(new KeyEvent(KeyEvent.ACTION_UP, cual));
        return null;
    }

    private int paso() {
        return Math.max(1, Math.round(audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC) * 0.13f));
    }

    private String volumen(int cual) {
        int maximo = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
        audio.setStreamVolume(AudioManager.STREAM_MUSIC, Math.max(0, Math.min(maximo, cual)), 0);
        return null;
    }

    static boolean puedeManejar(Context c) {
        return c.getSystemService(android.app.NotificationManager.class).isNotificationListenerAccessGranted(new ComponentName(c, Permiso.class));
    }

    private MediaController reproductor() {
        if (!puedeManejar(app)) return null;
        for (MediaController m : app.getSystemService(MediaSessionManager.class).getActiveSessions(new ComponentName(app, Permiso.class)))
            if (YOUTUBE_MUSIC.equals(m.getPackageName())) return m;
        return null;
    }

    private String poner(String que) {
        if (!puedeManejar(app)) return "Falta el permiso para manejar la música.";
        Buscador.Cancion cancion;
        try {
            cancion = Buscador.buscar(que);
        } catch (IOException e) {
            Diario.anotar(app, "Sin respuesta de YouTube Music: " + e);
            return "No pude buscarla: revisa el internet.";
        }
        if (cancion == null) return "No encontré «" + que + "».";
        Diario.anotar(app, "Encontré «" + cancion.titulo + "», de " + cancion.artista());

        var guardado = app.getSharedPreferences("lena", Context.MODE_PRIVATE);
        List<String> formas = new ArrayList<>(FORMAS);
        String mejor = guardado.getString("forma", "");
        if (formas.remove(mejor)) formas.add(0, mejor);
        for (String forma : formas) {
            MediaController m = reproductor();
            if (m == null && !forma.equals("abrirla")) continue;
            if (forma.equals("abrirla") && !Settings.canDrawOverlays(app)) return "Falta activar «Abrir YouTube Music bloqueado».";
            long empezo = SystemClock.elapsedRealtime();
            String antes = titulo(m);
            try {
                pedir(m, forma, cancion);
            } catch (RuntimeException e) {
                Diario.anotar(app, "Por " + forma + ": " + e);
                continue;
            }
            String suena = esperar(cancion, antes, forma.equals("abrirla") ? 12_000 : 5_000);
            Diario.anotar(app, "Por " + forma + ": " + (suena == null ? "no cambió" : "suena «" + suena + "»")
                    + " (" + (SystemClock.elapsedRealtime() - empezo) + " ms, permite " + permite(m) + ")");
            if (suena != null) {
                guardado.edit().putString("forma", forma).apply();
                return null;
            }
        }
        return "YouTube Music no la quiso poner.";
    }

    private void pedir(MediaController m, String forma, Buscador.Cancion c) {
        switch (forma) {
            case "dirección":
                m.getTransportControls().playFromUri(Uri.parse(c.url()), null);
                break;
            case "búsqueda":
                Bundle datos = new Bundle();
                datos.putString(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/audio");
                datos.putString(MediaStore.EXTRA_MEDIA_TITLE, c.titulo);
                datos.putString(MediaStore.EXTRA_MEDIA_ARTIST, c.artista());
                m.getTransportControls().playFromSearch(c.titulo + " " + c.artista(), datos);
                break;
            case "identificador":
                m.getTransportControls().playFromMediaId(c.id, null);
                break;
            default:
                app.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(c.url())).setPackage(YOUTUBE_MUSIC).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        }
    }

    /** El título que quedó sonando, o null si no fue esa canción. */
    private String esperar(Buscador.Cancion c, String antes, long cuanto) {
        long limite = SystemClock.elapsedRealtime() + cuanto;
        String espera = Ordenes.normalizar(c.titulo);
        while (SystemClock.elapsedRealtime() < limite) {
            SystemClock.sleep(200);
            MediaController m = reproductor();
            String ahora = titulo(m);
            PlaybackState estado = m == null ? null : m.getPlaybackState();
            if (estado == null || estado.getState() != PlaybackState.STATE_PLAYING || ahora.isEmpty()) continue;
            String dice = Ordenes.normalizar(ahora);
            // Si ya sonaba esa misma, no hay cambio que esperar.
            if (dice.contains(espera) || espera.contains(dice) || !ahora.equals(antes) && SystemClock.elapsedRealtime() > limite - 1000) return ahora;
        }
        return null;
    }

    private static String titulo(MediaController m) {
        MediaMetadata datos = m == null ? null : m.getMetadata();
        String t = datos == null ? null : datos.getString(MediaMetadata.METADATA_KEY_TITLE);
        return t == null ? "" : t;
    }

    private static String permite(MediaController m) {
        PlaybackState e = m == null ? null : m.getPlaybackState();
        if (e == null) return "?";
        long a = e.getActions();
        return ((a & PlaybackState.ACTION_PLAY_FROM_URI) != 0 ? "dirección " : "") + ((a & PlaybackState.ACTION_PLAY_FROM_SEARCH) != 0 ? "búsqueda " : "")
                + ((a & PlaybackState.ACTION_PLAY_FROM_MEDIA_ID) != 0 ? "identificador " : "") + a;
    }
}

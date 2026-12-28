package lena.asistente;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.media.ToneGenerator;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;
import com.k2fsa.sherpa.onnx.OfflineModelConfig;
import com.k2fsa.sherpa.onnx.OfflineRecognizer;
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig;
import com.k2fsa.sherpa.onnx.OfflineStream;
import com.k2fsa.sherpa.onnx.SileroVadModelConfig;
import com.k2fsa.sherpa.onnx.Vad;
import com.k2fsa.sherpa.onnx.VadModelConfig;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Escucha aunque el celular esté bloqueado. El audio vive solo en memoria, y lo que no va con ella se descarta sin anotarse. */
public final class Oido extends Service {
    static final int MUESTRAS = 16_000;
    static final String APAGAR = "apagar", CANAL = "oido";
    private static final int BLOQUE = 512;
    private static final long ATENTA = 8_000, TRAS_LA_MUSICA = 10 * 60_000;

    static volatile Oido encendida;          // para la pantalla y las pruebas por cable
    static volatile String estado = "Apagada";

    private volatile boolean seguir;
    private volatile long atentaHasta;
    private long ultimaMusica;
    private AudioManager audio;
    private Musica musica;
    private OfflineRecognizer modelo;
    private ExecutorService cola;
    private PowerManager.WakeLock despierto;

    @Override public IBinder onBind(Intent i) {
        return null;
    }

    static void encender(Context c) {
        ajustes(c).edit().putBoolean("encendida", true).apply();
        c.startForegroundService(new Intent(c, Oido.class));
    }

    static void apagar(Context c) {
        ajustes(c).edit().putBoolean("encendida", false).apply();
        c.stopService(new Intent(c, Oido.class));
    }

    static android.content.SharedPreferences ajustes(Context c) {
        return c.getSharedPreferences("lena", MODE_PRIVATE);
    }

    @Override public int onStartCommand(Intent i, int marcas, int id) {
        if (i != null && APAGAR.equals(i.getAction())) {
            apagar(this);
            return START_NOT_STICKY;
        }
        try {
            startForeground(1, notificacion("Preparándome…"), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE);
        } catch (RuntimeException e) {  // Android solo deja encender el micrófono con la app a la vista
            Diario.anotar(this, "No pude encender el micrófono: " + e);
            stopSelf();
            return START_NOT_STICKY;
        }
        if (encendida == null) {
            encendida = this;
            seguir = true;
            audio = getSystemService(AudioManager.class);
            musica = new Musica(this);
            cola = Executors.newSingleThreadExecutor();
            despierto = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "lena:oido");
            new Thread(this::escuchar, "oido").start();
        }
        return START_NOT_STICKY;
    }

    @Override public void onDestroy() {
        seguir = false;
        encendida = null;
        estado = "Apagada";
    }

    private Notification notificacion(String texto) {
        NotificationManager n = getSystemService(NotificationManager.class);
        n.createNotificationChannel(new NotificationChannel(CANAL, "Cuando Lena escucha", NotificationManager.IMPORTANCE_LOW));
        PendingIntent abrir = PendingIntent.getActivity(this, 0, new Intent(this, Pantalla.class), PendingIntent.FLAG_IMMUTABLE);
        PendingIntent parar = PendingIntent.getService(this, 1, new Intent(this, Oido.class).setAction(APAGAR), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CANAL).setSmallIcon(R.drawable.aviso).setContentTitle("Lena").setContentText(texto).setOngoing(true)
                .setContentIntent(abrir).addAction(new Notification.Action.Builder(null, "Apagar", parar).build()).build();
    }

    private void decir(String nuevo) {
        if (nuevo.equals(estado) || !seguir) return;
        estado = nuevo;
        getSystemService(NotificationManager.class).notify(1, notificacion(nuevo));
    }

    // ---------- Escuchar ----------

    private OfflineRecognizer cargarModelo() {
        OfflineModelConfig m = new OfflineModelConfig();
        m.getTransducer().setEncoder("encoder.int8.onnx");
        m.getTransducer().setDecoder("decoder.int8.onnx");
        m.getTransducer().setJoiner("joiner.int8.onnx");
        m.setTokens("tokens.txt");
        m.setModelType("nemo_transducer");
        m.setNumThreads(2);
        OfflineRecognizerConfig todo = new OfflineRecognizerConfig();
        todo.setModelConfig(m);
        return new OfflineRecognizer(getAssets(), todo);
    }

    private Vad cargarVad() {
        SileroVadModelConfig s = new SileroVadModelConfig();
        s.setModel("silero_vad.onnx");
        s.setMinSilenceDuration(0.6f);
        s.setMinSpeechDuration(0.25f);
        s.setMaxSpeechDuration(12);
        s.setWindowSize(BLOQUE);
        VadModelConfig v = new VadModelConfig();
        v.setSileroVadModelConfig(s);
        v.setSampleRate(MUESTRAS);
        return new Vad(getAssets(), v);
    }

    /** Con música, y un rato después por si le piden que siga; nunca durante una llamada. */
    private boolean toca() {
        if (audio.getMode() != AudioManager.MODE_NORMAL) return false;
        long ahora = SystemClock.elapsedRealtime();
        if (audio.isMusicActive()) ultimaMusica = ahora;
        return ajustes(this).getBoolean("siempre", false) || ultimaMusica > 0 && ahora - ultimaMusica < TRAS_LA_MUSICA;
    }

    private void escuchar() {
        Vad vad = null;
        AudioRecord micro = null;
        try {
            modelo = cargarModelo();
            vad = cargarVad();
            short[] crudo = new short[BLOQUE];
            float[] bloque = new float[BLOQUE];
            long revisado = 0;
            boolean toca = false;
            despierto.acquire();
            while (seguir) {
                long ahora = SystemClock.elapsedRealtime();
                if (ahora - revisado > 1000) {
                    revisado = ahora;
                    toca = toca();
                    decir(toca ? "Te escucho. Di «Lena…»" : "Te escucho cuando pongas música");
                }
                if (!toca) {
                    if (micro != null) {
                        micro.release();
                        micro = null;
                        vad.reset();
                    }
                    if (despierto.isHeld()) despierto.release();
                    SystemClock.sleep(1000);
                    continue;
                }
                if (micro == null) {
                    if (!despierto.isHeld()) despierto.acquire();
                    micro = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, MUESTRAS, AudioFormat.CHANNEL_IN_MONO,
                            AudioFormat.ENCODING_PCM_16BIT, MUESTRAS * 2 * 2);
                    micro.startRecording();
                }
                int leidas = micro.read(crudo, 0, BLOQUE);
                if (leidas < BLOQUE) {  // otra app se quedó con el micrófono
                    micro.release();
                    micro = null;
                    SystemClock.sleep(1000);
                    continue;
                }
                for (int k = 0; k < BLOQUE; k++) bloque[k] = crudo[k] / 32768f;
                vad.acceptWaveform(bloque);
                while (!vad.empty()) {
                    float[] frase = vad.front().getSamples();
                    vad.pop();
                    encolar(() -> atender(frase));
                }
            }
        } catch (Throwable e) {
            Diario.anotar(this, "Dejé de escuchar: " + e);
            stopSelf();
        } finally {
            if (micro != null) micro.release();
            if (vad != null) vad.release();
            if (despierto.isHeld()) despierto.release();
            cola.execute(() -> {  // de último: antes termina lo que estuviera haciendo
                if (modelo != null) modelo.release();
            });
            cola.shutdown();
        }
    }

    // ---------- Entender ----------

    private String transcribir(float[] voz) {
        OfflineStream s = modelo.createStream();
        try {
            s.acceptWaveform(voz, MUESTRAS);
            modelo.decode(s);
            return modelo.getResult(s).getText().trim();
        } finally {
            s.release();
        }
    }

    void atender(float[] voz) {
        long empezo = SystemClock.elapsedRealtime();
        String dijo = transcribir(voz), orden = Ordenes.separarNombre(dijo);
        if (orden == null) {
            if (empezo > atentaHasta || dijo.isEmpty()) return;  // no era con ella
            orden = dijo;
        }
        atentaHasta = 0;
        Diario.anotar(this, "Oí «" + dijo + "» (" + (SystemClock.elapsedRealtime() - empezo) + " ms)");
        Ordenes.Orden o = Ordenes.entender(orden);
        if (!Ordenes.clara(o)) o = Ordenes.adivinar(confirmar(voz, o));
        obedecer(o);
    }

    /** Los nombres de canciones se oyen dos veces: la segunda, con el reconocedor de Android. */
    private Ordenes.Orden confirmar(float[] voz, Ordenes.Orden primera) {
        long empezo = SystemClock.elapsedRealtime();
        String mejor = Reconocedor.oir(this, voz);
        if (mejor == null) return primera;
        Diario.anotar(this, "Android oyó «" + mejor + "» (" + (SystemClock.elapsedRealtime() - empezo) + " ms)");
        String sinNombre = Ordenes.separarNombre(mejor);
        for (String t : new String[] {sinNombre, mejor, mejor.replaceFirst("^\\S+\\s+", "")}) {
            Ordenes.Orden o = t == null ? primera : Ordenes.entender(t);
            if (t != null && o.accion != Ordenes.Accion.NO_SE && o.accion != Ordenes.Accion.LLAMADA) return o;
        }
        return primera;
    }

    void obedecer(Ordenes.Orden o) {
        if (o.accion == Ordenes.Accion.LLAMADA) {
            atentaHasta = SystemClock.elapsedRealtime() + ATENTA;
            sonar(ToneGenerator.TONE_PROP_BEEP);
            return;
        }
        String fallo = musica.hacer(o);
        Diario.anotar(this, o + (fallo == null ? ": listo" : ": " + fallo));
        if (fallo != null) {
            sonar(ToneGenerator.TONE_PROP_NACK);
            decir(fallo);
        }
    }

    private void sonar(int cual) {
        try {
            ToneGenerator t = new ToneGenerator(AudioManager.STREAM_MUSIC, 60);
            t.startTone(cual, 200);
            SystemClock.sleep(250);
            t.release();
        } catch (RuntimeException e) {
            Diario.anotar(this, "No pude sonar: " + e);
        }
    }

    void encolar(Runnable que) {
        cola.execute(() -> {
            try {
                que.run();
            } catch (RuntimeException e) {  // una frase que falla no la deja sorda
                Diario.anotar(this, "Algo falló: " + e);
            }
        });
    }
}

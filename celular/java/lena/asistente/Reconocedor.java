package lena.asistente;

import android.content.Context;
import android.content.Intent;
import android.media.AudioFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import java.io.IOException;
import java.io.OutputStream;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Vuelve a oír una frase con el reconocedor de Android, que sabe de nombres propios. Solo recibe lo que iba dirigido a Lena.
 * El que usa internet le manda esa frase a Google: solo si se activó en la pantalla.
 */
final class Reconocedor {
    private Reconocedor() {}

    /** Lo que entendió, o null. No se llama desde el hilo de la pantalla. */
    static String oir(Context c, float[] voz) {
        if (Build.VERSION.SDK_INT < 33) return null;  // antes no aceptaba una grabación
        String dijo = Oido.ajustes(c).getBoolean("google", false) && SpeechRecognizer.isRecognitionAvailable(c) ? intentar(c, voz, false) : null;
        return dijo != null || !SpeechRecognizer.isOnDeviceRecognitionAvailable(c) ? dijo : intentar(c, voz, true);
    }

    private static String intentar(Context c, float[] voz, boolean dentro) {
        Handler principal = new Handler(Looper.getMainLooper());
        CountDownLatch listo = new CountDownLatch(1);
        String[] dijo = {null};
        SpeechRecognizer[] motor = {null};
        ParcelFileDescriptor[] tubo;
        try {
            tubo = ParcelFileDescriptor.createPipe();
        } catch (IOException e) {
            return null;
        }
        Intent pedido = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "es-CO")
                .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, tubo[0])
                .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1)
                .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING, AudioFormat.ENCODING_PCM_16BIT)
                .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, Oido.MUESTRAS);
        principal.post(() -> {
            try {
                motor[0] = dentro ? SpeechRecognizer.createOnDeviceSpeechRecognizer(c) : SpeechRecognizer.createSpeechRecognizer(c);
                motor[0].setRecognitionListener(new RecognitionListener() {
                    @Override public void onResults(Bundle r) {
                        List<String> todo = r.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                        if (todo != null && !todo.isEmpty() && !todo.get(0).isEmpty()) dijo[0] = todo.get(0);
                        listo.countDown();
                    }

                    @Override public void onError(int cual) {
                        Diario.anotar(c, "El reconocedor de Android" + (dentro ? " sin internet" : "") + " falló: " + cual);
                        listo.countDown();
                    }

                    @Override public void onReadyForSpeech(Bundle b) {}
                    @Override public void onBeginningOfSpeech() {}
                    @Override public void onRmsChanged(float v) {}
                    @Override public void onBufferReceived(byte[] b) {}
                    @Override public void onEndOfSpeech() {}
                    @Override public void onPartialResults(Bundle b) {}
                    @Override public void onEvent(int n, Bundle b) {}
                });
                motor[0].startListening(pedido);
            } catch (RuntimeException e) {
                Diario.anotar(c, "El reconocedor de Android no abrió: " + e);
                listo.countDown();
            }
        });
        new Thread(() -> {
            try (OutputStream sale = new ParcelFileDescriptor.AutoCloseOutputStream(tubo[1])) {
                sale.write(pcm(voz));
            } catch (IOException e) {
                // cerró antes de terminar de oír: ya tiene lo que necesitaba
            }
        }).start();
        try {
            listo.await(8, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        principal.post(() -> {
            if (motor[0] != null) motor[0].destroy();
        });
        try {
            tubo[0].close();
        } catch (IOException e) {
            // ya estaba cerrado
        }
        return dijo[0];
    }

    /** Con medio segundo de silencio al final, para que sepa que ahí terminó. */
    private static byte[] pcm(float[] voz) {
        byte[] b = new byte[(voz.length + Oido.MUESTRAS / 2) * 2];
        for (int i = 0; i < voz.length; i++) {
            int v = Math.max(-32768, Math.min(32767, Math.round(voz[i] * 32767)));
            b[2 * i] = (byte) v;
            b[2 * i + 1] = (byte) (v >> 8);
        }
        return b;
    }
}

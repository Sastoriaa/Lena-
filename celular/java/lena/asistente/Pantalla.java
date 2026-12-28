package lena.asistente;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.function.BooleanSupplier;

/** Encenderla, darle los permisos que Android exige a mano, probarla y ver qué entendió. */
public final class Pantalla extends Activity {
    private static final int FONDO = 0xFF15111C, TARJETA = 0xFF231B2E, ACENTO = 0xFFFF6F8B, CLARO = 0xFFF6F0F7, TENUE = 0xFFB9AEC4, BIEN = 0xFF7FD6A4;

    private final Handler reloj = new Handler(Looper.getMainLooper());
    private final List<Runnable> alDia = new ArrayList<>();  // cada renglón sabe ponerse al día
    private LinearLayout todo;
    private boolean pidiendo;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        ScrollView rueda = new ScrollView(this);
        rueda.setBackgroundColor(FONDO);
        rueda.setFitsSystemWindows(true);
        todo = new LinearLayout(this);
        todo.setOrientation(LinearLayout.VERTICAL);
        todo.setPadding(dp(20), dp(12), dp(20), dp(32));
        rueda.addView(todo);
        setContentView(rueda);

        ImageView lena = new ImageView(this);
        lena.setImageResource(R.drawable.lena);
        lena.setContentDescription("Lena");
        todo.addView(lena, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(250)));
        TextView estado = texto("", 18, CLARO);
        estado.setGravity(Gravity.CENTER);
        poner(estado, 4);
        TextView boton = boton("", true);
        poner(boton, 14);
        boton.setOnClickListener(v -> {
            if (Oido.encendida != null) Oido.apagar(this);
            else if (tieneMicrofono()) Oido.encender(this);
            else pedirMicrofono();
            reloj.postDelayed(this::ponerAlDia, 300);
        });
        alDia.add(() -> {
            estado.setText(Oido.estado);
            boton.setText(Oido.encendida == null ? "Empezar a escuchar" : "Apagar");
        });

        titulo("Lo que necesito");
        permiso("Micrófono", "Para oírte. Lo que no me dices a mí se descarta al instante.", this::tieneMicrofono, this::pedirMicrofono);
        permiso("Manejar la música", "Android lo llama «acceso a notificaciones», pero no las leo. Si dice que es un ajuste restringido, toca aquí abajo «Desbloquear».",
                () -> Musica.puedeManejar(this), () -> abrir(Build.VERSION.SDK_INT >= 30
                        ? new Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS).putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME, new ComponentName(this, Permiso.class).flattenToString())
                        : new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS), new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)));
        TextView desbloquear = boton("Desbloquear ese ajuste", false);
        poner(desbloquear, 8);
        desbloquear.setOnClickListener(v -> {
            avisar("Toca los tres puntos de arriba y elige «Permitir ajustes restringidos».");
            abrir(infoDeLaApp());
        });
        alDia.add(() -> desbloquear.setVisibility(Musica.puedeManejar(this) ? View.GONE : View.VISIBLE));
        permiso("Seguir con la pantalla bloqueada", "Que Android no me cierre para ahorrar batería.",
                () -> getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName()),
                () -> abrir(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())), infoDeLaApp()));
        if (Build.MANUFACTURER.equalsIgnoreCase("Xiaomi")) {
            permiso("Ahorro de batería de Xiaomi", "En «Ahorro de batería» elige «Sin restricciones», y activa «Inicio automático».",
                    () -> Oido.ajustes(this).getBoolean("xiaomi", false), () -> {
                        Oido.ajustes(this).edit().putBoolean("xiaomi", true).apply();
                        abrir(infoDeLaApp());
                    });
        }

        titulo("A tu gusto");
        interruptor("google", "Entender mejor los nombres", "Cuando me pides una canción, esa frase se manda a Google para reconocer el nombre. Apagado, uso solo lo que haya en el celular y me equivoco más.");
        interruptor("siempre", "Escuchar también sin música", "Normalmente te oigo mientras suena algo y 10 minutos después. Siempre encendido gasta más batería.");
        permiso("Abrir YouTube Music bloqueado", "Solo hace falta si no me deja poner canciones de otra forma. En Xiaomi activa también «Mostrar en pantalla de bloqueo» y «Abrir ventanas en segundo plano».",
                () -> Settings.canDrawOverlays(this), () -> abrir(new Intent("miui.intent.action.APP_PERM_EDITOR").putExtra("extra_pkgname", getPackageName()),
                        new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + getPackageName()))));

        titulo("Probar sin hablar");
        EditText cual = new EditText(this);
        cual.setText("PRIDE de Kendrick Lamar");
        cual.setTextColor(CLARO);
        cual.setSingleLine(true);
        cual.setContentDescription("Canción para probar");
        poner(cual, 0);
        TextView cancion = boton("Ponla en 10 segundos (bloquea el celular)", false);
        poner(cancion, 8);
        cancion.setOnClickListener(v -> probar(new Ordenes.Orden(Ordenes.Accion.PONER, cual.getText().toString().trim()), 10_000));
        TextView siguiente = boton("Pasar la canción en 10 segundos", false);
        poner(siguiente, 8);
        siguiente.setOnClickListener(v -> probar(new Ordenes.Orden(Ordenes.Accion.SIGUIENTE, ""), 10_000));

        titulo("Lo último que pasó");
        TextView diario = texto("", 13, TENUE);
        diario.setTypeface(Typeface.MONOSPACE);
        diario.setTextIsSelectable(true);
        poner(diario, 0);
        TextView copiar = boton("Copiar", false);
        poner(copiar, 10);
        copiar.setOnClickListener(v -> {
            getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Lena", Build.MANUFACTURER + " " + Build.MODEL + ", Android " + Build.VERSION.RELEASE + "\n" + String.join("\n", Diario.leer(this))));
            avisar("Copiado");
        });
        alDia.add(() -> {
            List<String> ultimo = Diario.leer(this);
            Collections.reverse(ultimo);
            String nuevo = ultimo.isEmpty() ? "Todavía nada." : String.join("\n", ultimo.subList(0, Math.min(25, ultimo.size())));
            if (!nuevo.contentEquals(diario.getText())) diario.setText(nuevo);
        });
    }

    @Override protected void onResume() {
        super.onResume();
        // Tras prender el celular, o si el sistema la cerró: con la app a la vista ya se puede encender el micrófono.
        if (Oido.encendida == null && Oido.ajustes(this).getBoolean("encendida", false) && tieneMicrofono()) Oido.encender(this);
        ponerAlDia();
        reloj.postDelayed(cadaSegundo, 1000);
    }

    @Override protected void onPause() {
        super.onPause();
        reloj.removeCallbacks(cadaSegundo);
    }

    private final Runnable cadaSegundo = new Runnable() {
        @Override public void run() {
            ponerAlDia();
            reloj.postDelayed(this, 1000);
        }
    };

    private void ponerAlDia() {
        for (Runnable r : alDia) r.run();
    }

    // ---------- Permisos ----------

    private boolean tieneMicrofono() {
        return checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    private void pedirMicrofono() {
        pidiendo = true;
        requestPermissions(Build.VERSION.SDK_INT >= 33 ? new String[] {Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS}
                : new String[] {Manifest.permission.RECORD_AUDIO}, 1);
    }

    @Override public void onRequestPermissionsResult(int cual, String[] permisos, int[] dados) {
        super.onRequestPermissionsResult(cual, permisos, dados);
        // Si ya lo negó dos veces, Android no vuelve a preguntar: queda en los ajustes.
        if (pidiendo && permisos.length > 0 && !tieneMicrofono() && !shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO)) abrir(infoDeLaApp());
        pidiendo = false;
        ponerAlDia();
    }

    private Intent infoDeLaApp() {
        return new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName()));
    }

    private void abrir(Intent... opciones) {
        for (Intent i : opciones) {
            try {
                startActivity(i);
                return;
            } catch (ActivityNotFoundException | SecurityException e) {
                // este celular no tiene esa pantalla: la siguiente
            }
        }
        avisar("No encontré esa pantalla en este celular.");
    }

    private void probar(Ordenes.Orden o, long espera) {
        Oido oido = Oido.encendida;
        if (oido == null) {
            avisar("Primero toca «Empezar a escuchar».");
            return;
        }
        avisar("En 10 segundos. Ya puedes bloquear el celular.");
        reloj.postDelayed(() -> oido.encolar(() -> oido.obedecer(o)), espera);
    }

    // ---------- Piezas ----------

    private int dp(float n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    private void avisar(String que) {
        Toast.makeText(this, que, Toast.LENGTH_LONG).show();
    }

    private void poner(View v, int arriba) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(arriba);
        todo.addView(v, p);
    }

    private TextView texto(String que, int tam, int color) {
        TextView t = new TextView(this);
        t.setText(que);
        t.setTextSize(tam);
        t.setTextColor(color);
        return t;
    }

    private void titulo(String que) {
        TextView t = texto(que, 15, ACENTO);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setAccessibilityHeading(true);
        poner(t, 28);
    }

    private GradientDrawable caja(int color) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(14));
        return g;
    }

    private TextView boton(String que, boolean principal) {
        TextView b = texto(que, 16, principal ? 0xFF2A0C14 : CLARO);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setGravity(Gravity.CENTER);
        b.setMinHeight(dp(52));
        b.setPadding(dp(16), dp(10), dp(16), dp(10));
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(0x40FFFFFF), caja(principal ? ACENTO : 0xFF3A2D49), null));
        b.setClickable(true);
        b.setFocusable(true);
        return b;
    }

    /** Un renglón con su explicación y, a la derecha, cómo está. */
    private TextView renglon(String nombre, String porque, Runnable alTocar) {
        LinearLayout fila = new LinearLayout(this);
        fila.setGravity(Gravity.CENTER_VERTICAL);
        fila.setPadding(dp(16), dp(14), dp(16), dp(14));
        fila.setBackground(new RippleDrawable(ColorStateList.valueOf(0x30FFFFFF), caja(TARJETA), null));
        LinearLayout letras = new LinearLayout(this);
        letras.setOrientation(LinearLayout.VERTICAL);
        letras.addView(texto(nombre, 16, CLARO));
        letras.addView(texto(porque, 13, TENUE));
        fila.addView(letras, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        TextView como = texto("", 14, ACENTO);
        como.setTypeface(Typeface.DEFAULT_BOLD);
        como.setPadding(dp(14), 0, 0, 0);
        fila.addView(como);
        fila.setOnClickListener(v -> alTocar.run());
        poner(fila, 10);
        return como;
    }

    private void permiso(String nombre, String porque, BooleanSupplier listo, Runnable pedir) {
        TextView como = renglon(nombre, porque, pedir);
        alDia.add(() -> {
            como.setText(listo.getAsBoolean() ? "Listo" : "Activar");
            como.setTextColor(listo.getAsBoolean() ? BIEN : ACENTO);
        });
    }

    private void interruptor(String cual, String nombre, String porque) {
        TextView como = renglon(nombre, porque, () -> {
            Oido.ajustes(this).edit().putBoolean(cual, !Oido.ajustes(this).getBoolean(cual, false)).apply();
            ponerAlDia();
        });
        alDia.add(() -> {
            boolean si = Oido.ajustes(this).getBoolean(cual, false);
            como.setText(si ? "Sí" : "No");
            como.setTextColor(si ? BIEN : TENUE);
        });
    }
}

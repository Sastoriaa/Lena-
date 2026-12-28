"""Arma la app de Lena para Android: python celular/construir.py [--probar canciones.txt | --instalar]

Las herramientas y el modelo de voz están en ~/.lena/android. La firma también: sin la misma firma, el celular
no acepta una versión nueva encima de la anterior.
"""
import secrets, shutil, subprocess, sys, zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = Path.home() / ".lena" / "android"
JAVA = next((RAIZ / "jdk").glob("jdk*")) / "bin"
SDK = RAIZ / "build-tools" / "android-16"
ANDROID = RAIZ / "platform" / "android-36" / "android.jar"
MODELO = next((RAIZ / "ligero").glob("sherpa-onnx-*"))
KOTLIN, SHERPA = RAIZ / "bajado" / "kotlin.jar", RAIZ / "sherpa"
SALIDA, OBRA = Path.home() / "Downloads" / "Lena.apk", RAIZ / "obra"


def correr(*orden):
    r = subprocess.run([str(x) for x in orden], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"Falló {Path(str(orden[0])).name}:\n{r.stdout[-4000:]}{r.stderr[-4000:]}")
    return r.stdout


def herramienta(jar, clase, *resto):  # los .bat de Google no se llevan bien con las rutas: se llama al jar
    return correr(JAVA / "java.exe", "-cp", SDK / "lib" / jar, clase, *resto)


def probar(*archivos):
    """La parte que entiende las órdenes y busca canciones no depende del celular: se corre aquí."""
    clases = OBRA / "pruebas"
    shutil.rmtree(clases, ignore_errors=True)
    clases.mkdir(parents=True)
    correr(JAVA / "javac.exe", "-nowarn", "-encoding", "UTF-8", "-d", clases, *(AQUI / "java/lena/asistente" / f"{n}.java" for n in ("Ordenes", "Buscador")), AQUI / "pruebas/Prueba.java")
    return correr(JAVA / "java.exe", "-cp", clases, "lena.asistente.Prueba", *archivos)


def firma():
    llave, clave = RAIZ / "firma" / "lena.p12", RAIZ / "firma" / "clave.txt"
    if not llave.exists():
        llave.parent.mkdir(exist_ok=True)
        clave.write_text(secrets.token_urlsafe(24), encoding="ascii")
        correr(JAVA / "keytool.exe", "-genkeypair", "-keystore", llave, "-storetype", "PKCS12", "-storepass:file", clave, "-alias", "lena",
               "-keyalg", "RSA", "-keysize", "3072", "-validity", "20000", "-dname", "CN=Lena")
    return ["--ks", llave, "--ks-pass", f"file:{clave}", "--ks-key-alias", "lena"]


def armar():
    shutil.rmtree(OBRA / "app", ignore_errors=True)
    for d in ("java", "clases", "dex"):
        (OBRA / "app" / d).mkdir(parents=True)
    obra = OBRA / "app"
    correr(SDK / "aapt2.exe", "compile", "--dir", AQUI / "res", "-o", obra / "res.zip")
    correr(SDK / "aapt2.exe", "link", "-o", obra / "base.apk", "-I", ANDROID, "--manifest", AQUI / "AndroidManifest.xml", "--java", obra / "java", obra / "res.zip")
    librerias = [SHERPA / "classes.jar", KOTLIN]
    correr(JAVA / "javac.exe", "-Xlint:-options", "-encoding", "UTF-8", "--release", "17", "-d", obra / "clases", "-cp", ";".join(map(str, [ANDROID, *librerias])),
           *(AQUI / "java").rglob("*.java"), *(obra / "java").rglob("*.java"))
    with zipfile.ZipFile(obra / "clases.jar", "w") as z:
        for f in (obra / "clases").rglob("*.class"):
            z.write(f, f.relative_to(obra / "clases").as_posix())
    herramienta("d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", "29", "--lib", ANDROID, "--output", obra / "dex", obra / "clases.jar", *librerias)

    with zipfile.ZipFile(obra / "base.apk", "a", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((obra / "dex").glob("*.dex")):
            z.write(f, f.name)
        # Sin comprimir: así Android los usa desde la app misma, sin sacar copias.
        for abi in ("arm64-v8a", "armeabi-v7a"):
            for f in (SHERPA / "jni" / abi / n for n in ("libonnxruntime.so", "libsherpa-onnx-jni.so")):
                z.write(f, f"lib/{abi}/{f.name}", zipfile.ZIP_STORED)
        for n in ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"):
            z.write(MODELO / n, f"assets/{n}", zipfile.ZIP_STORED)
        z.write(RAIZ / "bajado" / "silero_vad.onnx", "assets/silero_vad.onnx", zipfile.ZIP_STORED)
    correr(SDK / "zipalign.exe", "-f", "-P", "16", "4", obra / "base.apk", obra / "alineada.apk")
    herramienta("apksigner.jar", "com.android.apksigner.ApkSignerTool", "sign", *firma(), "--out", SALIDA, obra / "alineada.apk")
    herramienta("apksigner.jar", "com.android.apksigner.ApkSignerTool", "verify", SALIDA)
    correr(SDK / "zipalign.exe", "-c", "-P", "16", "4", SALIDA)
    print(f"Lista: {SALIDA} ({SALIDA.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    if "--probar" in sys.argv:
        print(probar(*sys.argv[sys.argv.index("--probar") + 1:]), end="")
    else:
        print(probar(), end="")
        armar()
        if "--instalar" in sys.argv:
            print(correr(RAIZ / "platform-tools/platform-tools/adb.exe", "install", "-r", SALIDA), end="")

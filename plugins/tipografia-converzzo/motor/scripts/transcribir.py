"""Transcribe el video con tiempos por palabra.
Intenta faster-whisper (corre en el computador, gratis). Si Whisper no está disponible (por ejemplo,
huggingface.co bloqueado), usa Parakeet v3 con sherpa-onnx, que se baja de GitHub.
Uso: python transcribir.py video.mp4 transcripcion.json [idioma]
Salida: [{"text": "...", "start": 1.23, "end": 1.5}, ...] (segundos) e imprime el texto con tiempos.
"""
import json, os, subprocess, sys
import numpy as np

video, salida = sys.argv[1], sys.argv[2]
idioma = sys.argv[3] if len(sys.argv) > 3 else None
RATE = 16000
PARAKEET = os.environ.get("PARAKEET_DIR") or os.path.expanduser("~/.cache/parakeet/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8")


def con_whisper(audio):
    from faster_whisper import WhisperModel
    try:
        import ctranslate2
        cuda = ctranslate2.get_cuda_device_count() > 0 and os.environ.get("EFECTOS_CPU") != "1"
    except Exception:
        cuda = False
    nombre = os.environ.get("EFECTOS_WHISPER") or ("medium" if cuda else "small")
    try:
        modelo = WhisperModel(nombre, device="cuda" if cuda else "cpu", compute_type="float16" if cuda else "int8")
    except Exception:
        modelo = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = modelo.transcribe(audio, language=idioma, word_timestamps=True, vad_filter=True)
    palabras = []
    for s in list(segs):
        for w in s.words or []:
            palabras.append({"text": w.word.strip(), "start": round(w.start, 2), "end": round(w.end, 2)})
    return palabras


PARAKEET_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2"
ARCHIVOS_PARAKEET = ["encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"]


def asegurar_sherpa():
    """Instala sherpa-onnx si no está (la primera vez)."""
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        print("Instalando sherpa-onnx (solo la primera vez)...", file=sys.stderr)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "sherpa-onnx"], check=True)


def asegurar_modelo_parakeet():
    """Baja el modelo Parakeet v3 desde GitHub si no está en la carpeta (solo la primera vez)."""
    if all(os.path.exists(os.path.join(PARAKEET, f)) for f in ARCHIVOS_PARAKEET):
        return
    import tarfile, tempfile, urllib.request
    padre = os.path.dirname(PARAKEET)
    os.makedirs(padre, exist_ok=True)
    print("Bajando el modelo Parakeet v3 desde GitHub (unos 480 MB, solo la primera vez)...", file=sys.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        destino = os.path.join(tmp, "modelo.tar.bz2")
        urllib.request.urlretrieve(PARAKEET_URL, destino)
        with tarfile.open(destino, "r:bz2") as tar:
            tar.extractall(padre)
    if not all(os.path.exists(os.path.join(PARAKEET, f)) for f in ARCHIVOS_PARAKEET):
        raise RuntimeError(f"El modelo Parakeet no quedó completo en {PARAKEET}")


def con_parakeet(audio):
    asegurar_sherpa()
    asegurar_modelo_parakeet()
    import sherpa_onnx
    d = PARAKEET
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=f"{d}/encoder.int8.onnx", decoder=f"{d}/decoder.int8.onnx", joiner=f"{d}/joiner.int8.onnx",
        tokens=f"{d}/tokens.txt", model_type="nemo_transducer", num_threads=os.cpu_count() or 4)
    palabras = []
    trozo_len = 60 * RATE  # trozos de 60 s; cada trozo suma su desfase
    for i in range(0, len(audio), trozo_len):
        off = i / RATE
        s = rec.create_stream()
        s.accept_waveform(RATE, audio[i:i + trozo_len])
        rec.decode_stream(s)
        cur = None
        for tok, st in zip(s.result.tokens, s.result.timestamps):
            # un token que empieza con espacio o con "▁" abre una palabra nueva
            if cur is None or tok.startswith("▁") or tok.startswith(" "):
                if cur is not None:
                    palabras.append(cur)
                cur = {"text": "", "start": st + off, "end": st + off + 0.08}
            cur["text"] += tok.replace("▁", "").replace(" ", "")
        if cur is not None:
            palabras.append(cur)
    # quita tokens vacíos y ajusta el fin de cada palabra al inicio de la siguiente
    palabras = [p for p in palabras if p["text"].strip()]
    for a, b in zip(palabras, palabras[1:]):
        a["end"] = min(a["end"], b["start"])
    return [{"text": p["text"].strip(), "start": round(p["start"], 2), "end": round(p["end"], 2)} for p in palabras]


# El audio se lee con ffmpeg (más compatible que el lector interno).
crudo = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                       capture_output=True, check=True).stdout
audio = np.frombuffer(crudo, np.int16).astype(np.float32) / 32768.0

try:
    palabras = con_whisper(audio)
except Exception as e:
    print(f"Whisper no disponible ({e}); usando Parakeet v3.", file=sys.stderr)
    palabras = con_parakeet(audio)

json.dump(palabras, open(salida, "w"), ensure_ascii=False)
linea, t0 = [], None
for w in palabras:
    t0 = w["start"] if t0 is None else t0
    linea.append(w["text"])
    if len(linea) >= 10:
        print(f"[{t0:6.2f}] {' '.join(linea)}")
        linea, t0 = [], None
if linea:
    print(f"[{t0:6.2f}] {' '.join(linea)}")

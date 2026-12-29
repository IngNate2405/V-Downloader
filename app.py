"""Embudo para Vercel: busca un video con yt-dlp, lo prepara en /tmp y lo manda al teléfono."""
import hashlib, hmac, ipaddress, os, re, shutil, socket, stat, tempfile, time
from pathlib import Path
from urllib.parse import quote, urlparse

import imageio_ffmpeg
from flask import Flask, Response, jsonify, request, send_from_directory
from yt_dlp import YoutubeDL
from yt_dlp.utils import YoutubeDLError

WEB = Path(__file__).resolve().parent / "web"
MAX_BYTES = 200 * 1024 * 1024   # /tmp tiene 500 MB, y unir audio y video ocupa el doble
MAX_SEG = 220                   # la función se corta a los 300 s
CLAVE = os.environ.get("CLAVE", "").strip()
SESION = hmac.new(CLAVE.encode(), b"embudo-sesion-v1", hashlib.sha256).hexdigest()

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 20000


class Tope(Exception):
    pass


def ffmpeg():
    exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
    if os.access(exe, os.X_OK):
        return str(exe)
    copia = Path(tempfile.gettempdir()) / "ffmpeg"
    if not copia.exists():
        shutil.copy(exe, copia)
        copia.chmod(copia.stat().st_mode | stat.S_IXUSR)
    return str(copia)


def error(msg, status=422):
    return jsonify(error=msg), status


def amable(e):
    t = str(e).lower()
    print("yt-dlp:", str(e)[:600], flush=True)  # se ve en Vercel > Logs
    for claves, msg in [
        (("unsupported url",), "Ese sitio o enlace no es compatible."),
        (("drm",), "El video está protegido (DRM) y no se puede descargar."),
        (("not a bot", "rate-limit", "rate limit", "429", "blocked", "403"), "El sitio bloqueó al servidor de Vercel. Intenta más tarde."),
        (("private", "login", "log in", "sign in", "cookies", "empty media"), "El video es privado o el sitio pide iniciar sesión."),
        (("no video",), "Esa publicación no tiene video."),
        (("not available", "unavailable", "removed", "404"), "El video no está disponible o fue borrado."),
        (("resolve", "timed out", "connect"), "No hubo conexión con el sitio."),
    ]:
        if any(c in t for c in claves):
            return msg
    return "No se pudo descargar ese video."


def host_publico(host):
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError):
        return False
    return bool(ips) and all(ipaddress.ip_address(i.split("%")[0]).is_global for i in ips)


def leer_url(d):
    m = re.search(r"https?://\S+", str(d.get("url", ""))[:3000])  # acepta texto con el link adentro
    if not m:
        return None
    try:
        host = urlparse(m.group(0)).hostname
    except ValueError:
        return None
    return m.group(0) if host and host_publico(host) else None


def opciones(carpeta, **extra):
    o = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "playlist_items": "1",
         "socket_timeout": 20, "retries": 2, "cachedir": False, "ffmpeg_location": ffmpeg()}
    if os.environ.get("COOKIES", "").strip():
        f = Path(carpeta) / "cookies.txt"
        f.write_text(os.environ["COOKIES"].strip() + "\n", "utf-8")
        o["cookiefile"] = str(f)
    return {**o, **extra}


def primero(info):
    while info and "entries" in info:
        info = next((e for e in info["entries"] if e), None)
    return info


@app.before_request
def acceso():
    if not request.path.startswith("/api/"):
        return None
    if len(CLAVE) < 8:
        return error("Falta configurar CLAVE en Vercel (mínimo 8 caracteres). Después vuelve a desplegar.", 503)
    if request.path == "/api/entrar":
        return None
    if hmac.compare_digest(request.cookies.get("embudo", "").encode(), SESION.encode()):
        return None
    llave = request.headers.get("Authorization", "")  # lo usa el Atajo del iPhone
    if llave and hmac.compare_digest(llave.removeprefix("Bearer ").strip().encode(), CLAVE.encode()):
        return None
    if llave:
        time.sleep(1.5)
    return error("clave", 401)


@app.after_request
def cabeceras(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["X-Robots-Tag"] = "noindex"
    if request.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/")
def inicio():
    return send_from_directory(WEB, "index.html")


@app.get("/<path:nombre>")
def estatico(nombre):
    return send_from_directory(WEB, nombre)


def datos():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


@app.post("/api/entrar")
def entrar():
    if not hmac.compare_digest(str(datos().get("clave", "")).strip().encode(), CLAVE.encode()):
        time.sleep(1.5)
        return error("Esa clave no es correcta.", 403)
    r = jsonify(ok=True)
    r.set_cookie("embudo", SESION, max_age=31536000, httponly=True, samesite="Strict", secure=request.host.split(":")[0] not in ("localhost", "127.0.0.1"))
    return r


@app.get("/api/sesion")
def sesion():
    return jsonify(ok=True)


@app.post("/api/bajar")
def bajar():
    d = datos()
    url, q = leer_url(d), str(d.get("calidad") or "1080")
    if not url:
        return error("Pega un enlace válido que empiece con https://", 400)
    if q not in ("1080", "720", "480", "mp3"):
        return error("Calidad no válida.", 400)
    limite = time.monotonic() + MAX_SEG

    def vigilar(p):
        if (p.get("total_bytes") or p.get("downloaded_bytes") or 0) > MAX_BYTES:
            raise Tope("El video pesa más de 200 MB. Prueba con una calidad menor.")
        if time.monotonic() > limite:
            raise Tope("La descarga tardó demasiado. Prueba con una calidad menor.")

    tmp = tempfile.mkdtemp(prefix="embudo-")
    salida = Path(tmp) / "salida"
    if q == "mp3":
        fmt = {"format": "ba/b", "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"}]}
    else:  # H.264 + AAC en MP4: lo que acepta Fotos del iPhone
        fmt = {"format": "bv*+ba/b", "format_sort": ["vcodec:h264", f"res:{q}", "acodec:aac"],
               "merge_output_format": "mp4",
               "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]}
    try:
        with YoutubeDL(opciones(tmp, outtmpl=str(salida / "video.%(ext)s"), progress_hooks=[vigilar], **fmt)) as y:
            info = primero(y.extract_info(url, download=True))
        archivo = next(iter(sorted(salida.glob("video.*"), key=lambda f: -f.stat().st_size)), None)
        if not archivo:
            raise Tope("No se encontró ningún video en ese enlace.")
    except Tope as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return error(str(e))
    except YoutubeDLError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return error(amable(e))
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    titulo = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", (info or {}).get("title") or "video").strip()[:80] or "video"
    peso = archivo.stat().st_size

    def partes():
        with archivo.open("rb") as f:
            while b := f.read(1 << 18):
                yield b

    r = Response(partes(), mimetype="audio/mpeg" if q == "mp3" else "video/mp4")
    r.call_on_close(lambda: shutil.rmtree(tmp, ignore_errors=True))
    r.headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(titulo + archivo.suffix, safe="")
    r.headers["X-Peso"] = str(peso)
    r.headers["X-Nombre"] = quote(titulo + archivo.suffix, safe="")
    return r

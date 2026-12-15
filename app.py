from flask import Flask, request, send_from_directory, jsonify, make_response
import base64
from report_engine import build_pdf, send_report
import requests
from bs4 import BeautifulSoup
from groq import Groq
import json
from datetime import datetime
import uuid
import hashlib
import os
import html
import time
from urllib.parse import urlsplit
from quiz_engine import generate, GenerationError
from werkzeug.middleware.proxy_fix import ProxyFix

app = Flask(__name__)
# Caddy es el único proxy del servicio interno de DonWeb.
if os.environ.get("QUIZGENIX_TRUST_PROXY") == "1":
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)

# =========================
# 🔑 API KEY SEGURA (desde Render)
# =========================
api_key = os.environ.get("GROQ_API_KEY")

if not api_key:
    raise ValueError("Falta configurar GROQ_API_KEY")

client = Groq(api_key=api_key, max_retries=0)

# =========================
# ⚙️ CONFIGURACIÓN
# =========================
MODEL_NAME = os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b")
FALLBACK_MODEL = os.environ.get("GROQ_FALLBACK_MODEL") or None

GOOGLE_SCRIPT_URL = os.environ.get(
    "GOOGLE_SCRIPT_URL",
    "https://script.google.com/macros/s/AKfycbybOrZVzoZYjIvagGcb7wfQwevVM93wIq4AMijPdLG82HXwXwxuC0p8pK4m-p4LACEYPg/exec"
)

# Almacenamiento temporal
quizzes = {}

# =========================
# 🎨 ESTILO VISUAL GENERAL
# =========================
BASE_STYLE = """
<style>
    :root {
        --bg-1: #d7c8bb;
        --bg-2: #b8a99c;
        --glass: rgba(255,255,255,0.20);
        --glass-strong: rgba(255,255,255,0.32);
        --border: rgba(255,255,255,0.34);
        --text: #2f2c2a;
        --muted: #6d655f;
        --shadow: 0 20px 60px rgba(67, 53, 44, 0.20);
        --radius: 24px;
        --accent: rgba(58, 52, 48, 0.88);
        --accent-hover: rgba(40, 36, 33, 0.96);
        --success: rgba(209, 238, 218, 0.75);
        --danger: rgba(248, 215, 218, 0.78);
        --warning: rgba(255, 243, 205, 0.78);
    }

    * {
        box-sizing: border-box;
    }

    html {
        scroll-behavior: smooth;
    }

    body {
        margin: 0;
        min-height: 100vh;
        font-family: Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont,
                     "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
        color: var(--text);
        background:
            radial-gradient(circle at 15% 20%, rgba(255,255,255,0.65), transparent 32%),
            radial-gradient(circle at 86% 14%, rgba(196,176,158,0.72), transparent 34%),
            radial-gradient(circle at 54% 92%, rgba(244,225,208,0.58), transparent 38%),
            linear-gradient(135deg, var(--bg-1), var(--bg-2));
        background-attachment: fixed;
        position: relative;
    }

    body::before,
    body::after {
        content: "";
        position: fixed;
        pointer-events: none;
        border-radius: 999px;
        filter: blur(70px);
        opacity: 0.45;
        z-index: 0;
    }

    body::before {
        width: 310px;
        height: 310px;
        background: rgba(255, 235, 214, 0.85);
        top: 7%;
        left: -70px;
    }

    body::after {
        width: 360px;
        height: 360px;
        background: rgba(168, 151, 138, 0.74);
        right: -90px;
        bottom: 2%;
    }

    .page-shell {
        position: relative;
        z-index: 1;
        width: min(920px, calc(100% - 28px));
        margin: 0 auto;
        padding: 42px 0 64px;
    }

    .glass {
        background: var(--glass);
        border: 1px solid var(--border);
        box-shadow: var(--shadow);
        backdrop-filter: blur(24px);
        -webkit-backdrop-filter: blur(24px);
        border-radius: var(--radius);
    }

    .hero {
        padding: 28px;
        margin-bottom: 20px;
    }

    .eyebrow {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 7px 11px;
        border-radius: 999px;
        background: rgba(255,255,255,0.24);
        border: 1px solid rgba(255,255,255,0.34);
        font-size: 12px;
        font-weight: 700;
        letter-spacing: .08em;
        text-transform: uppercase;
        color: var(--muted);
        margin-bottom: 13px;
    }

    h1, h2, h3, p {
        margin-top: 0;
    }

    h1 {
        font-size: clamp(28px, 5vw, 44px);
        line-height: 1.04;
        margin-bottom: 10px;
        letter-spacing: -0.035em;
    }

    h2 {
        font-size: 23px;
        margin-bottom: 8px;
    }

    h3 {
        font-size: 17px;
    }

    .subtitle,
    .muted {
        color: var(--muted);
        line-height: 1.55;
    }

    .card {
        padding: 24px;
        margin-bottom: 16px;
    }

    .form-grid {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 14px;
    }

    .field {
        margin-bottom: 15px;
    }

    .field.full {
        grid-column: 1 / -1;
    }

    label {
        display: block;
        font-size: 13px;
        font-weight: 700;
        margin-bottom: 7px;
        color: rgba(47, 44, 42, 0.88);
    }

    input[type="text"],
    input[type="email"],
    textarea {
        width: 100%;
        border: 1px solid rgba(255,255,255,0.38);
        outline: none;
        background: rgba(255,255,255,0.34);
        color: var(--text);
        border-radius: 15px;
        padding: 13px 14px;
        font: inherit;
        box-shadow: inset 0 1px 0 rgba(255,255,255,0.26);
        transition: .2s ease;
    }

    textarea {
        min-height: 170px;
        resize: vertical;
        line-height: 1.5;
    }

    input:focus,
    textarea:focus {
        background: rgba(255,255,255,0.48);
        border-color: rgba(255,255,255,0.75);
        box-shadow: 0 0 0 4px rgba(255,255,255,0.12);
    }

    .btn {
        appearance: none;
        border: 0;
        cursor: pointer;
        width: 100%;
        min-height: 50px;
        padding: 13px 18px;
        border-radius: 16px;
        background: var(--accent);
        color: white;
        font-weight: 750;
        font-size: 15px;
        letter-spacing: .01em;
        transition: transform .15s ease, background .15s ease, box-shadow .15s ease;
        box-shadow: 0 12px 30px rgba(45, 39, 35, 0.18);
    }

    .btn:hover {
        background: var(--accent-hover);
        transform: translateY(-1px);
    }

    .btn:active {
        transform: translateY(0);
    }

    a {
        color: #403a36;
        font-weight: 700;
        text-decoration: none;
    }

    a:hover {
        text-decoration: underline;
    }

    .quiz-meta {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 14px;
    }

    .pill {
        border: 1px solid rgba(255,255,255,0.36);
        background: rgba(255,255,255,0.23);
        border-radius: 999px;
        padding: 7px 11px;
        font-size: 12px;
        font-weight: 700;
        color: var(--muted);
    }

    .question-card {
        padding: 22px;
        margin-bottom: 14px;
    }

    .question-number {
        font-size: 12px;
        text-transform: uppercase;
        letter-spacing: .1em;
        font-weight: 800;
        color: var(--muted);
        margin-bottom: 8px;
    }

    .question-text {
        font-size: 17px;
        line-height: 1.5;
        font-weight: 760;
        margin-bottom: 15px;
    }

    .option {
        position: relative;
        display: flex;
        align-items: flex-start;
        gap: 11px;
        padding: 12px 13px;
        margin: 8px 0;
        border-radius: 14px;
        border: 1px solid rgba(255,255,255,0.28);
        background: rgba(255,255,255,0.20);
        cursor: pointer;
        transition: .16s ease;
        line-height: 1.38;
    }

    .option:hover {
        background: rgba(255,255,255,0.34);
        transform: translateX(2px);
    }

    .option input[type="radio"] {
        margin-top: 3px;
        accent-color: #4c4540;
        transform: scale(1.08);
        flex: 0 0 auto;
    }

    .result-summary {
        display: grid;
        grid-template-columns: 1fr auto;
        gap: 18px;
        align-items: center;
    }

    .score {
        display: inline-flex;
        align-items: baseline;
        gap: 4px;
        font-size: clamp(34px, 7vw, 54px);
        font-weight: 850;
        letter-spacing: -0.05em;
    }

    .score small {
        font-size: 16px;
        color: var(--muted);
        letter-spacing: 0;
    }

    .result-card {
        padding: 20px;
        margin-bottom: 12px;
    }

    .result-card.correcta {
        background: var(--success);
    }

    .result-card.incorrecta {
        background: var(--danger);
    }

    .result-card.blanco {
        background: var(--warning);
    }

    .answer-line {
        margin-bottom: 6px;
        line-height: 1.48;
    }

    .created-box {
        text-align: center;
        padding: 32px 24px;
    }

    .created-link {
        display: block;
        padding: 12px 14px;
        margin: 14px 0;
        border-radius: 14px;
        word-break: break-all;
        background: rgba(255,255,255,0.28);
        border: 1px solid rgba(255,255,255,0.34);
    }

    .footer-note {
        text-align: center;
        color: var(--muted);
        font-size: 12px;
        margin-top: 18px;
    }

    @media (max-width: 700px) {
        .page-shell {
            width: min(100% - 18px, 920px);
            padding: 18px 0 36px;
        }

        .hero,
        .card,
        .question-card {
            padding: 18px;
        }

        .form-grid {
            grid-template-columns: 1fr;
        }

        .field.full {
            grid-column: auto;
        }

        .result-summary {
            grid-template-columns: 1fr;
        }

        h1 {
            font-size: 30px;
        }
    }
    /* QuizGenix brand — shared across generator, quizzes and results */
    :root { --bg-1:#f6f7fc; --bg-2:#f6f7fc; --glass:#fff; --glass-strong:#fff; --border:#e4e7f0; --text:#18243b; --muted:#56637a; --shadow:0 12px 35px #18243b0b; --radius:18px; --accent:#6343d9; --accent-hover:#5031ba; --success:#e9f8ef; --danger:#fff0f0; --warning:#fff5dc; }
    body {background:#f6f7fc;font-family:system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}
    body::before,body::after {display:none;}
    .glass {background:var(--glass);backdrop-filter:none;-webkit-backdrop-filter:none;}
    .glass.result-card.correcta {background:var(--success);}
    .glass.result-card.incorrecta {background:var(--danger);}
    .glass.result-card.blanco {background:var(--warning);}
    .eyebrow,.pill {background:#eeeaff;color:#6343d9;border:0;}
    .question-card,.card,.hero {border:1px solid var(--border);}
    input[type=text],input[type=email],textarea,select {background:#fff;border:1px solid var(--border);border-radius:10px;color:var(--text);width:100%;font:inherit;padding:12px;}
    input:focus,textarea:focus,select:focus {outline:2px solid #a998ff;background:white;}
    .btn {border-radius:12px;box-shadow:none;}
    .btn:disabled {opacity:.6;cursor:wait;transform:none;}
    .option {background:#fff;border:1px solid var(--border);}
    .option:hover {background:#f8f6ff;border-color:var(--accent);}
    .option input[type=radio] {accent-color:var(--accent);}
    a {color:var(--accent);}
    .created-link {background:#f6f7fc;border:1px solid var(--border);}
    .qnav {background:white;border-bottom:1px solid var(--border);padding:15px max(18px,calc((100% - 920px)/2));display:flex;align-items:center;justify-content:space-between;gap:10px;}
    .qbrand {display:flex;align-items:center;gap:8px;font-weight:850;font-size:23px;color:#18243b;letter-spacing:-1px;}
    .qlogo {display:inline-grid;place-items:center;background:#6343d9;color:white;border-radius:10px;width:34px;height:34px;}
    .help {font-size:13px;color:var(--muted);margin-top:6px;}
    #generation-status {padding:14px;border-radius:10px;background:#eeeaff;color:#4932a2;margin-top:14px;}
</style>
"""


def page_html(title, content):
    return f"""
    <!DOCTYPE html>
    <html lang="es">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{html.escape(title)}</title>
        {BASE_STYLE}
    </head>
    <body>
        <header class="qnav"><a class="qbrand" href="/"><span class="qlogo">Q</span>QuizGenix<span style="color:#6343d9">.</span></a><a href="/">Inicio</a></header>
        <main class="page-shell">
            {content}
        </main>
    </body>
    </html>
    """


# =========================
# 🧑‍💼 ADMIN
# =========================
# Página comercial pública de QuizGenix
VIDRIERA_DIR = os.path.join(app.root_path, "vidriera")

@app.route("/")
def home():
    return send_from_directory(VIDRIERA_DIR, "index.html")

@app.route("/style.css")
def vidriera_css():
    return send_from_directory(VIDRIERA_DIR, "style.css")

@app.route("/script.js")
def vidriera_js():
    return send_from_directory(VIDRIERA_DIR, "script.js")


def admin_error(message, status=400):
    return page_html("QuizGenix — Generador", f"""
        <section class="glass hero"><span class="eyebrow">Generador</span>
        <h1>No se pudo crear la evaluación</h1><p class="subtitle">{html.escape(message)}</p>
        <a href="/admin">← Volver al generador</a></section>"""), status


@app.route("/admin", methods=["GET", "POST"])
def admin():
    if request.method == "POST":
        content = request.form.get("content", "").strip()
        legacy = "title" not in request.form
        title = request.form.get("title", request.form.get("modelo", "")).strip()
        category = request.form.get("category", "Automotor" if legacy else "General").strip()
        # Existing Sheets contract remains unchanged. New quizzes map category/title to marca/modelo.
        marca = request.form.get("marca", category).strip() if legacy else category
        modelo = title
        difficulty = request.form.get("difficulty", "Mixta")
        language = request.form.get("language", "Español")
        mode = request.form.get("mode", "multiple")
        source = request.form.get("source", "url" if legacy and content.startswith("http") else "text")
        instructions = request.form.get("instructions", "").strip()
        try:
            count = int(request.form.get("count", "15"))
            version_total = int(request.form.get("version_total", "1"))
            version_index = int(request.form.get("version_index", "1"))
            if not 1 <= version_index <= version_total <= 4:
                raise ValueError("Versiones inválidas")
        except ValueError:
            return admin_error("Cantidad de preguntas inválida.")
        if (not title or len(title)>150 or not marca or len(marca)>100 or not content or len(content)>12000 or len(instructions)>1000
            or count not in (5,10,15,20) or difficulty not in ("Básica","Intermedia","Avanzada","Mixta")
            or language not in ("Español","Inglés") or mode not in ("multiple","vf","mixed") or source not in ("text","url","topic")):
            return admin_error("Revisá los campos, la cantidad y los límites de caracteres.")
        if version_total > 1:
            modelo = f"{title} · Versión {version_index}"
            instructions += f"\nVersión {version_index}: mantené cobertura y dificultad equivalentes; se permiten preguntas comunes entre versiones."
        if source == "url":
            # Legacy URL import remains restricted to the protected administrator.
            # Reject internal destinations and validate every redirect before requesting it.
            try:
                import socket, ipaddress
                from urllib.parse import urljoin
                current = content
                for _ in range(5):
                    parsed = urlsplit(current)
                    if parsed.scheme not in ("http","https") or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None,80,443):
                        raise ValueError("URL inválida")
                    addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
                    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
                        raise ValueError("Destino no público")
                    with requests.get(current, timeout=(5,10), allow_redirects=False, stream=True) as response:
                        if response.is_redirect:
                            current = urljoin(current, response.headers["Location"])
                            continue
                        response.raise_for_status()
                        chunks = bytearray()
                        for chunk in response.iter_content(8192):
                            chunks.extend(chunk)
                            if len(chunks)>1_000_000:
                                raise ValueError("Página demasiado grande")
                        text = BeautifulSoup(bytes(chunks), "html.parser").get_text(" ", strip=True)[:12000]
                        break
                else:
                    raise ValueError("Demasiadas redirecciones")
                if not text.strip():
                    raise ValueError("Sin texto")
            except Exception:
                return admin_error("No pude leer esa URL pública. Pegá el texto directamente.")
        else:
            text = content
        started = time.monotonic()
        try:
            quiz_data = generate(client, MODEL_NAME, text, title, category, count, difficulty, language, mode, instructions, source, FALLBACK_MODEL)
        except GenerationError as exc:
            app.logger.warning("QuizGenix: generación fallida: %s", exc)
            return admin_error("No pudimos crear la evaluación. Intentá nuevamente.", 503)
        app.logger.warning("QuizGenix: IA completada en %.2fs (%s preguntas)", time.monotonic()-started, len(quiz_data))
        fingerprint = hashlib.sha256(json.dumps(sorted(" ".join(q["pregunta"].casefold().split()) for q in quiz_data), ensure_ascii=False).encode()).hexdigest()
        if fingerprint in request.form.getlist("previous_fingerprint"):
            return admin_error("La versión repite el conjunto de preguntas anterior. No se publicó.", 409)
        quiz_id = str(uuid.uuid4())
        started = time.monotonic()
        try:
            r = requests.post(GOOGLE_SCRIPT_URL, json={"tipo":"quiz", "quiz_id":quiz_id,"marca":marca,"modelo":modelo,"quiz_json":json.dumps(quiz_data,ensure_ascii=False)}, timeout=10)
            r.raise_for_status()
            check = requests.get(GOOGLE_SCRIPT_URL, params={"quiz_id":quiz_id}, timeout=10)
            check.raise_for_status()
            stored = check.json()
            if stored.get("quiz") != quiz_data:
                raise ValueError("No se verificó la evaluación")
        except Exception:
            app.logger.warning("QuizGenix: almacenamiento no confirmado")
            return admin_error("Las preguntas fueron generadas, pero no se pudo confirmar su almacenamiento. No se publicó un enlace sin verificar.", 502)
        app.logger.warning("QuizGenix: guardado verificado en %.2fs", time.monotonic()-started)
        # Production host is fixed for the known public domain; local tests retain their own URL.
        root = "https://quizgenix.com/" if request.host.split(":")[0] in ("quizgenix.com","www.quizgenix.com") else request.url_root
        link = f"{root}quiz/{quiz_id}"
        if request.form.get("batch_response") == "1":
            return jsonify(link=link, title=modelo, count=len(quiz_data), fingerprint=fingerprint)
        safe_link = html.escape(link, quote=True)
        return page_html("Quiz creado", f"""
        <section class="glass created-box"><span class="eyebrow">Quiz listo</span><h1>Evaluación creada</h1>
        <p class="subtitle"><b>{html.escape(marca)} · {html.escape(modelo)}</b> · {len(quiz_data)} preguntas</p>
        <a class="created-link" href="{safe_link}" target="_blank" rel="noopener">{safe_link}</a>
        <p><a href="{safe_link}" target="_blank" rel="noopener">Abrir evaluación →</a></p><p><a href="/admin">Crear otra evaluación</a></p></section>""")
    return page_html("QuizGenix — Generador", """
    <section class="glass hero"><span class="eyebrow">QuizGenix Studio · Acceso privado</span><h1>Creá una evaluación</h1><p class="subtitle">Transformá cualquier material en preguntas. Elegí el formato, el idioma y la dificultad.</p></section>
    <section class="glass card"><form method="post" id="generator"><div class="form-grid">
    <div class="field"><label for="title">Título de la evaluación</label><input id="title" name="title" type="text" maxlength="150" required placeholder="Ej. Capacitación en atención al cliente"></div>
    <div class="field"><label for="category">Categoría</label><select id="category" name="category"><option>General</option><option>Educación</option><option>Empresas</option><option>Idiomas</option><option>Automotor</option><option>Academias</option><option>Otra</option></select></div>
    <div class="field full"><label for="source">Fuente</label><select id="source" name="source"><option value="text">Texto de referencia</option><option value="url">Página web pública</option><option value="topic">Tema libre</option></select></div>
    <div class="field full"><label for="content">Material o tema</label><textarea id="content" name="content" maxlength="12000" required placeholder="Pegá el contenido que querés evaluar..."></textarea><p class="help" id="source-help">Hasta 12.000 caracteres. Revisá que el material contenga información suficiente.</p></div>
    <div class="field"><label for="count">Cantidad de preguntas</label><select id="count" name="count"><option>5</option><option>10</option><option selected>15</option><option>20</option></select></div>
    <div class="field"><label for="versions">Versiones independientes</label><select id="versions" name="versions"><option selected>1</option><option>2</option><option>3</option><option>4</option></select><p class="help">Cada versión tiene su propio enlace y se genera por separado.</p></div>
    <div class="field"><label for="difficulty">Dificultad</label><select id="difficulty" name="difficulty"><option>Básica</option><option selected>Intermedia</option><option>Avanzada</option><option>Mixta</option></select></div>
    <div class="field"><label for="mode">Tipo de preguntas</label><select id="mode" name="mode"><option value="multiple">Opción múltiple</option><option value="vf">Verdadero o falso</option><option value="mixed">Mixto (ambos)</option></select></div>
    <div class="field"><label for="language">Idioma de las preguntas</label><select id="language" name="language"><option>Español</option><option>Inglés</option></select></div>
    <div class="field full"><label for="instructions">Indicaciones adicionales (opcional)</label><textarea id="instructions" name="instructions" maxlength="1000" style="min-height:90px" placeholder="Ej. Priorizá casos prácticos..."></textarea></div>
    </div><button class="btn" id="generate-btn" type="submit">✦ Generar evaluación con IA</button><div id="generation-status" role="status" hidden>Estamos preparando tu evaluación. Por favor, permanecé en esta página hasta que esté lista.</div></form></section>
    <p class="footer-note">Revisá las preguntas antes de compartirlas.</p>
    <script>
    const source = document.getElementById('source');
    const material = document.getElementById('content');
    source.addEventListener('change', () => {material.placeholder = {text:'Pegá el contenido que querés evaluar...',url:'https://ejemplo.com/material',topic:'Ej. Fotosíntesis y respiración celular'}[source.value];document.getElementById('source-help').textContent = source.value==='topic'?'La IA utilizará conocimientos generales. Revisá las preguntas antes de compartir.':'Hasta 12.000 caracteres de material.';});
    const form = document.getElementById('generator');
    form.addEventListener('submit', async (event)=>{
        const total = Number(document.getElementById('versions').value);
        const btn = document.getElementById('generate-btn');
        const status = document.getElementById('generation-status');
        btn.disabled=true; status.hidden=false;
        if(total===1) return;
        event.preventDefault();
        const base = new FormData(form);
        const results = document.createElement('section');
        results.className='glass card';
        const heading=document.createElement('h2'); heading.textContent='Enlaces de esta generación'; results.append(heading);
        form.parentElement.after(results);
        let success=0;
        const fingerprints=[];
        try {
            for(let i=1;i<=total;i++) {
                status.textContent=`Preparando evaluación ${i} de ${total}. Por favor, permanecé en esta página.`;
                const data=new FormData(); for(const [k,v] of base) data.append(k,v);
                data.set('version_total',String(total)); data.set('version_index',String(i)); data.set('batch_response','1');
                for(const fp of fingerprints) data.append('previous_fingerprint',fp);
                const row=document.createElement('p'); row.textContent=`Versión ${i}: `; results.append(row);
                try {
                    const response=await fetch('/admin',{method:'POST',body:data,credentials:'same-origin'});
                    if(!response.ok) throw new Error(`HTTP ${response.status}`);
                    const quiz=await response.json();
                    const a=document.createElement('a'); a.href=quiz.link; a.textContent=quiz.link; a.target='_blank'; a.rel='noopener'; row.append(a);
                    fingerprints.push(quiz.fingerprint);
                    success++;
                } catch(err) { console.error('QuizGenix: error de generación', err); row.append('No pudimos crear esta evaluación. Intentá nuevamente.'); }
            }
            status.textContent=`Proceso finalizado: ${success} de ${total} versiones confirmadas. Copiá los enlaces antes de salir.`;
        } finally { btn.disabled=false; }
    });
    window.addEventListener('pageshow',()=>{document.getElementById('generate-btn').disabled=false;document.getElementById('generation-status').hidden=true;});
    </script>""")


# =========================
# 👤 USER
# =========================
@app.route("/quiz/<quiz_id>", methods=["GET"])
def quiz(quiz_id):
    try:
        r = requests.get(
            GOOGLE_SCRIPT_URL,
            params={"quiz_id": quiz_id},
            timeout=10
        )
    except Exception as e:
        return page_html(
            "Error",
            f"""
            <section class="glass hero">
                <span class="eyebrow">Error de conexión</span>
                <h1>No pude abrir esta evaluación</h1>
                <p class="subtitle">{html.escape(str(e))}</p>
            </section>
            """
        )

    if r.text == "NOT_FOUND":
        return page_html(
            "Quiz no encontrado",
            """
            <section class="glass hero">
                <span class="eyebrow">No encontrado</span>
                <h1>Este quiz no está disponible</h1>
                <p class="subtitle">Revisá el enlace o solicitá uno nuevo.</p>
            </section>
            """
        )

    try:
        data = r.json()
    except Exception:
        return page_html(
            "Error",
            """
            <section class="glass hero">
                <span class="eyebrow">Error</span>
                <h1>No pude leer esta evaluación</h1>
                <p class="subtitle">Intentá nuevamente en unos instantes.</p>
            </section>
            """
        )

    marca = data["marca"]
    modelo = data["modelo"]
    quiz_data = data["quiz"]

    questions_html = ""

    for i, q in enumerate(quiz_data):
        pregunta = html.escape(str(q["pregunta"]))
        options_html = ""

        for op in q["opciones"]:
            safe_op = html.escape(str(op), quote=True)
            options_html += f"""
            <label class="option">
                <input type="radio" name="q{i}" value="{safe_op}" required>
                <span>{safe_op}</span>
            </label>
            """

        questions_html += f"""
        <section class="glass question-card">
            <div class="question-number">Pregunta {i + 1} de {len(quiz_data)}</div>
            <div class="question-text">{pregunta}</div>
            {options_html}
        </section>
        """

    quiz_content = f"""
    <section class="glass hero">
        <span class="eyebrow">Evaluación</span>
        <h1>{html.escape(str(marca))} · {html.escape(str(modelo))}</h1>
        <p class="subtitle">Completá tus datos y respondé las {len(quiz_data)} preguntas.</p>
        <div class="quiz-meta">
            <span class="pill">{len(quiz_data)} preguntas</span>
            <span class="pill">Una respuesta por pregunta</span>
        </div>
    </section>

    <form method="post" action="/submit" onsubmit="bloquearRegresoAlQuiz()">
        <section class="glass card">
            <div class="form-grid">
                <div class="field">
                    <label>Email</label>
                    <input type="email" name="email" placeholder="nombre@empresa.com" required>
                </div>

                <div class="field">
                    <label>Nombre</label>
                    <input type="text" name="nombre" placeholder="Tu nombre" required>
                </div>

                <div class="field full">
                    <label>Equipo / curso / grupo</label>
                    <input type="text" name="equipo" placeholder="Ej. Ventas / 1° A / Grupo B" required>
                </div>
            </div>
        </section>

        {questions_html}

        <input type="hidden" name="quiz_id" value="{html.escape(str(quiz_id), quote=True)}">

        <section class="glass card">
            <button class="btn" type="submit">Enviar respuestas</button>
        </section>
    </form>
    <script>
    function bloquearRegresoAlQuiz() {{
        sessionStorage.setItem(
            "quiz_respondido_{quiz_id}",
            "true"
        );
    }}
    window.addEventListener("pageshow", function () {{
        if (
            sessionStorage.getItem(
                "quiz_respondido_{quiz_id}"
            ) === "true"
        ) {{
            window.location.replace("/quiz-finalizado");
        }}
    }});
    </script>
    """

    return page_html(f"Evaluación - {marca} {modelo}", quiz_content)


# =========================
# ✅ EVALUACIÓN FINALIZADA
# =========================
@app.route("/quiz-finalizado")
def quiz_finalizado():
    content = """
    <section class="glass hero">
        <span class="eyebrow">Evaluación finalizada</span>
        <h1>Esta evaluación ya fue enviada</h1>
        <p class="subtitle">
            No es posible volver a las preguntas desde esta pantalla.
        </p>
    </section>
    """
    return page_html("Evaluación finalizada", content)


# =========================
# 📊 RESULTADOS
# =========================
@app.route("/submit", methods=["POST"])
def submit():
    nombre = request.form["nombre"]
    email = request.form["email"]
    equipo = request.form["equipo"]
    quiz_id = request.form["quiz_id"]

    try:
        r = requests.get(
            GOOGLE_SCRIPT_URL,
            params={"quiz_id": quiz_id},
            timeout=10
        )
    except Exception as e:
        return page_html(
            "Error",
            f"""
            <section class="glass hero">
                <span class="eyebrow">Error de conexión</span>
                <h1>No pude calcular el resultado</h1>
                <p class="subtitle">{html.escape(str(e))}</p>
            </section>
            """
        )

    if r.text == "NOT_FOUND":
        return page_html(
            "Quiz no encontrado",
            """
            <section class="glass hero">
                <span class="eyebrow">No encontrado</span>
                <h1>Este quiz ya no está disponible</h1>
            </section>
            """
        )

    data = r.json()

    marca = data["marca"]
    modelo = data["modelo"]
    quiz_data = data["quiz"]

    score = 0
    detalle = ""
    report_answers = []

    for i, q in enumerate(quiz_data):
        respuesta_usuario = request.form.get(f"q{i}")
        correcta = q["correcta"]
        texto_correcto = correcta

        if not respuesta_usuario:
            estado = "blanco"
            icono = "🟡"
            titulo_estado = "Sin responder"
        elif respuesta_usuario == texto_correcto:
            score += 1
            estado = "correcta"
            icono = "🟢"
            titulo_estado = "Correcta"
        else:
            estado = "incorrecta"
            icono = "🔴"
            titulo_estado = "Incorrecta"

        report_answers.append({"pregunta": str(q["pregunta"]), "respuesta": respuesta_usuario, "correcta": str(texto_correcto), "estado": estado})
        detalle += f"""
        <section class="glass result-card {estado}">
            <div class="question-number">{icono} Pregunta {i + 1} · {titulo_estado}</div>
            <div class="question-text">{html.escape(str(q["pregunta"]))}</div>

            <div class="answer-line">
                <b>Tu respuesta:</b>
                {html.escape(str(respuesta_usuario)) if respuesta_usuario else "Sin responder"}
            </div>

            <div class="answer-line">
                <b>Respuesta correcta:</b>
                {html.escape(str(texto_correcto))}
            </div>
        </section>
        """

    total = len(quiz_data)
    porcentaje_num = round((score / total) * 100, 2) if total else 0
    porcentaje = f"{porcentaje_num}%"

    result_data = {
        "Nombre": nombre,
        "Email": email,
        "Equipo": equipo,
        "Marca": marca,
        "Modelo": modelo,
        "Puntaje": score,
        "Total": total,
        "Porcentaje": porcentaje,
        "Fecha": datetime.now().strftime("%Y-%m-%d %H:%M")
    }

    saved = False
    try:
        r = requests.post(
            GOOGLE_SCRIPT_URL,
            json={
                "fecha": result_data["Fecha"],
                "marca": result_data["Marca"],
                "modelo": result_data["Modelo"],
                "nombre": result_data["Nombre"],
                "email": result_data["Email"],
                "equipo": result_data["Equipo"],
                "puntaje": result_data["Puntaje"],
                "total": result_data["Total"],
                "porcentaje": result_data["Porcentaje"]
            },
            timeout=10
        )

        print("GOOGLE STATUS:", r.status_code)
        print("GOOGLE RESPONSE:", r.text)
        saved = r.ok and r.json().get("status") == "ok"

    except Exception as e:
        print("ERROR SHEETS:", e)

    report_html = ""
    try:
        pdf = build_pdf(result_data, report_answers)
        encoded = base64.b64encode(pdf).decode("ascii")
        report_html = f'<a class="btn" download="QuizGenix-informe.pdf" href="data:application/pdf;base64,{encoded}">Descargar informe PDF</a>'
        if saved:
            try:
                if send_report(result_data, pdf):
                    app.logger.info("QuizGenix: correo aceptado por SMTP")
                    report_html += '<p class="footer-note">Informe enviado al correo indicado (revisá también spam).</p>'
                else:
                    report_html += '<p class="footer-note">Tu informe está disponible para descargar.</p>'
            except Exception as exc:
                app.logger.warning("QuizGenix: error de correo (%s)", type(exc).__name__)
                report_html += '<p class="footer-note">No se pudo enviar el correo. Podés descargar tu informe.</p>'
    except Exception as exc:
        app.logger.warning("QuizGenix: error de PDF (%s)", type(exc).__name__)
        report_html = '<p class="footer-note">No se pudo generar el PDF. Tu resultado se muestra a continuación.</p>'
    storage_message = "Resultado registrado" if saved else "No se pudo confirmar el guardado del resultado"
    summary_content = f"""
    <section class="glass hero">
        <span class="eyebrow">Resultado</span>

        <div class="result-summary">
            <div>
                <h1>{html.escape(nombre)}</h1>
                <p class="subtitle">{html.escape(str(marca))} · {html.escape(str(modelo))}</p>
            </div>

            <div class="score">
                {score}/{total}
                <small>{porcentaje}</small>
            </div>
        </div>

        <div class="quiz-meta">
            <span class="pill">{html.escape(equipo)}</span>
            <span class="pill">{html.escape(email)}</span>
        </div>
    </section>

    {report_html}
    {detalle}

    <p class="footer-note">{storage_message} · {html.escape(result_data["Fecha"])}</p>
    """
    response = make_response(page_html("Resultado del examen", summary_content))
    response.headers["Cache-Control"] = "no-store"
    return response

# =========================
# 🚀 START
# =========================
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
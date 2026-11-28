#!/usr/bin/env python3
"""Jarvis — asistente local. Etapa 1.5: entrada por texto, salida por voz.

    python3 jarvis.py                  # modo interactivo
    python3 jarvis.py "abre vscode"    # un solo comando y sale

ENRUTADOR DE TRES CAPAS
-----------------------
  1. Patrones (regex)   → instantáneo, 0 ms, sin tocar el modelo.
  2. Clasificador (LLM) → si ningún patrón coincide, el modelo decide QUÉ
                          habilidad corresponde y con qué argumentos, y
                          devuelve JSON. ~1 s.
  3. Conversación       → si no es ninguna habilidad, responde como chat.

MODELO DE SEGURIDAD
-------------------
El modelo PROPONE, el código VALIDA y EJECUTA. Concretamente:

  · El clasificador solo puede nombrar claves que existan en SKILLS, un
    diccionario fijo definido abajo. Cualquier otro nombre se descarta.
  · Los argumentos se pasan como kwargs a funciones con firma declarada. Si
    el modelo inventa un parámetro, Python lanza TypeError y la orden cae a
    conversación.
  · Ninguna habilidad construye un comando a partir de texto del modelo:
    todas invocan subprocess con listas de argumentos fijas, nunca shell.
  · Los nombres de proyecto se resuelven con find_project(), que solo puede
    devolver un directorio que exista dentro de PROJECTS_BASE.

Es decir: el modelo elige entre N acciones predefinidas. No puede inventar
una acción nueva ni ejecutar texto arbitrario.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import unicodedata

import brain
import config
import ears

# ---------------------------------------------------------------------------
# Salida: pantalla y voz
# ---------------------------------------------------------------------------

_MARKUP = re.compile(r"[`*_#>\[\]()|]+")
_SPEAKING: subprocess.Popen | None = None
_GUARD: ears.EchoGuard | None = None   # activo solo en modo voz
_VOICE_MODE = False                    # True mientras corre voice_mode()


def hands_free() -> bool:
    """True si la respuesta solo se va a escuchar, no a leer.

    En modo voz la pantalla no sirve: lo que se habla es toda la salida. Las
    habilidades que muestran tablas tienen que decir el contenido, no un
    resumen que remita a lo impreso.
    """
    return _VOICE_MODE


def say(text: str) -> None:
    """Lee el texto en voz alta. No bloquea."""
    global _SPEAKING
    if not config.VOICE_ENABLED or not text.strip():
        return
    clean = _MARKUP.sub(" ", text)
    clean = re.sub(r"\s+", " ", clean).strip()[: config.VOICE_MAX_CHARS]
    if _SPEAKING and _SPEAKING.poll() is None:
        _SPEAKING.terminate()
    _SPEAKING = subprocess.Popen(
        ["say", "-v", config.VOICE_NAME, "-r", str(config.VOICE_RATE), clean]
    )
    if _GUARD is not None:
        # En modo voz, el oído debe ignorarse a sí mismo mientras habla.
        _GUARD.note_speech(clean, _SPEAKING)


def respond(text: str, speak: bool = True) -> None:
    print(f"\n{text}\n")
    if speak:
        say(text)


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def run(args: list[str], timeout: int = 25, check: bool = False) -> str:
    """Ejecuta un comando con lista de argumentos (nunca shell).

    Con check=True, un código de retorno distinto de cero devuelve el texto
    prefijado con __ERROR__, para no confundir un mensaje de error en stderr
    con salida legítima.
    """
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return f"__ERROR__ No encontré el comando {args[0]!r}."
    except subprocess.TimeoutExpired:
        return f"__ERROR__ {args[0]!r} se pasó del tiempo límite."
    output = (result.stdout or result.stderr or "").strip()
    if check and result.returncode != 0:
        return f"__ERROR__ {output}"
    return output


def osascript(script: str) -> str:
    return run(["osascript", "-e", script])


def clipboard() -> str:
    return run(["pbpaste"], timeout=5)


# Prefijos de cortesía que se descartan antes de buscar patrones, para que
# "Jarvis, por favor, ¿qué hora es?" llegue a la capa 1 como "qué hora es".
_COURTESY = re.compile(
    r"^(?:(?:hola|oye|ey|hey|jarvis|por\s+favor|disculpa|che)[\s,]+)+",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Minúsculas, sin signos de interrogación/exclamación, sin cortesías.

    Los signos se quitan en cualquier posición, no solo en los extremos: de
    otro modo "Jarvis, ¿qué hora es?" conserva el "¿" interior y no coincide
    con ningún patrón.
    """
    text = text.translate(str.maketrans("", "", "¿?¡!"))
    text = re.sub(r"\s+", " ", text.strip().rstrip(".")).lower()
    return _COURTESY.sub("", text).strip()


def _slug(text: str) -> str:
    """Colapsa un nombre a su forma comparable.

    "energy admin", "Energy-Admin" y "energy_admin" dan el mismo valor, y las
    tildes se transliteran, así que "Sistema Gestión de Finanzas" coincide con
    "sistema gestion de finanzas".
    """
    text = unicodedata.normalize("NFKD", text.lower())
    text = text.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", text)


def find_project(name: str):
    """Busca un proyecto dentro de PROJECTS_BASE, hasta dos niveles.

    Solo puede devolver un directorio existente bajo PROJECTS_BASE: es la
    frontera que impide que un nombre inventado por el modelo apunte a
    cualquier parte del disco.
    """
    target = _slug(name)
    base = config.PROJECTS_BASE
    if not base.is_dir() or not target:
        return None
    for level1 in sorted(base.iterdir()):
        if not level1.is_dir() or level1.name.startswith("."):
            continue
        if _slug(level1.name) == target:
            return level1
        try:
            for level2 in sorted(level1.iterdir()):
                if level2.is_dir() and not level2.name.startswith("."):
                    if _slug(level2.name) == target:
                        return level2
        except PermissionError:
            continue
    return None


def all_projects() -> list:
    """Todos los proyectos, como pares (categoría, Path)."""
    found = []
    base = config.PROJECTS_BASE
    if not base.is_dir():
        return found
    for level1 in sorted(base.iterdir()):
        if not level1.is_dir() or level1.name.startswith("."):
            continue
        try:
            children = [d for d in sorted(level1.iterdir())
                        if d.is_dir() and not d.name.startswith(".")]
        except PermissionError:
            children = []
        if children:
            found.extend((level1.name, d) for d in children)
        else:
            found.append(("", level1))
    return found


def project_names() -> list[str]:
    return [p.name for _c, p in all_projects()]


# ===========================================================================
# HABILIDADES — funciones con argumentos normales.
# Son las únicas acciones que Jarvis puede ejecutar, vengan de un patrón
# o del clasificador.
# ===========================================================================

def do_time() -> str:
    return dt.datetime.now().strftime("Son las %H:%M.")


def do_date() -> str:
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
             "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    now = dt.datetime.now()
    return f"Hoy es {dias[now.weekday()]} {now.day} de {meses[now.month - 1]} de {now.year}."


def do_greet() -> str:
    hour = dt.datetime.now().hour
    saludo = "Buenos días" if hour < 12 else "Buenas tardes" if hour < 20 else "Buenas noches"
    return f"{saludo}. ¿Qué necesitas?"


def do_open_app(app: str) -> str:
    spoken = re.sub(r"^(el|la|los|las)\s+", "", app.strip().lower())
    resolved = config.APPS.get(spoken, app.strip().title())
    out = run(["open", "-a", resolved])
    if "Unable to find application" in out or "no se pudo encontrar" in out.lower():
        return f"No encontré la aplicación {resolved}. Agrégala al diccionario APPS en config.py."
    return f"Abriendo {resolved}."


def do_volume(level: int | str | None = None, direction: str | None = None) -> str:
    if level is not None:
        try:
            value = max(0, min(100, int(level)))
        except (TypeError, ValueError):
            return f"No entendí el nivel de volumen {level!r}."
    else:
        current = osascript("output volume of (get volume settings)")
        try:
            current_value = int(current)
        except ValueError:
            current_value = 50
        delta = -15 if (direction or "").startswith(("baj", "men", "down")) else 15
        value = max(0, min(100, current_value + delta))
    osascript(f"set volume output volume {value}")
    return f"Volumen al {value} por ciento."


def do_mute() -> str:
    osascript("set volume with output muted")
    return "Silenciado."


def do_lock() -> str:
    say("Bloqueando.")
    run(["pmset", "displaysleepnow"])
    return "Pantalla bloqueada."


def do_list_projects(category: str | None = None,
                    read_names: bool | str = False) -> str:
    """Lista proyectos. Siempre imprime la tabla; lo que DICE depende del modo.

    category   limita a una categoría ("Laravel", "Servipag", ...)
    read_names pide que lea los nombres en voz alta, no solo el conteo
    """
    if isinstance(read_names, str):
        read_names = read_names.strip().lower() in ("true", "1", "si", "sí", "yes")

    projects = all_projects()
    if not projects:
        return f"No encontré proyectos en {config.PROJECTS_BASE}."

    if category:
        wanted = _slug(category)
        filtered = [(c, p) for c, p in projects if _slug(c) == wanted]
        if not filtered:
            disponibles = ", ".join(sorted({c for c, _p in projects if c}))
            return f"No tengo la categoría {category}. Tengo: {disponibles}."
        projects = filtered
        category = filtered[0][0] or category   # el nombre real de la carpeta

    # La tabla va a pantalla siempre: sirve si estás mirando.
    width = max(len(p.name) for _c, p in projects)
    current = None
    for group, path in projects:
        if group != current:
            print(f"\n  {group or '(raíz)'}")
            current = group
        marks = []
        if (path / ".git").is_dir():
            marks.append("git")
        if (path / ".ddev").is_dir():
            marks.append("ddev")
        if (path / "artisan").is_file():
            marks.append("laravel")
        print(f"    {path.name:<{width}}  {' '.join(marks)}")
    print()

    names = [p.name for _c, p in projects]

    # Si pidió los nombres, o si está en voz y son pocos, se leen.
    if read_names or (hands_free() and len(names) <= 10):
        if category:
            return f"En {category} tienes: " + ", ".join(names) + "."
        return f"Tus {len(names)} proyectos son: " + ", ".join(names) + "."

    if hands_free():
        # Demasiados para leer de corrido: resumen por categoría e invitación.
        counts: dict[str, int] = {}
        for group, _path in projects:
            counts[group or "sin categoría"] = counts.get(group or "sin categoría", 0) + 1
        partes = [f"{n} en {g}" for g, n in
                  sorted(counts.items(), key=lambda kv: -kv[1])]
        return (f"Tienes {len(names)} proyectos: " + ", ".join(partes)
                + ". Dime una categoría y te los leo.")

    return f"{len(names)} proyectos."


def do_open_project(project: str) -> str:
    path = find_project(project)
    if path is None:
        return f"No encontré el proyecto {project} en {config.PROJECTS_BASE}."
    run(["open", "-a", config.PROJECT_EDITOR, str(path)])
    return f"Abriendo {path.name} en el editor."


def do_git_status(project: str) -> str:
    path = find_project(project)
    if path is None:
        return f"No encontré el proyecto {project} en {config.PROJECTS_BASE}."
    if not (path / ".git").is_dir():
        return f"{path.name} no es un repositorio git."
    out = run(["git", "-C", str(path), "status", "--short", "--branch"], check=True)
    if out.startswith("__ERROR__"):
        return f"git falló en {path.name}: {out.replace('__ERROR__ ', '')}"
    print(out or "(limpio)")
    lines = [l for l in out.splitlines() if l and not l.startswith("##")]
    if not lines:
        return f"{path.name} está limpio."
    if hands_free() and len(lines) <= 6:
        archivos = [l[3:].strip() for l in lines]
        return (f"{path.name} tiene {len(lines)} cambios: "
                + ", ".join(archivos) + ".")
    return f"{path.name} tiene {len(lines)} archivos con cambios."


def _read_head(path, limit: int = 2500) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def do_describe_project(project: str) -> str:
    """Lee los archivos descriptivos del proyecto y pide al modelo un resumen."""
    path = find_project(project)
    if path is None:
        return f"No encontré el proyecto {project} en {config.PROJECTS_BASE}."

    pieces: list[str] = [f"Proyecto: {path.name}", f"Ruta: {path}"]

    try:
        top = sorted(p.name + ("/" if p.is_dir() else "")
                     for p in path.iterdir() if not p.name.startswith("."))[:40]
        pieces.append("Contenido raíz: " + ", ".join(top))
    except OSError:
        pass

    for candidate in ("README.md", "README.txt", "readme.md"):
        readme = path / candidate
        if readme.is_file():
            pieces.append(f"--- {candidate} ---\n{_read_head(readme, 3000)}")
            break

    composer = path / "composer.json"
    if composer.is_file():
        try:
            data = json.loads(_read_head(composer, 8000) or "{}")
            deps = ", ".join(sorted(data.get("require", {}))[:15])
            pieces.append(
                f"--- composer.json ---\nnombre: {data.get('name', '?')}\n"
                f"descripción: {data.get('description', '?')}\ndependencias: {deps}"
            )
        except (json.JSONDecodeError, AttributeError):
            pass

    package = path / "package.json"
    if package.is_file():
        try:
            data = json.loads(_read_head(package, 8000) or "{}")
            deps = ", ".join(sorted(data.get("dependencies", {}))[:15])
            pieces.append(
                f"--- package.json ---\nnombre: {data.get('name', '?')}\n"
                f"dependencias: {deps}"
            )
        except (json.JSONDecodeError, AttributeError):
            pass

    scripts = sorted(p.name for p in path.glob("*.py"))[:10]
    scripts += sorted(p.name for p in path.glob("*.sh"))[:10]
    if scripts:
        pieces.append("Scripts: " + ", ".join(scripts))

    material = "\n\n".join(pieces)
    if len(material) < 80:
        return f"{path.name} existe pero no encontré nada que lo describa."

    try:
        summary = brain.ask(
            "Resume de qué se trata este proyecto en tres o cuatro frases cortas. "
            "Di qué stack usa y para qué sirve. Si no hay información suficiente, "
            f"dilo sin inventar.\n\n{material}"
        )
    except brain.BrainUnavailable as exc:
        print(material[:1200])
        return f"Te muestro lo que encontré; el modelo no respondió. {exc}"
    return summary


def do_phishing() -> str:
    text = clipboard()
    if len(text) < 40:
        return "El portapapeles está vacío o es muy corto. Copia el correo completo primero."
    verdict = brain.ask(text[:12000], system=config.PHISHING_PROMPT)
    print(verdict)
    return (verdict.splitlines()[0] if verdict else "") or "Análisis listo, revísalo en pantalla."


def do_summarize_clipboard() -> str:
    text = clipboard()
    if len(text) < 40:
        return "El portapapeles está vacío o es muy corto."
    return brain.ask(f"Resume esto en tres frases cortas:\n\n{text[:12000]}")


def do_help() -> str:
    print(__doc__)
    print("Patrones reconocidos de forma instantánea:\n")
    for _pattern, _handler, description in ROUTES:
        print(f"  · {description}")
    print("\nCualquier otra frase pasa por el clasificador, que elige entre:")
    print("  " + ", ".join(sorted(SKILLS)))
    print("\nSi no corresponde a ninguna, se responde como conversación.")
    print("Comandos del intérprete: :salir  :voz  :estado  :ayuda\n")
    return "Esa es la lista."


# ===========================================================================
# LISTA BLANCA — lo único que el clasificador puede invocar
# ===========================================================================

SKILLS = {
    "time": do_time,
    "date": do_date,
    "greet": do_greet,
    "open_app": do_open_app,
    "volume": do_volume,
    "mute": do_mute,
    "lock": do_lock,
    "list_projects": do_list_projects,
    "open_project": do_open_project,
    "git_status": do_git_status,
    "describe_project": do_describe_project,
    "analyze_phishing": do_phishing,
    "summarize_clipboard": do_summarize_clipboard,
    "help": do_help,
}

SKILL_DOCS = """- time(): hora actual
- date(): fecha de hoy
- greet(): saludar
- open_app(app): abrir una aplicación de macOS
- volume(level): fijar volumen 0-100; volume(direction="subir"|"bajar") para ajustar
- mute(): silenciar
- lock(): bloquear la pantalla
- list_projects(category, read_names): listar proyectos. category limita a una
  categoría; read_names=true los lee en voz alta uno por uno en vez de contarlos
- open_project(project): abrir un proyecto en el editor
- git_status(project): estado git de un proyecto (archivos modificados, rama)
- describe_project(project): leer README/composer.json y explicar de qué se trata
- analyze_phishing(): analizar como posible phishing el correo que está en el portapapeles
- summarize_clipboard(): resumir el contenido del portapapeles
- help(): mostrar lo que Jarvis sabe hacer"""


# ===========================================================================
# CAPA 1 — patrones instantáneos
# ===========================================================================

ROUTES: list[tuple[str, object, str]] = [
    (r"^(?:hola|buenas|buenos\s+d[ií]as|buenas\s+tardes|buenas\s+noches)$",
     lambda m: do_greet(), "hola"),

    (r"^(?:qu[eé]\s+)?hora(?:\s+es)?$",
     lambda m: do_time(), "qué hora es"),

    (r"^(?:qu[eé]\s+)?(?:d[ií]a|fecha)(?:\s+es)?(?:\s+hoy)?$",
     lambda m: do_date(), "qué día es hoy"),

    (r"^(?P<direction>sube|subir|baja|bajar)\s+(?:el\s+)?volumen$",
     lambda m: do_volume(direction=m.group("direction")), "sube/baja el volumen"),

    (r"^(?:pon|poner|sube|baja|ajusta)\s+(?:el\s+)?volumen\s+(?:a|en)\s+(?P<level>\d+)$",
     lambda m: do_volume(level=m.group("level")), "pon el volumen a N"),

    (r"^(?:silencio|silencia|mutea?)$",
     lambda m: do_mute(), "silencio"),

    (r"^bloquea(?:r)?\s+(?:la\s+)?pantalla$",
     lambda m: do_lock(), "bloquea la pantalla"),

    (r"^(?:qu[eé]\s+)?proyectos(?:\s+tengo)?$",
     lambda m: do_list_projects(), "qué proyectos tengo"),

    (r"^(?:lee|l[eé]eme|dime|n[oó]mbrame)\s+(?:el\s+)?(?:listado|los\s+nombres)?"
     r"\s*(?:de\s+)?(?:los\s+)?proyectos(?:\s+que\s+tengo)?$",
     lambda m: do_list_projects(read_names=True), "léeme el listado de proyectos"),

    (r"^(?:lee|l[eé]eme|dime|n[oó]mbrame)\s+(?:los\s+)?(?:proyectos\s+)?"
     r"de\s+(?P<category>[\w.\- ]+)$",
     lambda m: do_list_projects(category=m.group("category"), read_names=True),
     "léeme los de <categoría>"),

    (r"^(?:abre|abrir)\s+(?:el\s+)?proyecto\s+(?P<project>.+)$",
     lambda m: do_open_project(m.group("project")), "abre el proyecto <nombre>"),

    (r"^estado\s+(?:de\s+)?(?P<project>[\w.\- ]+)$",
     lambda m: do_git_status(m.group("project")), "estado de <proyecto>"),

    (r"^(?:abre|abrir|lanza)\s+(?P<app>.+)$",
     lambda m: do_open_app(m.group("app")), "abre <app>"),

    (r"^(?:analiza|revisa)\s+(?:este\s+|el\s+)?(?:correo|mail|phishing)\b.*$",
     lambda m: do_phishing(), "analiza el correo (del portapapeles)"),

    (r"^resume\s+(?:esto|el\s+portapapeles|lo\s+copiado)$",
     lambda m: do_summarize_clipboard(), "resume el portapapeles"),

    (r"^(?:ayuda|qu[eé]\s+puedes\s+hacer|comandos)$",
     lambda m: do_help(), "ayuda"),
]

_COMPILED = [(re.compile(p), h, d) for p, h, d in ROUTES]


# ===========================================================================
# CAPA 2 — clasificador de intención
# ===========================================================================

CLASSIFIER_PROMPT = """Eres un clasificador de intenciones. Decides si la frase
del usuario corresponde a una de estas habilidades, y con qué argumentos.

HABILIDADES:
{skills}

PROYECTOS QUE EXISTEN EN EL DISCO (usa el nombre exacto de esta lista):
{projects}

Responde ÚNICAMENTE con un objeto JSON, sin markdown, sin explicación:
{{"skill": "<nombre>", "args": {{...}}}}

Si la frase no corresponde a ninguna habilidad (es una pregunta de
conocimiento, una petición de código, una conversación), responde:
{{"skill": "none", "args": {{}}}}

EJEMPLOS:
"quiero que me indiques el estado del proyecto sma" -> {{"skill": "git_status", "args": {{"project": "proyecto-sma"}}}}
"analiza el proyecto-sma y dime de qué se trata" -> {{"skill": "describe_project", "args": {{"project": "proyecto-sma"}}}}
"de qué va energyadmin" -> {{"skill": "describe_project", "args": {{"project": "energyadmin-v2"}}}}
"ábreme living factory en el editor" -> {{"skill": "open_project", "args": {{"project": "LivingFactory"}}}}
"ponme el volumen en 40" -> {{"skill": "volume", "args": {{"level": 40}}}}
"necesito ver qué proyectos hay" -> {{"skill": "list_projects", "args": {{}}}}
"leeme el listado de proyectos que tengo" -> {{"skill": "list_projects", "args": {{"read_names": true}}}}
"nombrame los proyectos de laravel" -> {{"skill": "list_projects", "args": {{"category": "Laravel", "read_names": true}}}}
"que hay en servipag" -> {{"skill": "list_projects", "args": {{"category": "Servipag", "read_names": true}}}}
"te pedi el listado, no cuantos son" -> {{"skill": "list_projects", "args": {{"read_names": true}}}}
"no era eso lo que te pedi" -> {{"skill": "none", "args": {{}}}}
"eso esta mal" -> {{"skill": "none", "args": {{}}}}
"qué es un ataque de padding oracle" -> {{"skill": "none", "args": {{}}}}
"escríbeme un componente Livewire" -> {{"skill": "none", "args": {{}}}}
"""

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def classify(raw: str) -> dict | None:
    """Pregunta al modelo qué habilidad corresponde. Devuelve None si ninguna."""
    names = project_names()
    prompt = CLASSIFIER_PROMPT.format(
        skills=SKILL_DOCS,
        projects=", ".join(names) if names else "(ninguno)",
    )
    try:
        reply = brain.ask(raw, system=prompt)
    except brain.BrainUnavailable:
        return None

    match = _JSON_BLOCK.search(reply)
    if not match:
        return None
    try:
        plan = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(plan, dict):
        return None

    name = plan.get("skill")
    if name in (None, "none", "None"):
        return None
    if name not in SKILLS:          # lista blanca estricta
        return None
    args = plan.get("args")
    if not isinstance(args, dict):
        args = {}
    return {"skill": name, "args": args}


# ===========================================================================
# Enrutador
# ===========================================================================

def dispatch(raw: str, verbose: bool = False) -> str:
    text = normalize(raw)

    # Capa 1: patrones. Instantáneo.
    for pattern, handler, _description in _COMPILED:
        match = pattern.match(text)
        if match:
            return handler(match)

    # Capa 2: el modelo elige una habilidad de la lista blanca.
    plan = classify(raw)
    if plan:
        function = SKILLS[plan["skill"]]
        if verbose:
            print(f"  [clasificador → {plan['skill']}({plan['args']})]")
        try:
            return function(**plan["args"])
        except TypeError:
            # El modelo inventó un parámetro. Se descarta y cae a conversación.
            if verbose:
                print("  [argumentos inválidos, sigo a conversación]")

    # Capa 3: conversación.
    try:
        return brain.ask(raw)
    except brain.BrainUnavailable as exc:
        return f"El cerebro no responde. {exc}"


# ===========================================================================
# Intérprete interactivo
# ===========================================================================

BANNER = """
  ┌─ JARVIS ──────────────────────────────────────────┐
  │  etapa 2 · voz ⇄ voz · 3 capas                    │
  │  :escuchar  :ayuda  :voz  :estado  :debug  :salir │
  └───────────────────────────────────────────────────┘
"""


def voice_mode(verbose: bool = False) -> None:
    """Modo manos libres: escucha el micrófono esperando la palabra clave."""
    global _GUARD

    binary = pathlib.Path(config.EARS_BINARY)
    if not binary.is_file():
        print(f"  No existe {binary}. Compílalo con:")
        print("    swiftc -O -parse-as-library jarvis-ears.swift -o jarvis-ears")
        return

    guard = ears.EchoGuard(margin=config.ECHO_MARGIN)
    _GUARD = guard
    globals()["_VOICE_MODE"] = True

    def on_command(command: str) -> None:
        if not command:
            respond("¿Sí?")
            return
        print(f"\n  🎤 {command}")
        respond(dispatch(command, verbose=verbose))

    print("\n  Escuchando. Di «Jarvis» y luego tu orden. Ctrl-C para volver.\n")
    respond("Te escucho.")
    try:
        ears.listen(
            ears.spoken_lines(config.EARS_BINARY, config.EARS_LOCALE),
            on_command=on_command,
            guard=guard,
            arm_window=config.WAKE_ARM_WINDOW,
            log=(lambda m: print(f"    · {m}")) if verbose else (lambda _m: None),
        )
    except KeyboardInterrupt:
        print("\n  Modo voz cerrado.")
    finally:
        _GUARD = None
        globals()["_VOICE_MODE"] = False

_EXIT_WORDS = {
    ":salir", ":q", ":quit", ":exit", "salir", "quit", "exit",
    "chao", "chau", "adiós", "adios", "hasta luego", "bye",
}


def repl() -> None:
    print(BANNER)
    verbose = False

    if config.BRAIN_BACKEND == "server" and not brain.is_awake():
        print("  ⚠  El servidor del modelo no responde. Los patrones de la capa 1")
        print("     funcionan igual, pero el clasificador y la conversación no.")
        print(f"     mlx_lm.server --model {config.BRAIN_MODEL} --port 8080\n")

    while True:
        try:
            raw = input("tú › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not raw:
            continue
        if normalize(raw) in _EXIT_WORDS or raw in _EXIT_WORDS:
            break
        if raw == ":voz":
            config.VOICE_ENABLED = not config.VOICE_ENABLED
            print(f"  voz {'activada' if config.VOICE_ENABLED else 'desactivada'}")
            continue
        if raw == ":debug":
            verbose = not verbose
            print(f"  traza del enrutador {'activada' if verbose else 'desactivada'}")
            continue
        if raw == ":estado":
            awake = "arriba" if brain.is_awake() else "abajo"
            print(f"  backend={config.BRAIN_BACKEND}  modelo={config.BRAIN_MODEL}")
            print(f"  servidor={awake}  proyectos={len(project_names())}  voz={config.VOICE_NAME}")
            continue
        if raw in (":escuchar", ":oir", ":oír", ":voice"):
            voice_mode(verbose=verbose)
            continue
        if raw == ":ayuda":
            do_help()
            continue

        try:
            respond(dispatch(raw, verbose=verbose))
        except Exception as exc:  # noqa: BLE001 - el REPL no debe morir
            respond(f"Algo falló: {type(exc).__name__}: {exc}", speak=False)

    print("Hasta luego.")


def main() -> None:
    if len(sys.argv) > 1:
        respond(dispatch(" ".join(sys.argv[1:])))
        if _SPEAKING:
            _SPEAKING.wait()
        return
    repl()


if __name__ == "__main__":
    main()

"""Configuración de Jarvis.

Este es el único archivo que necesitas editar para ajustar el comportamiento.
Nada aquí ejecuta código: son solo valores.
"""

from pathlib import Path

# ---------------------------------------------------------------------------
# CEREBRO (el modelo de lenguaje)
# ---------------------------------------------------------------------------
# "server" -> habla con mlx_lm.server por HTTP. El modelo queda cargado en RAM,
#             así que responde en ~1 s. Es el modo recomendado.
# "cli"    -> invoca el comando `llm` en cada consulta. No necesita servidor,
#             pero recarga el modelo cada vez (10-30 s). Útil como respaldo.
BRAIN_BACKEND = "server"

BRAIN_ENDPOINT = "http://127.0.0.1:8080/v1/chat/completions"
BRAIN_MODEL = "mlx-community/Qwen3-14B-4bit"
BRAIN_TIMEOUT = 180
BRAIN_MAX_TOKENS = 700
BRAIN_TEMPERATURE = 0.6

# ---------------------------------------------------------------------------
# VOZ DE SALIDA (comando `say`, nativo de macOS, sin instalación)
# ---------------------------------------------------------------------------
VOICE_ENABLED = True
VOICE_NAME = "Mónica"       # revisa las disponibles con: say -v '?' | grep es_
VOICE_RATE = 190            # palabras por minuto
VOICE_MAX_CHARS = 700       # no leer en voz alta respuestas interminables

# ---------------------------------------------------------------------------
# RUTAS
# ---------------------------------------------------------------------------
# Carpeta raíz que contiene tus proyectos. Jarvis busca hasta dos niveles
# adentro, así que esta estructura funciona sin configurar nada más:
#
#   Proyectos/
#   ├── IA/        → proyecto-a, proyecto-b
#   └── Laravel/   → energy-admin, otro-sitio
PROJECTS_BASE = Path.home() / "Desktop" / "Proyectos"

# App con la que se abren los proyectos ("abre el proyecto X").
PROJECT_EDITOR = "Visual Studio Code"

# ---------------------------------------------------------------------------
# OÍDO (etapa 2)
# ---------------------------------------------------------------------------
# Binario Swift que transcribe el micrófono. Compílalo con:
#   swiftc -O -parse-as-library jarvis-ears.swift -o jarvis-ears
EARS_BINARY = "./jarvis-ears"

# Locale del reconocedor. es_CL está soportado e instalado en este equipo.
EARS_LOCALE = "es_CL"

# Segundos que Jarvis sigue escuchando tras oír su nombre sin una orden.
WAKE_ARM_WINDOW = 6.0

# Margen tras dejar de hablar antes de volver a aceptar audio. Sube esto si
# Jarvis se responde a sí mismo; bájalo si se siente lento para reaccionar.
ECHO_MARGIN = 0.8

# ---------------------------------------------------------------------------
# APLICACIONES
# ---------------------------------------------------------------------------
# Alias hablado -> nombre real de la app. Agrega los tuyos.
APPS = {
    "navegador": "Safari",
    "safari": "Safari",
    "chrome": "Google Chrome",
    "terminal": "Terminal",
    "iterm": "iTerm",
    "codigo": "Visual Studio Code",
    "código": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "editor": "Visual Studio Code",
    "notas": "Notes",
    "musica": "Music",
    "música": "Music",
    "correo": "Mail",
    "mail": "Mail",
    "finder": "Finder",
    "calendario": "Calendar",
    "spotify": "Spotify",
    "docker": "Docker",
}

# ---------------------------------------------------------------------------
# PERSONALIDAD
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """Eres Jarvis, el asistente local de Santifero: desarrollador
fullstack senior (Laravel, Livewire, Flux UI, Alpine, Ionic) y especialista en
ciberseguridad.

Reglas de respuesta:
- Español. Directo y conciso. Sin saludos, sin cortesías, sin preámbulos.
- Tus respuestas se leen en voz alta: frases cortas, sin markdown, sin listas
  con viñetas, sin bloques de código salvo que te lo pidan explícitamente.
- Si te piden código, entrega solo el bloque relevante.
- Si no sabes algo o no estás seguro, dilo. No inventes datos ni versiones.
- Nunca pidas contraseñas, claves API ni secretos.
"""

# Prompt especializado para triaje de correos sospechosos.
PHISHING_PROMPT = """Eres un analista SOC. Analiza el correo que te entregan y
responde en este orden, en frases cortas y sin markdown:

1. Veredicto: legítimo, sospechoso o malicioso.
2. Nivel de confianza: alto, medio o bajo.
3. Los tres indicadores más relevantes que sustentan el veredicto.
4. Acción recomendada.

No visites URLs. No ejecutes nada. Solo analiza el texto que recibes.
Si el texto no parece un correo, dilo y detente.
"""

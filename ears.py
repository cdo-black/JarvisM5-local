"""ears.py — el oído de Jarvis: palabra clave y supresión de eco.

Lee las transcripciones que el binario Swift escribe en stdout, una por línea,
detecta la palabra clave y extrae la orden.

EL PROBLEMA DEL ECO
-------------------
Con el micrófono siempre abierto, cuando Jarvis responde en voz alta el
micrófono capta su propia voz y la transcribe. Sin defensa, el asistente se
oye a sí mismo, se dispara solo y entra en bucle. Aquí hay dos barreras:

  1. Mientras el proceso `say` esté vivo, y durante un margen posterior, se
     descarta todo lo que llegue. El margen cubre la latencia del pipeline
     de audio, que entrega texto después de que el altavoz calló.
  2. Lo que Jarvis acaba de decir se guarda y las transcripciones muy
     parecidas se descartan, por si la primera barrera no alcanzó.
"""

from __future__ import annotations

import difflib
import re
import subprocess
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = text.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


# El reconocedor no escribe "Jarvis" de una sola manera. Observado en es_CL:
# a veces "Jarvis", a veces solo "Jar". Estas son las formas que aceptamos.
WAKE_WORDS = (
    "jarvis", "jarbis", "jarvi", "jarv", "jar",
    "yarvis", "yarbis", "yarvi", "yarvis",
    "charvis", "charbis", "jervis", "harvis",
)
_WAKE = re.compile(r"\b(?:" + "|".join(sorted(WAKE_WORDS, key=len, reverse=True)) + r")\b")

# Las formas cortas ("jar", "jarv") pueden salir de puro ruido ambiente, que
# el reconocedor transcribe sin parar. Por eso se exige posición: una forma
# larga tolera un "oye" delante; una corta tiene que abrir la frase.
WAKE_SHORT_MAX_WORDS = 1   # "jar dame..." sí; "compré un jar..." no
WAKE_LONG_MAX_WORDS = 2    # "oye jarvis..." sí; "...y me fui, jarvis" no
WAKE_SHORT_LENGTH = 5      # formas de menos de 5 letras son "cortas"

# Si lo único que precede a la palabra clave son vocativos, es una invocación
# por mucho que la forma sea corta: "oye jar" vale, "compré un jar" no.
WAKE_VOCATIVES = frozenset({"oye", "oiga", "ey", "hey", "ei", "hola", "disculpa", "che"})


class EchoGuard:
    """Decide si hay que ignorar lo que entra por el micrófono."""

    def __init__(self, margin: float = 0.8, memory: int = 4,
                 similarity: float = 0.72) -> None:
        self.margin = margin
        self.similarity = similarity
        self._memory_size = memory
        self._said: list[str] = []
        self._muted_until = 0.0
        self._process: subprocess.Popen | None = None

    def note_speech(self, text: str, process: subprocess.Popen | None = None) -> None:
        """Registra que Jarvis acaba de decir algo."""
        folded = _fold(text)
        if folded:
            self._said.append(folded)
            del self._said[: -self._memory_size]
        self._process = process
        self._muted_until = time.monotonic() + self.margin

    def speaking(self) -> bool:
        """True mientras el altavoz suena o estamos en el margen posterior."""
        if self._process is not None:
            if self._process.poll() is None:
                self._muted_until = time.monotonic() + self.margin
                return True
            self._process = None
        return time.monotonic() < self._muted_until

    def should_ignore(self, heard: str) -> str | None:
        """Devuelve el motivo para descartar lo escuchado, o None si se acepta.

        Mientras Jarvis habla no se silencia todo: eso impediría interrumpirlo.
        Se descarta su propia voz, y de lo demás solo se acepta aquello que
        lleve la palabra clave, para no capturar fragmentos sueltos de la
        conversación de la sala.
        """
        if self.is_own_voice(heard):
            return "es su propia voz"
        if self.speaking() and not _WAKE.search(_fold(heard)):
            return "Jarvis habla y esto no lo invoca"
        return None

    def is_own_voice(self, heard: str) -> bool:
        """True si lo escuchado se parece demasiado a algo que Jarvis dijo."""
        folded = _fold(heard)
        if len(folded) < 6:
            return False
        for said in self._said:
            if folded in said or said in folded:
                return True
            if difflib.SequenceMatcher(None, folded, said).ratio() >= self.similarity:
                return True
        return False


def extract_command(line: str) -> str | None:
    """Devuelve la orden que sigue a la palabra clave.

    "jarvis que hora es"      -> "que hora es"
    "oye jarvis"              -> ""     (invocado sin orden: hay que esperar)
    "jar dame el estado"      -> "dame el estado"
    "pon musica"              -> None   (no viene dirigido a Jarvis)
    "...veinte palabras... jar" -> None (la clave llegó demasiado tarde)
    """
    folded = _fold(line)
    match = _WAKE.search(folded)
    if not match:
        return None
    # La palabra clave debe venir al principio. Cuánto se tolera depende de su
    # longitud: las formas cortas son más propensas a salir del ruido.
    before = folded[: match.start()].split()
    if not set(before) <= WAKE_VOCATIVES:
        limit = (WAKE_SHORT_MAX_WORDS if len(match.group(0)) < WAKE_SHORT_LENGTH
                 else WAKE_LONG_MAX_WORDS)
        if len(before) >= limit:
            return None
    return folded[match.end():].strip(" ,.")


def spoken_lines(binary: str, locale: str = "es-ES") -> Iterator[str]:
    """Lanza el binario Swift y entrega sus transcripciones línea por línea."""
    process = subprocess.Popen(
        [binary, "--locale", locale],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    try:
        assert process.stdout is not None
        for line in process.stdout:
            line = line.strip()
            if line:
                yield line
    finally:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()


def listen(
    lines: Iterable[str],
    on_command: Callable[[str], None],
    guard: EchoGuard,
    arm_window: float = 6.0,
    now: Callable[[], float] = time.monotonic,
    log: Callable[[str], None] = lambda _m: None,
) -> None:
    """Bucle principal del oído.

    `lines` es cualquier iterable de transcripciones, lo que permite probar
    esto sin micrófono. `on_command` recibe la orden ya limpia.
    """
    armed_until = 0.0

    for line in lines:
        reason = guard.should_ignore(line)
        if reason:
            log(f"descartado ({reason}): {line!r}")
            continue

        command = extract_command(line)

        if command is None:
            # No lleva la palabra clave. Solo cuenta si acabamos de ser llamados.
            if now() < armed_until:
                armed_until = 0.0
                log(f"orden tras invocación: {line!r}")
                on_command(_fold(line))
            else:
                log(f"ignorado (sin palabra clave): {line!r}")
            continue

        if command:
            armed_until = 0.0
            log(f"palabra clave + orden: {command!r}")
            on_command(command)
        else:
            armed_until = now() + arm_window
            log("palabra clave sola: a la escucha")
            on_command("")   # el llamador decide el acuse ("¿sí?")

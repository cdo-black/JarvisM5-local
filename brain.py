"""Cliente del modelo de lenguaje local.

Solo usa la biblioteca estándar de Python: no hay nada que instalar con pip.
"""

from __future__ import annotations

import json
import re
import subprocess
import urllib.error
import urllib.request

import config


class BrainUnavailable(RuntimeError):
    """El cerebro no está accesible (servidor caído, comando ausente, etc.)."""


def _ask_server(prompt: str, system: str) -> str:
    payload = {
        "model": config.BRAIN_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": config.BRAIN_MAX_TOKENS,
        "temperature": config.BRAIN_TEMPERATURE,
        "stream": False,
    }
    request = urllib.request.Request(
        config.BRAIN_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.BRAIN_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise BrainUnavailable(f"El servidor respondió {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise BrainUnavailable(
            f"No hay respuesta en {config.BRAIN_ENDPOINT}. "
            "Levanta el servidor con: mlx_lm.server --model "
            f"{config.BRAIN_MODEL} --port 8080"
        ) from exc

    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError) as exc:
        raise BrainUnavailable(f"Respuesta inesperada del servidor: {data}") from exc


def _ask_cli(prompt: str, system: str) -> str:
    try:
        result = subprocess.run(
            ["llm", "-m", config.BRAIN_MODEL, "-s", system, prompt],
            capture_output=True,
            text=True,
            timeout=config.BRAIN_TIMEOUT,
            check=True,
        )
    except FileNotFoundError as exc:
        raise BrainUnavailable("No encontré el comando `llm` en el PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise BrainUnavailable("`llm` se pasó del tiempo límite.") from exc
    except subprocess.CalledProcessError as exc:
        raise BrainUnavailable(f"`llm` falló: {(exc.stderr or '').strip()[:300]}") from exc
    return result.stdout.strip()


def strip_thinking(text: str) -> str:
    """Quita los bloques <think>...</think> que emiten los modelos Qwen3.

    Sin esto, Jarvis leería en voz alta su propio razonamiento interno.
    """
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"^.*?</think>", "", text, flags=re.DOTALL)  # bloque sin apertura
    return text.strip()


def ask(prompt: str, system: str | None = None) -> str:
    """Consulta al modelo y devuelve la respuesta limpia."""
    system = system or config.SYSTEM_PROMPT
    if config.BRAIN_BACKEND == "server":
        raw = _ask_server(prompt, system)
    elif config.BRAIN_BACKEND == "cli":
        raw = _ask_cli(prompt, system)
    else:
        raise BrainUnavailable(f"BRAIN_BACKEND desconocido: {config.BRAIN_BACKEND!r}")
    return strip_thinking(raw)


def is_awake() -> bool:
    """True si el servidor responde. Para el chequeo de arranque."""
    if config.BRAIN_BACKEND != "server":
        return True
    models_url = config.BRAIN_ENDPOINT.split("/v1/")[0] + "/v1/models"
    try:
        with urllib.request.urlopen(models_url, timeout=3) as response:
            return response.status == 200
    except Exception:
        return False

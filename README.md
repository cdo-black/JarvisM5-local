# Jarvis

Asistente personal por voz, **100 % local**, para macOS con Apple Silicon.

Escucha por el micrófono, reconoce una palabra clave, ejecuta acciones sobre el
equipo y responde hablando. No hay ninguna llamada de red: ni API externas, ni
cuentas, ni costo por token. El audio no se guarda en disco en ningún momento.

```
micrófono → jarvis-ears (Swift, Neural Engine)      voz a texto
                  ↓ stdout, una frase por línea
          ears.py → filtro de eco + palabra clave
                  ↓
          enrutador de 3 capas
            1. patrones regex        0 ms, sin modelo
            2. clasificador LLM      ~1 s, elige una habilidad
            3. conversación LLM      ~1-2 s
                  ↓
          say (TTS nativo de macOS)                 texto a voz
```

El reparto de carga usa los tres motores del chip a la vez: **Neural Engine**
transcribiendo, **GPU** pensando con el modelo, **CPU** orquestando.

## Requisitos

| | |
|---|---|
| macOS | 26 o posterior (usa el framework `Speech` con `SpeechAnalyzer`) |
| Chip | Apple Silicon |
| Memoria | 16 GB mínimo; 24 GB cómodo con un modelo de 14B |
| Xcode | Command Line Tools, para compilar el oído |
| Python | 3.11 o posterior. **Sin dependencias de pip** |
| Modelo | `mlx-lm` con un modelo compatible |

Comprueba todo de una vez:

```bash
make doctor
```

Es un script de solo lectura: informa del equipo, de macOS, del modelo, de las
voces instaladas y de las rutas. No instala ni modifica nada.

## Instalación

```bash
# 1. compilar el oído
make

# 2. levantar el modelo (queda en segundo plano, log en logs/server.log)
make brain

# 3. usar
make run
```

Dentro de Jarvis, `:escuchar` entra en modo manos libres.

La primera vez que el oído abre el micrófono, macOS pide permiso para la
aplicación que lo lanzó (normalmente Terminal). Hay que concederlo una vez.

## Uso

```
tú › :escuchar
```

Luego, en voz alta:

> «Jarvis, qué hora es»
> «Jarvis, qué proyectos tengo»
> «Jar, dame el estado del proyecto SMA»
> «Oye Jarvis» → «¿Sí?» → «abre el proyecto energyadmin»

### Comandos del intérprete

| | |
|---|---|
| `:escuchar` | modo manos libres (Ctrl-C para volver) |
| `:debug` | muestra la traza del oído y del enrutador |
| `:estado` | backend, modelo, servidor, proyectos, voz |
| `:voz` | activa o desactiva la síntesis de voz |
| `:ayuda` | habilidades disponibles |
| `:salir` | cerrar |

### Habilidades

`time`, `date`, `greet`, `open_app`, `volume`, `mute`, `lock`,
`list_projects(category, read_names)`, `open_project`, `git_status`,
`describe_project`, `analyze_phishing`, `summarize_clipboard`, `help`.

Cualquier frase que no corresponda a una habilidad se responde como
conversación con el modelo.

## Configuración

Todo está en `config.py` y nada de ahí ejecuta código:

| Valor | Para qué |
|---|---|
| `BRAIN_MODEL`, `BRAIN_ENDPOINT` | qué modelo y dónde |
| `BRAIN_BACKEND` | `server` (rápido) o `cli` (sin servidor) |
| `VOICE_NAME`, `VOICE_RATE` | voz de salida (`say -v '?'` las lista) |
| `PROJECTS_BASE` | raíz de proyectos; se busca hasta dos niveles |
| `APPS` | alias hablados de aplicaciones |
| `EARS_LOCALE` | locale del reconocedor |
| `ECHO_MARGIN` | margen antirretroalimentación; súbelo si se responde a sí mismo |
| `WAKE_ARM_WINDOW` | segundos de escucha tras oír el nombre sin orden |
| `SYSTEM_PROMPT`, `PHISHING_PROMPT` | personalidad y prompt de triaje SOC |

## Modelo de seguridad

**El modelo propone, el código valida y ejecuta.**

- El clasificador solo puede nombrar claves de `SKILLS`, un diccionario fijo en
  el código. Cualquier otro nombre se descarta y la orden cae a conversación.
- Los argumentos van como `kwargs` a funciones con firma declarada. Un
  parámetro inventado produce `TypeError` y la orden cae a conversación.
- Ninguna habilidad interpola texto del modelo en un comando: todas invocan
  `subprocess` con listas de argumentos, nunca a través de shell.
- Los nombres de proyecto pasan por `find_project()`, que solo puede devolver
  directorios existentes bajo `PROJECTS_BASE`.

El modelo elige entre un conjunto cerrado de acciones predefinidas. No puede
inventar una acción nueva, ejecutar texto arbitrario ni salirse del árbol de
proyectos.

### Inyección de prompt

Un correo pegado para analizar podría intentar inducir al clasificador a
invocar otra habilidad. El daño está acotado al conjunto existente: abrir una
aplicación, cambiar el volumen, bloquear la pantalla, leer un README. Ninguna
habilidad borra, escribe ni transmite datos.

**Criterio para habilidades nuevas:** si una pudiera causar daño al invocarse
por error, debe exigir confirmación explícita y no quedar expuesta al
clasificador.

### El servidor de inferencia

`mlx_lm.server` advierte él mismo que solo implementa comprobaciones de
seguridad básicas, y **no tiene autenticación**. Debe escuchar únicamente en
`127.0.0.1`. Si otro equipo necesita consultarlo, se hace por túnel SSH, nunca
con `--host 0.0.0.0`.

## Archivos

| Archivo | Rol |
|---|---|
| `config.py` | Valores de configuración |
| `jarvis.py` | Enrutador de 3 capas, habilidades, lista blanca, intérprete |
| `brain.py` | Cliente HTTP del modelo (solo biblioteca estándar) |
| `ears.py` | Palabra clave, supresión de eco, bucle de escucha |
| `jarvis-ears.swift` | Micrófono → `SpeechAnalyzer` → stdout |
| `probe.swift` | Sonda de la API de voz (diagnóstico) |
| `doctor.sh` | Diagnóstico del entorno, solo lectura |
| `Makefile` | Atajos de construcción y arranque |

## Notas de implementación

**La palabra clave tiene catorce formas.** El reconocedor no escribe «Jarvis»
igual siempre; en `es_CL` alterna entre «Jarvis» y «Jar». Como las formas
cortas pueden salir de puro ruido ambiente, la palabra clave solo cuenta si
abre la frase: una forma larga tolera un vocativo delante («oye jarvis»), una
corta tiene que ir primera. Así «oye jar» invoca y «compré un jar de
mermelada» no.

**La supresión de eco permite interrumpir.** Con el micrófono siempre abierto
el asistente se oye a sí mismo. Mientras el altavoz suena se descarta lo que no
lleve la palabra clave, de modo que sí puedes cortarlo a media respuesta; y lo
que acaba de decir se compara por similitud contra lo que entra, por si la
primera barrera no alcanzó.

**Las habilidades distinguen voz de texto.** En modo manos libres lo que se
habla es la única salida, así que `hands_free()` cambia la respuesta: «qué
proyectos tengo» resume por categoría, «léeme el listado» lee los nombres.

#!/bin/bash
# doctor.sh — diagnóstico de Jarvis.
# SOLO LECTURA: no instala, no modifica, no borra nada. Puedes leerlo completo
# antes de ejecutarlo; son puros comandos de consulta.

bold() { printf "\n\033[1m%s\033[0m\n" "$1"; }
ok()   { printf "  \033[32m✓\033[0m %s\n" "$1"; }
bad()  { printf "  \033[31m✗\033[0m %s\n" "$1"; }
warn() { printf "  \033[33m!\033[0m %s\n" "$1"; }

bold "EQUIPO"
system_profiler SPHardwareDataType 2>/dev/null | grep -E "Model Name|Model Identifier|Chip|Total Number of Cores|Memory" | sed 's/^ */  /'
printf "  macOS: %s (%s)\n" "$(sw_vers -productVersion)" "$(sw_vers -buildVersion)"
printf "  Arquitectura: %s\n" "$(uname -m)"

bold "DISCO"
df -h / 2>/dev/null | tail -1 | awk '{printf "  Libre en /: %s de %s\n", $4, $2}'

bold "MEMORIA"
sysctl -n hw.memsize | awk '{printf "  RAM física: %.0f GB\n", $1/1073741824}'
sysctl vm.swapusage | sed 's/^/  /'

bold "PYTHON"
if command -v python3 >/dev/null; then
  ok "python3 $(python3 --version 2>&1 | cut -d' ' -f2) en $(command -v python3)"
else
  bad "python3 no está en el PATH"
fi

bold "CEREBRO (modelo de lenguaje)"
if python3 -c "import mlx_lm" 2>/dev/null; then
  ok "mlx_lm importable$(python3 -c 'import mlx_lm;print(" v"+getattr(mlx_lm,"__version__","?"))' 2>/dev/null)"
else
  bad "mlx_lm no se puede importar con este python3"
fi
if command -v mlx_lm.server >/dev/null; then
  ok "comando mlx_lm.server disponible"
elif python3 -c "import mlx_lm.server" 2>/dev/null; then
  warn "usa: python3 -m mlx_lm.server  (el ejecutable directo no está en PATH)"
else
  bad "no encuentro mlx_lm.server"
fi
if command -v llm >/dev/null; then
  ok "llm CLI $(llm --version 2>&1 | head -1)"
else
  warn "llm CLI no está (solo necesario para el backend 'cli')"
fi
if curl -s -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1; then
  ok "servidor del modelo RESPONDIENDO en :8080"
  curl -s -m 3 http://127.0.0.1:8080/v1/models | head -c 300 | sed 's/^/    /'; echo
else
  warn "servidor en :8080 no responde (normal si aún no lo levantaste)"
fi

bold "VOZ DE SALIDA"
if command -v say >/dev/null; then
  ok "comando say disponible"
  echo "  Voces en español instaladas:"
  say -v '?' 2>/dev/null | grep -i "es_" | sed 's/^/    /' || echo "    (ninguna: agrégalas en Ajustes → Accesibilidad → Contenido leído)"
else
  bad "say no disponible"
fi

bold "HERRAMIENTAS DE DESARROLLO"
for t in git cmake ffmpeg sox ddev docker colima; do
  if command -v "$t" >/dev/null; then ok "$t → $(command -v $t)"; else warn "$t no está"; fi
done
if xcode-select -p >/dev/null 2>&1; then
  ok "Xcode CLT en $(xcode-select -p)"
else
  bad "faltan las Command Line Tools (xcode-select --install)"
fi

bold "RUTAS DE JARVIS"
PROJ=$(python3 -c "import sys;sys.path.insert(0,'$(dirname "$0")');import config;print(config.PROJECTS_BASE)" 2>/dev/null)
if [ -n "$PROJ" ]; then
  if [ -d "$PROJ" ]; then
    ok "PROJECTS_BASE existe: $PROJ ($(ls -1 "$PROJ" 2>/dev/null | wc -l | tr -d ' ') entradas)"
  else
    bad "PROJECTS_BASE NO existe: $PROJ  → corrígelo en config.py"
  fi
else
  warn "no pude leer config.py"
fi

bold "RESUMEN"
echo "  Para el cerebro, en una terminal aparte:"
echo "    mlx_lm.server --model mlx-community/Qwen3-14B-4bit --port 8080"
echo "  Luego, en esta:"
echo "    python3 jarvis.py"
echo

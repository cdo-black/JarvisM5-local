# Jarvis — atajos de construcción y diagnóstico.
#
#   make            compila el oído
#   make doctor     revisa el entorno (solo lectura)
#   make brain      levanta el modelo en segundo plano
#   make stop       detiene el modelo
#   make run        abre Jarvis
#   make clean      borra binarios compilados

SWIFTC  ?= swiftc
MODEL   ?= mlx-community/Qwen3-14B-4bit
PORT    ?= 8080

.PHONY: all ears probe doctor brain stop run clean check

all: ears

## compila el oído (micrófono → SpeechAnalyzer → stdout)
ears: jarvis-ears

jarvis-ears: jarvis-ears.swift
	$(SWIFTC) -O -parse-as-library $< -o $@

## compila la sonda de la API de voz
probe: probe.swift
	$(SWIFTC) -O -parse-as-library $< -o $@

## revisa el entorno sin modificar nada
doctor:
	@bash doctor.sh

## levanta el modelo en segundo plano, con log en logs/server.log
brain:
	@mkdir -p logs
	@if curl -s -m 2 http://127.0.0.1:$(PORT)/v1/models >/dev/null 2>&1; then \
		echo "El modelo ya responde en el puerto $(PORT)."; \
	else \
		nohup mlx_lm.server --model $(MODEL) --port $(PORT) > logs/server.log 2>&1 & \
		echo "Levantando $(MODEL) en el puerto $(PORT). Log: logs/server.log"; \
	fi

## detiene el modelo
stop:
	@pkill -f "mlx_lm.server" && echo "Modelo detenido." || echo "No estaba corriendo."

## comprueba si el modelo responde
check:
	@curl -s -m 3 http://127.0.0.1:$(PORT)/v1/models \
		&& echo "" || echo "El modelo no responde en el puerto $(PORT)."

## abre Jarvis
run: jarvis-ears
	@python3 jarvis.py

clean:
	rm -rf jarvis-ears probe *.dSYM __pycache__

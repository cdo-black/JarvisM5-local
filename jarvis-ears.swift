// jarvis-ears.swift — el oído de Jarvis.
//
// Captura el micrófono, lo transcribe con SpeechAnalyzer (Neural Engine, todo
// en el dispositivo) y escribe cada frase reconocida en stdout, una por línea.
// No interpreta nada: de eso se encarga ears.py.
//
//   swiftc -O -parse-as-library jarvis-ears.swift -o jarvis-ears
//   ./jarvis-ears --locale es_CL
//
// Opciones:
//   --locale <id>   locale del reconocedor (por defecto es_CL)
//   --partial       emitir también resultados parciales, prefijados con "~ "
//   --list          listar locales y salir
//
// PRIVACIDAD: no hay ninguna llamada de red. El audio no se guarda en disco
// en ningún momento; los buffers se convierten, se analizan y se descartan.

import AVFoundation
import Foundation
import Speech

// Compara identificadores de locale tolerando es-CL / es_CL.
func sameLocale(_ a: String, _ b: String) -> Bool {
    a.replacingOccurrences(of: "-", with: "_").lowercased()
        == b.replacingOccurrences(of: "-", with: "_").lowercased()
}

func emit(_ line: String) {
    print(line)
    fflush(stdout)
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(("jarvis-ears: " + message + "\n").data(using: .utf8)!)
    exit(1)
}

@available(macOS 26.0, *)
@main
struct Ears {

    static func main() async {
        setvbuf(stdout, nil, _IOLBF, 0)      // línea a línea, sin buffer

        var localeTag = "es_CL"
        var wantPartial = false
        var justList = false

        var arguments = Array(CommandLine.arguments.dropFirst())
        while let argument = arguments.first {
            arguments.removeFirst()
            switch argument {
            case "--locale":
                guard let value = arguments.first else { fail("--locale necesita un valor") }
                localeTag = value
                arguments.removeFirst()
            case "--partial":  wantPartial = true
            case "--list":     justList = true
            default:           fail("opción desconocida: \(argument)")
            }
        }

        let supported = await SpeechTranscriber.supportedLocales
        let installed = await SpeechTranscriber.installedLocales

        if justList {
            emit("soportados: " + supported.map(\.identifier).sorted().joined(separator: " "))
            emit("instalados: " + installed.map(\.identifier).sorted().joined(separator: " "))
            return
        }

        guard let locale = supported.first(where: { sameLocale($0.identifier, localeTag) }) else {
            fail("locale \(localeTag) no soportado. Soportados: "
                 + supported.map(\.identifier).sorted().joined(separator: " "))
        }

        let isInstalled = installed.contains { sameLocale($0.identifier, locale.identifier) }
        if !isInstalled {
            FileHandle.standardError.write(
                "jarvis-ears: el modelo de \(locale.identifier) no está instalado; pidiendo descarga\n"
                    .data(using: .utf8)!)
        }

        // --- Permiso de micrófono -------------------------------------------
        let granted = await withCheckedContinuation { continuation in
            AVCaptureDevice.requestAccess(for: .audio) { ok in
                continuation.resume(returning: ok)
            }
        }
        guard granted else {
            fail("sin permiso de micrófono. Concédelo en Ajustes del Sistema → "
                 + "Privacidad y seguridad → Micrófono, para la app Terminal.")
        }

        // --- Transcriptor y analizador --------------------------------------
        let reporting: SpeechTranscriber.ReportingOption = wantPartial ? .volatileResults : .fastResults
        let transcriber = SpeechTranscriber(
            locale: locale,
            transcriptionOptions: [],
            reportingOptions: wantPartial ? [reporting] : [],
            attributeOptions: []
        )

        let analyzer = SpeechAnalyzer(modules: [transcriber])

        guard let analysisFormat = await SpeechAnalyzer.bestAvailableAudioFormat(
            compatibleWith: [transcriber]
        ) else {
            fail("no pude determinar el formato de audio para el analizador")
        }

        let (inputStream, inputContinuation) = AsyncStream<AnalyzerInput>.makeStream()

        // --- Micrófono -------------------------------------------------------
        let engine = AVAudioEngine()
        let inputNode = engine.inputNode
        let micFormat = inputNode.outputFormat(forBus: 0)

        guard let converter = AVAudioConverter(from: micFormat, to: analysisFormat) else {
            fail("no pude crear el conversor de \(micFormat) a \(analysisFormat)")
        }
        converter.primeMethod = .none

        inputNode.installTap(onBus: 0, bufferSize: 4096, format: micFormat) { buffer, _ in
            let ratio = analysisFormat.sampleRate / micFormat.sampleRate
            let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 1024
            guard let converted = AVAudioPCMBuffer(pcmFormat: analysisFormat,
                                                   frameCapacity: capacity) else { return }

            var consumed = false
            var conversionError: NSError?
            converter.convert(to: converted, error: &conversionError) { _, status in
                if consumed {
                    status.pointee = .noDataNow
                    return nil
                }
                consumed = true
                status.pointee = .haveData
                return buffer
            }
            if conversionError != nil || converted.frameLength == 0 { return }
            inputContinuation.yield(AnalyzerInput(buffer: converted))
        }

        engine.prepare()
        do {
            try engine.start()
        } catch {
            fail("no pude iniciar el micrófono: \(error.localizedDescription)")
        }

        do {
            try await analyzer.start(inputSequence: inputStream)
        } catch {
            fail("no pude iniciar el analizador: \(error.localizedDescription)")
        }

        FileHandle.standardError.write(
            "jarvis-ears: escuchando en \(locale.identifier)\n".data(using: .utf8)!)

        // --- Resultados ------------------------------------------------------
        do {
            for try await result in transcriber.results {
                let text = String(result.text.characters).trimmingCharacters(
                    in: .whitespacesAndNewlines)
                if text.isEmpty { continue }
                if result.isFinal {
                    emit(text)
                } else if wantPartial {
                    emit("~ " + text)
                }
            }
        } catch {
            fail("el analizador se detuvo: \(error.localizedDescription)")
        }

        inputContinuation.finish()
        engine.stop()
        inputNode.removeTap(onBus: 0)
    }
}

// probe.swift — sonda de la API de voz. No graba nada, no pide micrófono.
// Solo pregunta al sistema qué hay disponible.
//
//   swiftc -O probe.swift -o probe && ./probe
//
// Si no compila, el error nos dice exactamente qué ajustar antes de escribir
// el oído completo.

import Foundation
import Speech

@main
struct Probe {
    static func main() async {
        print("macOS:", ProcessInfo.processInfo.operatingSystemVersionString)

        if #available(macOS 26.0, *) {
            print("SpeechTranscriber: disponible en tiempo de compilación")

            let supported = await SpeechTranscriber.supportedLocales
            let installed = await SpeechTranscriber.installedLocales

            print("\n-- locales soportados (\(supported.count)) --")
            for locale in supported.sorted(by: { $0.identifier < $1.identifier })
            where locale.identifier.hasPrefix("es") {
                print("   ", locale.identifier)
            }

            print("\n-- locales ya instalados (\(installed.count)) --")
            for locale in installed.sorted(by: { $0.identifier < $1.identifier }) {
                print("   ", locale.identifier)
            }

            let candidates = ["es-CL", "es-419", "es-MX", "es-ES", "es"]
            print("\n-- coincidencias para español --")
            for tag in candidates {
                let wanted = Locale(identifier: tag)
                let isSupported = supported.contains { $0.identifier == wanted.identifier }
                let isInstalled = installed.contains { $0.identifier == wanted.identifier }
                print("    \(tag): soportado=\(isSupported) instalado=\(isInstalled)")
            }

            print("\n-- módulos --")
            print("    SpeechAnalyzer:", String(describing: SpeechAnalyzer.self))
            print("    SpeechTranscriber:", String(describing: SpeechTranscriber.self))
        } else {
            print("SpeechTranscriber NO disponible: este sistema es anterior a macOS 26.")
        }
    }
}

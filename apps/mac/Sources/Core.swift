// The part of the MATRIX app with no window in it: what `make start` printed, turned into progress and into a message
// that says what went wrong and what to do. Only Foundation, so Tests/ runs it without opening the app.
import Foundation

// MARK: - Progress

enum StepState: String { case waiting, running, done, failed }

struct StartProgress: Equatable {
    var docker = StepState.running
    var databases = StepState.waiting
    var server = StepState.waiting
    var web = StepState.waiting
    /// One short sentence under the steps; empty when there is nothing special to say.
    var note = ""

    var steps: [(String, StepState)] {
        [("Docker", docker), ("Bancos de dados", databases), ("API e trabalhos", server), ("Tela", web)]
    }

    static func == (a: StartProgress, b: StartProgress) -> Bool {
        a.note == b.note && a.steps.map(\.1) == b.steps.map(\.1)
    }
}

/// Reads the whole output of `make start` so far. Compose prints ` Container matrix-api-1  Healthy` when it has no
/// terminal; the number of spaces changes between its versions.
func progress(from log: String) -> StartProgress {
    var p = StartProgress()
    var containers: [String: String] = [:]
    let line = try! NSRegularExpression(
        pattern: #"Container \S*?(postgres|clickhouse|migrate|api|worker|web)-\d+\s+([A-Z][a-z]+)"#)
    for m in line.matches(in: log, range: NSRange(log.startIndex..., in: log)) {
        guard let name = Range(m.range(at: 1), in: log), let state = Range(m.range(at: 2), in: log) else { continue }
        containers[String(log[name])] = String(log[state])
    }
    func state(_ names: [String], ready: Set<String>) -> StepState {
        let seen = names.compactMap { containers[$0] }
        if seen.contains("Error") { return .failed }
        if seen.count == names.count && seen.allSatisfy(ready.contains) { return .done }
        return seen.isEmpty ? .waiting : .running
    }
    if !containers.isEmpty { p.docker = .done }
    p.databases = state(["postgres", "clickhouse"], ready: ["Healthy"])
    p.server = state(["api", "worker"], ready: ["Healthy"])
    p.web = state(["web"], ready: ["Healthy", "Started", "Running"]) == .waiting ? .waiting : .running
    if log.contains("start: MATRIX no ar") {
        p.docker = .done; p.databases = .done; p.server = .done; p.web = .done
    } else if containers.isEmpty {
        if waitsForBackup(log) {
            p.docker = .done
            p.note = backupNote
        } else if firstMatch(#"(?m)^\s*#\d+ |Building|load build definition"#, in: log) != nil {
            p.docker = .done
            p.note = "Montando o MATRIX. Isso leva alguns minutos e só acontece na primeira vez ou depois de atualizar."
        } else if log.contains("Pulling") || log.contains("Pull complete") {
            p.docker = .done
            p.note = "Baixando os bancos de dados. Só acontece na primeira vez."
        } else if let app = firstMatch(#"start: abrindo o (\S+)"#, in: log) {
            p.note = "Abrindo o \(app == "Docker" ? "Docker Desktop" : app)."
        }
    }
    return p
}

let backupNote = "Um backup está terminando. Continuo assim que ele acabar."

/// scripts/stack_lock.py says so when `make start` or `make stop` has to wait for its turn.
func waitsForBackup(_ log: String) -> Bool { log.contains("está em andamento; espero ele terminar") }

// MARK: - Problems

struct Problem: Equatable {
    enum Action: String { case retry, chooseFolder, openDocker }
    var title: String
    var body: String
    var actions: [Action] = [.retry]
}

let dockerMissing = Problem(
    title: "O Docker não está instalado",
    body: "O MATRIX roda dentro dele. Instale o Docker Desktop ou o OrbStack, abra uma vez e tente de novo.")

func folderMissing(_ path: String) -> Problem {
    Problem(title: "Não achei a pasta do MATRIX",
            body: "Ela deveria estar em \(path). Se você mudou a pasta de lugar, escolha a nova.",
            actions: [.chooseFolder, .retry])
}

let notMatrix = Problem(
    title: "Outro programa está usando o endereço do MATRIX",
    body: "O MATRIX ligou, mas quem respondeu no endereço dele foi outro programa. Feche-o (costuma ser um servidor de "
        + "desenvolvimento na porta 3000) e tente de novo.")

let stoppedAnswering = Problem(
    title: "O MATRIX parou de responder",
    body: "Ele pode ter sido desligado por fora, ou o Docker fechou. Seus dados continuam guardados.")

/// The port a failed `make start` could not take, if that was the reason.
func busyPort(in log: String) -> Int? {
    for pattern in [#"Bind for \S*?:(\d+) failed: port is already allocated"#,
                    #"exposing port TCP \S*?:(\d+) ->"#,
                    #"listen tcp\d? \S*?:(\d+): bind: address already in use"#] {
        if let port = firstMatch(pattern, in: log).flatMap({ Int($0) }) { return port }
    }
    return nil
}

/// What to tell the owner when `make start` failed. `portOwner` names the program that has the port, when known.
func diagnose(log: String, portOwner: String? = nil) -> Problem {
    if let port = busyPort(in: log) {
        let who = portOwner.map { "pelo programa \($0)" } ?? "por outro programa"
        return Problem(title: "A porta \(port) já está em uso",
                       body: "O MATRIX precisa dela, e ela está ocupada \(who). Feche esse programa e tente de novo.")
    }
    if log.contains("Unable to find application named") { return dockerMissing }
    if let seconds = firstMatch(#"start: o \S+ nao respondeu em (\d+) s"#, in: log) {
        return Problem(title: "O Docker não ficou pronto",
                       body: "Ele abriu, mas não respondeu em \(seconds) segundos. Veja se a janela dele pede alguma coisa, "
                           + "como uma atualização, e tente de novo.",
                       actions: [.retry, .openDocker])
    }
    if log.contains("no space left on device") {
        return Problem(title: "O disco do Docker está cheio",
                       body: "Libere espaço no Mac ou nas configurações do Docker e tente de novo. Não apague os volumes "
                           + "do MATRIX: é neles que ficam os seus dados.",
                       actions: [.retry, .openDocker])
    }
    if log.contains("Missing deploy/.env") {
        return Problem(title: "Falta o arquivo de configuração",
                       body: "A pasta do MATRIX não tem o arquivo deploy/.env, com as senhas dos bancos. O guia "
                           + "docs/local.md mostra como criar.",
                       actions: [.retry, .chooseFolder])
    }
    if log.contains("no developer tools were found") || log.contains("xcrun: error") {
        return Problem(title: "Faltam as ferramentas de linha de comando da Apple",
                       body: "O MATRIX usa o comando make para ligar. Instale com xcode-select --install, no Terminal, e "
                           + "tente de novo.")
    }
    if firstMatch(#"(no such host|TLS handshake timeout|failed to resolve source metadata|network is unreachable)"#,
                  in: log) != nil {
        return Problem(title: "Não consegui baixar o que falta",
                       body: "Na primeira vez o MATRIX precisa de internet. Confira a conexão e tente de novo.")
    }
    let names = ["postgres": "O banco de dados", "clickhouse": "O banco dos traces", "api": "A API",
                 "worker": "O serviço de trabalhos", "web": "A tela", "migrate": "A preparação do banco"]
    if let service = firstMatch(#"container \S*?(postgres|clickhouse|api|worker|web)-\d+ (?:is unhealthy|exited)"#, in: log)
        ?? firstMatch(#"service "(migrate)" didn't complete successfully"#, in: log)
        ?? firstMatch(#"Container \S*?(postgres|clickhouse|migrate|api|worker|web)-\d+\s+Error"#, in: log) {
        return Problem(title: service == "migrate" ? "A preparação do banco falhou" : "\(names[service]!) não ligou",
                       body: "O resto pode ter ligado. Tente de novo; se repetir, os detalhes abaixo dizem o motivo.")
    }
    if log.contains("start: a web nao respondeu") {
        return Problem(title: "A tela não respondeu",
                       body: "Os serviços ligaram, mas a tela demorou demais. Tente de novo.")
    }
    if log.contains("Cannot connect to the Docker daemon") || log.contains("failed to connect to the docker API") {
        return Problem(title: "O Docker fechou no meio do caminho",
                       body: "Abra o Docker e tente de novo.", actions: [.retry, .openDocker])
    }
    return Problem(title: "O MATRIX não ligou", body: "Tente de novo; se repetir, os detalhes abaixo dizem o motivo.")
}

// MARK: - Small readers

/// The value of one variable of deploy/.env, the way the Makefile reads it: the last line that sets it wins.
func envValue(_ name: String, in text: String) -> String? {
    let prefix = name + "="
    let values = text.split(whereSeparator: \.isNewline)
        .map { $0.trimmingCharacters(in: .whitespaces) }
        .filter { $0.hasPrefix(prefix) }
        .map { $0.dropFirst(prefix.count).trimmingCharacters(in: CharacterSet(charactersIn: "\"' ")) }
    return values.last.flatMap { $0.isEmpty ? nil : $0 }
}

/// Running jobs, from `make -s jobs-running`; nil when it could not be read.
func runningJobs(from output: String) -> Int? {
    firstMatch(#"(?m)^running=(\d+)$"#, in: output).flatMap { Int($0) }
}

/// Every page of the web has MATRIX in the title: "MATRIX", "Sign in · MATRIX".
func isMatrixPage(_ html: String) -> Bool { firstMatch(#"<title>[^<]*MATRIX[^<]*</title>"#, in: html) != nil }

func sameOrigin(_ a: URL, _ b: URL) -> Bool {
    func port(_ u: URL) -> Int { u.port ?? (u.scheme == "https" ? 443 : 80) }
    return a.scheme == b.scheme && a.host?.lowercased() == b.host?.lowercased() && port(a) == port(b)
}

/// The same for the origin of a page as WebKit gives it: port 0 is the scheme's own.
func sameOrigin(_ scheme: String, _ host: String, _ port: Int, _ b: URL) -> Bool {
    var parts = URLComponents()
    parts.scheme = scheme
    parts.host = host
    if port != 0 { parts.port = port }
    return parts.url.map { !host.isEmpty && sameOrigin($0, b) } ?? false
}

// MARK: - Touch ID (server/src/matrix_server/device_keys.py has the same two texts)

func touchRegisterMessage(publicKey: String) -> String { "matrix-touch-id-register-v1\n\(publicKey)" }
func touchLoginMessage(keyId: String, challenge: String) -> String { "matrix-touch-id-login-v1\n\(keyId)\n\(challenge)" }

func isKeyId(_ text: String) -> Bool { firstMatch(#"^[A-Za-z0-9_-]{1,32}\z"#, in: text) != nil }
func isChallenge(_ text: String) -> Bool { firstMatch(#"^[A-Za-z0-9_-]{16,200}\z"#, in: text) != nil }

/// The names in apps/web/src/lib/session-cookie.ts, with and without Secure cookies.
func isSessionCookie(_ name: String) -> Bool { name == "matrix_session" || name == "__Host-matrix_session" }

/// The person, the app or the system closed the prompt. The Secure Enclave wraps the reason in errors of its own.
func wasCancelled(_ error: Error) -> Bool {
    var next: NSError? = error as NSError
    while let e = next {
        // LAError: userCancel -2, userFallback -3, systemCancel -4, appCancel -9. TKError: canceledByUser -4.
        if e.domain == "com.apple.LocalAuthentication" && [-2, -3, -4, -9].contains(e.code) { return true }
        if e.domain == "CryptoTokenKit" && e.code == -4 { return true }
        next = e.userInfo[NSUnderlyingErrorKey] as? NSError
    }
    return false
}

/// Domains and codes only: enough to find the reason, and nothing private.
func describe(_ error: Error) -> String {
    var parts: [String] = []
    var next: NSError? = error as NSError
    while let e = next {
        parts.append("\(e.domain)=\(e.code)")
        next = e.userInfo[NSUnderlyingErrorKey] as? NSError
    }
    return parts.joined(separator: " < ")
}

/// Finder gives an app only the system folders in PATH; docker, ollama and python live in these.
func toolPath(home: String) -> String {
    ["/opt/homebrew/bin", "/usr/local/bin", "\(home)/.docker/bin", "\(home)/.orbstack/bin",
     "/Applications/Docker.app/Contents/Resources/bin", "/Applications/Ollama.app/Contents/Resources",
     "/usr/bin", "/bin", "/usr/sbin", "/sbin"].joined(separator: ":")
}

func lastLines(_ text: String, _ count: Int) -> String {
    text.split(whereSeparator: \.isNewline).suffix(count).joined(separator: "\n")
}

/// First capture group of the first match, or the whole match when the pattern has no group.
func firstMatch(_ pattern: String, in text: String) -> String? {
    guard let re = try? NSRegularExpression(pattern: pattern),
          let m = re.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
          let r = Range(m.range(at: m.numberOfRanges > 1 ? 1 : 0), in: text) else { return nil }
    return String(text[r])
}

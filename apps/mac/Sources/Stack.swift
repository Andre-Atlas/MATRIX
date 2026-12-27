// Turns MATRIX on and off through the Makefile of the repository (`make start`, `make stop`, `make llm-up`), so the app
// has no copy of what those do.
import AppKit

final class Stack {
    static let folderKey = "repositoryFolder"
    let environment: [String: String]
    private let home = FileManager.default.homeDirectoryForCurrentUser.path
    private let logs: URL
    private var current: Command?
    private var background: Command?

    init() {
        var env = ProcessInfo.processInfo.environment.filter { ["HOME", "USER", "LOGNAME", "TMPDIR", "SSH_AUTH_SOCK"].contains($0.key) }
        env["PATH"] = toolPath(home: home)
        env["LANG"] = "en_US.UTF-8"
        environment = env
        logs = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0].appendingPathComponent("Logs/MATRIX")
    }

    /// Where the repository is: chosen by the owner, or the folder the app was built from.
    var folder: String {
        get {
            UserDefaults.standard.string(forKey: Self.folderKey)
                ?? Bundle.main.object(forInfoDictionaryKey: "MatrixRepository") as? String ?? "\(home)/MATRIX"
        }
        set { UserDefaults.standard.set(newValue, forKey: Self.folderKey) }
    }

    var startLog: URL { logs.appendingPathComponent("start.log") }

    var webURL: URL {
        let env = (try? String(contentsOfFile: folder + "/deploy/.env", encoding: .utf8)) ?? ""
        return envValue("MATRIX_WEB_ORIGIN", in: env).flatMap(URL.init(string:)) ?? URL(string: "http://localhost:3000")!
    }

    func start(rebuild: Bool, onOutput: @escaping (String) -> Void, completion: @escaping (Problem?, String) -> Void) {
        guard FileManager.default.fileExists(atPath: folder + "/deploy/compose.yaml") else {
            return completion(folderMissing(folder), "")
        }
        let hasDocker = environment["PATH"]!.split(separator: ":")
            .contains { FileManager.default.isExecutableFile(atPath: "\($0)/docker") }
        guard hasDocker else { return completion(dockerMissing, "") }

        let command = Command(logFile: startLog)
        current = command
        command.start(make(["start"] + (rebuild ? ["BUILD=1"] : [])), environment: environment, onOutput: onOutput) { code, log in
            self.current = nil
            if code == 0 { return completion(nil, log) }
            DispatchQueue.global().async {
                let owner = busyPort(in: log).flatMap(self.portOwner)
                let problem = diagnose(log: log, portOwner: owner)
                DispatchQueue.main.async { completion(problem, log) }
            }
        }
    }

    func cancelStart() { current?.cancel() }

    /// The local models. MATRIX works without them, so a failure here is only reported.
    func startModels(completion: @escaping (Bool) -> Void) {
        let command = Command(logFile: logs.appendingPathComponent("models.log"))
        background = command
        command.start(make(["llm-up"]), environment: environment) { code, _ in completion(code == 0) }
    }

    func runningJobs(completion: @escaping (Int) -> Void) {
        let command = Command(logFile: logs.appendingPathComponent("jobs.log"))
        background = command
        command.start(make(["-s", "jobs-running"]), environment: environment) { _, output in
            completion(MATRIX.runningJobs(from: output) ?? 0)
        }
        // Closing must not hang on a Docker that does not answer.
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { command.cancel() }
    }

    func stop(onOutput: @escaping (String) -> Void, completion: @escaping (Bool, String) -> Void) {
        // Without the folder the app never turned anything on; with Docker closed there is nothing running.
        guard FileManager.default.fileExists(atPath: folder + "/deploy/.env") else { return completion(true, "") }
        DispatchQueue.global().async {
            let awake = capture(["docker", "info", "--format", "{{.ServerVersion}}"], environment: self.environment) != nil
            DispatchQueue.main.async {
                guard awake else { return completion(true, "") }
                let command = Command(logFile: self.logs.appendingPathComponent("stop.log"))
                self.current = command
                command.start(self.make(["stop"]), environment: self.environment, onOutput: onOutput) { code, log in
                    completion(code == 0, log)
                }
            }
        }
    }

    func note(_ line: String) {
        let url = logs.appendingPathComponent("app.log")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let text = "\(ISO8601DateFormatter().string(from: Date())) \(line)\n"
        if let handle = try? FileHandle(forWritingTo: url), handle.seekToEndOfFile() < 1_000_000 {
            handle.write(Data(text.utf8))
            try? handle.close()
        } else {
            try? text.write(to: url, atomically: true, encoding: .utf8)
        }
    }

    private func make(_ args: [String]) -> [String] { ["/usr/bin/make", "-C", folder] + args }

    /// The program listening on a port. Docker listens for its containers, so then it is the container that has it.
    private func portOwner(_ port: Int) -> String? {
        if let name = capture(["docker", "ps", "--filter", "publish=\(port)", "--format", "{{.Names}}"], environment: environment)?
            .split(whereSeparator: \.isNewline).first {
            return "\(name), no Docker"
        }
        guard let out = capture(["lsof", "-nP", "-iTCP:\(port)", "-sTCP:LISTEN", "-Fc"], environment: environment) else { return nil }
        return firstMatch(#"(?m)^c(.+)$"#, in: out)
    }
}

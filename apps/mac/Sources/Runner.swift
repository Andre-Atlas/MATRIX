// Runs `make` in the repository. The command gets its own process group, so cancelling reaches docker compose and not
// only make, and it writes to a file: the app reads the file while it runs, and the owner can open it afterwards.
import Foundation

final class Command {
    let logFile: URL
    private(set) var pid: pid_t = 0
    private var cancelled = false

    init(logFile: URL) { self.logFile = logFile }

    /// Calls `onOutput` with everything printed so far while it runs, then `onExit` with the exit code. Both on the main
    /// thread. The exit code is -1 when the command could not start or was cancelled.
    func start(_ args: [String], environment: [String: String],
               onOutput: @escaping (String) -> Void = { _ in }, onExit: @escaping (Int32, String) -> Void) {
        try? FileManager.default.createDirectory(at: logFile.deletingLastPathComponent(), withIntermediateDirectories: true)

        var files: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&files)
        defer { posix_spawn_file_actions_destroy(&files) }
        posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_addopen(&files, 1, logFile.path, O_WRONLY | O_CREAT | O_TRUNC, 0o600)
        posix_spawn_file_actions_adddup2(&files, 1, 2)

        var attributes: posix_spawnattr_t?
        posix_spawnattr_init(&attributes)
        defer { posix_spawnattr_destroy(&attributes) }
        posix_spawnattr_setpgroup(&attributes, 0)
        posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_CLOEXEC_DEFAULT))

        let argv: [UnsafeMutablePointer<CChar>?] = args.map { strdup($0) } + [nil]
        let envp: [UnsafeMutablePointer<CChar>?] = environment.map { strdup("\($0)=\($1)") } + [nil]
        defer { (argv + envp).forEach { free($0) } }

        let status = posix_spawn(&pid, args[0], &files, &attributes, argv, envp)
        guard status == 0 else {
            pid = 0
            DispatchQueue.main.async { onExit(-1, String(cString: strerror(status))) }
            return
        }
        let child = pid
        var shown = 0
        let timer = Timer(timeInterval: 0.25, repeats: true) { [weak self] _ in
            guard let text = self?.output(), text.utf8.count != shown else { return }
            shown = text.utf8.count
            onOutput(text)
        }
        RunLoop.main.add(timer, forMode: .common)
        DispatchQueue.global().async {
            var raw: Int32 = 0
            while waitpid(child, &raw, 0) == -1 && errno == EINTR {}
            let code = raw & 0x7f == 0 ? (raw >> 8) & 0xff : -1
            DispatchQueue.main.async {
                timer.invalidate()
                let text = self.output()
                self.pid = 0
                onOutput(text)
                onExit(self.cancelled ? -1 : code, text)
            }
        }
    }

    func cancel() {
        guard pid > 0 else { return }
        cancelled = true
        kill(-pid, SIGTERM)
    }

    private func output() -> String {
        (try? Data(contentsOf: logFile)).map { String(decoding: $0, as: UTF8.self) } ?? ""
    }
}

/// Short read-only commands (`lsof`, `docker ps`): the output, or nil when it fails or takes more than 5 seconds.
func capture(_ args: [String], environment: [String: String]) -> String? {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    process.arguments = args
    process.environment = environment
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    guard (try? process.run()) != nil else { return nil }
    let killer = DispatchWorkItem { process.terminate() }
    DispatchQueue.global().asyncAfter(deadline: .now() + 5, execute: killer)
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    killer.cancel()
    return process.terminationStatus == 0 ? String(decoding: data, as: UTF8.self) : nil
}

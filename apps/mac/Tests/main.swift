// Tests of Sources/Core.swift: `make mac-app-test`. No XCTest, which does not come with the Apple command line tools.
import Foundation

var failures = 0
func check<T: Equatable>(_ got: T, _ want: T, _ what: String, line: Int = #line) {
    if got != want { failures += 1; print("FAIL line \(line), \(what): got \(got), want \(want)") }
}
func states(_ log: String) -> [StepState] { progress(from: log).steps.map(\.1) }

// Progress, with the two spacings that versions of compose use.
check(states(""), [.running, .waiting, .waiting, .waiting], "nothing yet")
check(progress(from: "start: abrindo o Docker\n").note, "Abrindo o Docker Desktop.", "opening Docker")
check(progress(from: "start: abrindo o OrbStack\n").note, "Abrindo o OrbStack.", "opening OrbStack")
let databases = " Container matrix-clickhouse-1  Starting\n Container matrix-postgres-1  Started\n Container matrix-postgres-1  Healthy\n"
check(states(databases), [.done, .running, .waiting, .waiting], "one database ready")
let api = databases + " Container matrix-clickhouse-1 Healthy\n Container matrix-migrate-1 Exited\n Container matrix-api-1 Started\n"
check(states(api), [.done, .done, .running, .waiting], "databases ready")
let web = api + " Container matrix-api-1 Healthy\n Container matrix-worker-1 Healthy\n Container matrix-web-1 Started\n"
check(states(web), [.done, .done, .done, .running], "web starting")
check(states(web + "start: MATRIX no ar em 21 s. Abra http://localhost:3000\n"), [.done, .done, .done, .done], "all on")
check(states(databases + " Container matrix-clickhouse-1  Error\n"), [.done, .failed, .waiting, .waiting], "database failed")
check(progress(from: "#1 [internal] load build definition from Dockerfile\n").note.hasPrefix("Montando"), true, "building")
check(progress(from: " clickhouse Pulling \n").note.hasPrefix("Baixando"), true, "pulling")
let locked = "Um backup, make start ou make stop está em andamento; espero ele terminar.\n"
check(progress(from: locked).note, backupNote, "waiting for a backup")
check(progress(from: locked + databases).note, "", "backup over")

// What each failure says. The outputs are the ones Docker Desktop, OrbStack, compose and make print.
func title(_ log: String, _ owner: String? = nil) -> String { diagnose(log: log, portOwner: owner).title }
let taken = "Error response from daemon: ports are not available: exposing port TCP 127.0.0.1:3000 -> 127.0.0.1:0: listen tcp 127.0.0.1:3000: bind: address already in use\nmake: *** [start] Error 1"
check(busyPort(in: taken), 3000, "Docker Desktop port")
check(busyPort(in: "driver failed programming external connectivity: Bind for 127.0.0.1:5432 failed: port is already allocated"), 5432, "another container")
check(busyPort(in: "listen tcp4 127.0.0.1:8000: bind: address already in use"), 8000, "tcp4")
check(busyPort(in: web), nil, "no port trouble")
check(title(taken), "A porta 3000 já está em uso", "port")
check(diagnose(log: taken, portOwner: "node").body.contains("pelo programa node"), true, "port owner")
check(title("start: abrindo o Docker\nUnable to find application named 'Docker'\n"), dockerMissing.title, "no Docker.app")
check(title("start: abrindo o Docker\nstart: o Docker nao respondeu em 90 s\n"), "O Docker não ficou pronto", "slow Docker")
check(title("write /var/lib: no space left on device"), "O disco do Docker está cheio", "disk")
check(title("Missing deploy/.env. Run: cp deploy/.env.example deploy/.env"), "Falta o arquivo de configuração", ".env")
check(title("xcode-select: note: no developer tools were found"), "Faltam as ferramentas de linha de comando da Apple", "tools")
check(title("dependency failed to start: container matrix-clickhouse-1 is unhealthy"), "O banco dos traces não ligou", "unhealthy")
check(title("dependency failed to start: container matrix-api-1 exited (1)"), "A API não ligou", "exited")
check(title("service \"migrate\" didn't complete successfully: exit 1"), "A preparação do banco falhou", "migrate")
check(title("start: a web nao respondeu em http://127.0.0.1:3000 em 60 s"), "A tela não respondeu", "web")
check(title("Cannot connect to the Docker daemon at unix:///var/run/docker.sock"), "O Docker fechou no meio do caminho", "daemon")
check(title("lookup registry-1.docker.io: no such host"), "Não consegui baixar o que falta", "offline")
check(title("algo novo"), "O MATRIX não ligou", "unknown")

// Readers.
let env = "# MATRIX_WEB_ORIGIN=http://x\nMATRIX_WEB_ORIGIN=http://localhost:3000\n MATRIX_WEB_ORIGIN=\"http://localhost:3100\"\r\nVAZIA=\n"
check(envValue("MATRIX_WEB_ORIGIN", in: env), "http://localhost:3100", "last line wins")
check(envValue("VAZIA", in: env), nil, "empty")
check(envValue("OUTRA", in: env), nil, "missing")
check(runningJobs(from: "running=2\nqueued=5\n"), 2, "jobs")
check(runningJobs(from: "Cannot connect to the Docker daemon"), nil, "jobs unknown")
check(isMatrixPage("<head><title>Sign in · MATRIX</title>"), true, "sign-in page")
check(isMatrixPage("<head><title>MATRIX</title>"), true, "home page")
check(isMatrixPage("<head><title>Outro app</title></head><body>MATRIX</body>"), false, "another program")
let origin = URL(string: "http://localhost:3000")!
check(sameOrigin(URL(string: "http://localhost:3000/traces?x=1")!, origin), true, "same origin")
check(sameOrigin(URL(string: "http://localhost:3001/")!, origin), false, "other port")
check(sameOrigin(URL(string: "http://localhost.evil.com:3000/")!, origin), false, "other host")
check(sameOrigin(URL(string: "https://localhost:3000/")!, origin), false, "other scheme")

check(sameOrigin("http", "localhost", 3000, origin), true, "page origin")
check(sameOrigin("http", "localhost", 0, URL(string: "http://localhost")!), true, "page origin, port of the scheme")
check(sameOrigin("http", "evil.example", 3000, origin), false, "page of another host")
check(sameOrigin("file", "", 0, origin), false, "file page")

// Touch ID.
check(touchRegisterMessage(publicKey: "BPub="), "matrix-touch-id-register-v1\nBPub=", "register text")
check(touchLoginMessage(keyId: "k1", challenge: "c1"), "matrix-touch-id-login-v1\nk1\nc1", "login text")
check(isChallenge("aB3_-aB3_-aB3_-aB3"), true, "challenge")
for bad in ["", "short", "aB3_-aB3_-aB3_-aB3\n", "aB3_-aB3_-aB3_-aB3\nmatrix-touch-id-register-v1", "com espaço com espaço"] {
    check(isChallenge(bad), false, "bad challenge \(bad.debugDescription)")
}
check(isKeyId(String(repeating: "a", count: 32)), true, "key id")
check(isKeyId("a/b"), false, "bad key id")
check(isSessionCookie("matrix_session") && isSessionCookie("__Host-matrix_session"), true, "session cookies")
check(isSessionCookie("matrix_project"), false, "another cookie")
func failure(_ domain: String, _ code: Int, _ under: NSError? = nil) -> NSError {
    NSError(domain: domain, code: code, userInfo: under.map { [NSUnderlyingErrorKey: $0] } ?? [:])
}
check(wasCancelled(failure("com.apple.LocalAuthentication", -2)), true, "closed by the person")
check(wasCancelled(failure("CryptoTokenKit", -3, failure("com.apple.LocalAuthentication", -4))), true, "closed by the system, wrapped")
check(wasCancelled(failure("com.apple.LocalAuthentication", -8)), false, "locked out")
check(describe(failure("A", 1, failure("B", 2))), "A=1 < B=2", "error text")

print(failures == 0 ? "mac-app: testes ok" : "mac-app: \(failures) falha(s)")
exit(failures == 0 ? 0 : 1)

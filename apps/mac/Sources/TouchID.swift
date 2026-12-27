// Signing in with Touch ID (docs/adr/025). The app holds a P-256 key made in the Secure Enclave, which signs only after a
// finger that this Mac knows, and the server holds its public half. No password and no session is kept here: the file has
// the key wrapped by this Mac's chip, useless anywhere else. CryptoKit does this in an app signed ad hoc; an item of the
// Keychain with Touch ID would need an Apple developer account.
import AppKit
import CryptoKit
import LocalAuthentication
import WebKit

/// A key that signs. `stored` is what goes to the file.
protocol SigningKey {
    var publicKey: Data { get }
    var stored: Data { get }
    func sign(_ message: Data) throws -> Data
}

struct EnclaveKey: SigningKey {
    let stored: Data
    let publicKey: Data

    /// `.biometryCurrentSet`: adding or removing a finger on this Mac ends the key.
    init() throws {
        var error: Unmanaged<CFError>?
        guard let access = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                                                           [.privateKeyUsage, .biometryCurrentSet], &error) else {
            throw error!.takeRetainedValue() as Error
        }
        let key = try SecureEnclave.P256.Signing.PrivateKey(accessControl: access)
        stored = key.dataRepresentation
        publicKey = key.publicKey.x963Representation
    }

    init(stored: Data) throws {
        self.stored = stored
        publicKey = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: stored).publicKey.x963Representation
    }

    /// Shows the Touch ID prompt and waits for it, so never on the main thread. A new context each time: no finger is reused.
    func sign(_ message: Data) throws -> Data {
        let context = LAContext()
        context.localizedReason = "entrar na sua conta do MATRIX"
        context.localizedFallbackTitle = ""
        let key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: stored, authenticationContext: context)
        return try withExtendedLifetime(context) { try key.signature(for: message).derRepresentation }
    }

    static var available: Bool {
        SecureEnclave.isAvailable && LAContext().canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: nil)
    }
}

#if FAKE_TOUCH_ID
/// CI only (build.sh refuses the flag elsewhere): a key in software, for a Mac with no finger to read.
struct FakeKey: SigningKey {
    private let key: P256.Signing.PrivateKey
    var publicKey: Data { key.publicKey.x963Representation }
    var stored: Data { key.rawRepresentation }
    init() throws { key = P256.Signing.PrivateKey() }
    init(stored: Data) throws { key = try P256.Signing.PrivateKey(rawRepresentation: stored) }
    func sign(_ message: Data) throws -> Data {
        Thread.sleep(forTimeInterval: 0.5)
        if UserDefaults.standard.bool(forKey: "fakeTouchCancel") { throw LAError(.userCancel) }
        return try key.signature(for: message).derRepresentation
    }
    static var available: Bool { true }
}
typealias MacKey = FakeKey
#else
typealias MacKey = EnclaveKey
#endif

/// What the pages of MATRIX may ask of the key (apps/web/src/lib/touch-id.ts). They choose none of the text that is signed.
final class TouchID: NSObject, WKScriptMessageHandlerWithReply {
    static let handlerName = "matrixTouchID"
    private struct Saved: Codable { var keyId: String; var key: Data }

    private let webURL: () -> URL
    private let note: (String) -> Void
    private let file = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("MATRIX/touch-id.json")
    /// Made and not yet taken by the server.
    private var pending: MacKey?
    private var busy = false

    init(webURL: @escaping () -> URL, note: @escaping (String) -> Void) {
        self.webURL = webURL
        self.note = note
    }

    var isOn: Bool { saved != nil }

    private var saved: Saved? { (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode(Saved.self, from: $0) } }

    private func save(_ value: Saved) throws {
        let files = FileManager.default
        let folder = file.deletingLastPathComponent()
        try files.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let data = try JSONEncoder().encode(value)
        try? files.removeItem(at: file)
        guard files.createFile(atPath: file.path, contents: data, attributes: [.posixPermissions: 0o600]) else {
            throw CocoaError(.fileWriteUnknown)
        }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        let origin = message.frameInfo.securityOrigin
        guard message.frameInfo.isMainFrame, sameOrigin(origin.protocol, origin.host, origin.port, webURL()),
              let body = message.body as? [String: String], let action = body["action"] else {
            return replyHandler(nil, "refused")
        }
        func answer(_ fields: [String: Any]) { replyHandler(fields, nil) }
        switch action {
        case "status":
            answer(["available": MacKey.available, "key_id": saved?.keyId as Any? ?? NSNull(), "device": deviceName])
        case "create":
            guard MacKey.available else { return answer(["error": "unavailable"]) }
            do {
                let key = try MacKey()
                let publicKey = key.publicKey.base64EncodedString()
                sign(touchRegisterMessage(publicKey: publicKey), with: key, what: "create") { result in
                    if case .success = result { self.pending = key }
                    answer(self.fields(result) { ["public_key": publicKey, "signature": $0] })
                }
            } catch {
                note("touch create failed \(describe(error))")
                answer(["error": "failed"])
            }
        case "keep":
            guard let key = pending, let id = body["key_id"], isKeyId(id) else { return answer(["error": "failed"]) }
            pending = nil
            do {
                try save(Saved(keyId: id, key: key.stored))
                note("touch on")
                answer([:])
            } catch {
                note("touch keep failed \(describe(error))")
                answer(["error": "failed"])
            }
        case "sign":
            guard let saved, let challenge = body["challenge"], isChallenge(challenge) else { return answer(["error": "failed"]) }
            do {
                let key = try MacKey(stored: saved.key)
                sign(touchLoginMessage(keyId: saved.keyId, challenge: challenge), with: key, what: "sign") { result in
                    answer(self.fields(result) { ["signature": $0] })
                }
            } catch {
                note("touch sign failed \(describe(error))")
                answer(["error": "failed"])
            }
        case "forget":
            pending = nil
            try? FileManager.default.removeItem(at: file)
            note("touch off")
            answer([:])
        default: replyHandler(nil, "refused")
        }
    }

    private func fields(_ result: Result<String, Error>, _ ok: (String) -> [String: Any]) -> [String: Any] {
        switch result {
        case .success(let signature): return ok(signature)
        case .failure(let error): return ["error": wasCancelled(error) ? "cancelled" : "failed"]
        }
    }

    /// One prompt at a time.
    private func sign(_ message: String, with key: MacKey, what: String, completion: @escaping (Result<String, Error>) -> Void) {
        guard !busy else { return completion(.failure(LAError(.appCancel))) }
        busy = true
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result { try key.sign(Data(message.utf8)).base64EncodedString() }
            DispatchQueue.main.async {
                self.busy = false
                switch result {
                case .success: self.note("touch \(what) ok")
                case .failure(let error):
                    self.note("touch \(what) \(wasCancelled(error) ? "cancelled" : "failed") \(describe(error))")
                }
                completion(result)
            }
        }
    }

    private var deviceName: String {
        let name = (Host.current().localizedName ?? "").filter { !$0.isNewline }
        return name.isEmpty ? "Mac" : String(name.prefix(80))
    }

    /// Opening the app with Touch ID on starts signed out, even after a sign-in with the password.
    func dropSession(in store: WKHTTPCookieStore, then: @escaping () -> Void) {
        guard isOn else { return then() }
        let host = webURL().host?.lowercased()
        store.getAllCookies { cookies in
            let group = DispatchGroup()
            for cookie in cookies where isSessionCookie(cookie.name) && cookie.domain.lowercased() == host {
                group.enter()
                store.delete(cookie) { group.leave() }
            }
            group.notify(queue: .main, execute: then)
        }
    }

    /// `MATRIX --check-touch-id`: whether this app, as it is signed, can make a key on this Mac. Asks for no finger and keeps nothing.
    static func check() -> Int32 {
        guard MacKey.available else {
            print("touch-id: nao disponivel neste Mac (sem sensor, sem digital cadastrada ou com a tampa fechada)")
            return 2
        }
        do {
            let key = try MacKey()
            _ = try MacKey(stored: key.stored)
            print("touch-id: ok, chave de \(key.publicKey.count) bytes criada e relida")
            return 0
        } catch {
            print("touch-id: falhou ao criar a chave: \(describe(error))")
            return 1
        }
    }
}

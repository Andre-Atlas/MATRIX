// MATRIX as a Mac app: one window with the web of the local stack, which it turns on when it opens and off when it closes.
// WebKit comes with macOS, so the app carries no browser and no runtime of its own (docs/adr/024).
import AppKit
import WebKit

enum Phase { case starting, ready, failed, closing }

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuItemValidation, WKNavigationDelegate,
    WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate {
    static let keepOnKey = "keepRunningWhenClosed"

    private let stack = Stack()
    private lazy var touch = TouchID(webURL: { [stack] in stack.webURL }, note: { [stack] in stack.note($0) })
    private var window: NSWindow!
    private var web: WKWebView!
    private var extraWindows: [NSWindow] = []
    private var phase = Phase.starting
    private var startedAt = Date()
    private var pushed = StartProgress()
    private var splashReady = false
    private var pendingScript: String?
    private var mayQuit = false

    private var keepOn: Bool {
        get { UserDefaults.standard.bool(forKey: Self.keepOnKey) }
        set { UserDefaults.standard.set(newValue, forKey: Self.keepOnKey) }
    }

    // MARK: Opening

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = mainMenu()
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "app")
        config.userContentController.addScriptMessageHandler(touch, contentWorld: .page, name: TouchID.handlerName)
        config.applicationNameForUserAgent = "MATRIXApp/1.0"  // names the app in the list of sessions
        web = makeWebView(config)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1360, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "MATRIX"
        window.minSize = NSSize(width: 720, height: 480)
        window.backgroundColor = NSColor(red: 0x09 / 255, green: 0x09 / 255, blue: 0x0b / 255, alpha: 1)
        window.appearance = NSAppearance(named: .darkAqua)
        window.contentView = web
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("main")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        turnOn()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }

    private func turnOn(rebuild: Bool = false) {
        phase = .starting
        startedAt = Date()
        pushed = StartProgress()
        window.subtitle = ""
        stack.note("starting folder=\(stack.folder) rebuild=\(rebuild)")
        showSplash("starting", ["steps": stepList(pushed), "note": ""])
        stack.start(rebuild: rebuild, onOutput: { [weak self] log in
            guard let self, self.phase == .starting else { return }
            let now = progress(from: log)
            if now != self.pushed {
                self.pushed = now
                self.showSplash("starting", ["steps": self.stepList(now), "note": now.note])
            }
        }, completion: { [weak self] problem, log in
            guard let self, self.phase == .starting else { return }
            if let problem { return self.show(problem, log: log) }
            self.checkAndOpen()
        })
    }

    /// `make start` saw something answer on the web port; make sure it is MATRIX before showing it.
    private func checkAndOpen() {
        let url = stack.webURL
        var request = URLRequest(url: url.appendingPathComponent("login"), cachePolicy: .reloadIgnoringLocalCacheData)
        request.timeoutInterval = 15
        URLSession.shared.dataTask(with: request) { data, _, _ in
            let page = data.map { String(decoding: $0, as: UTF8.self) } ?? ""
            DispatchQueue.main.async {
                guard self.phase == .starting else { return }
                guard isMatrixPage(page) else { return self.show(notMatrix, log: "") }
                self.phase = .ready
                self.stack.note("ready seconds=\(Int(Date().timeIntervalSince(self.startedAt))) url=\(url.absoluteString)")
                self.splashReady = false
                self.touch.dropSession(in: self.web.configuration.websiteDataStore.httpCookieStore) {
                    guard self.phase == .ready else { return }
                    self.web.load(URLRequest(url: url))
                    self.window.makeFirstResponder(self.web)
                }
                self.stack.startModels { ok in
                    self.stack.note("models ok=\(ok)")
                    if !ok && self.phase == .ready { self.window.subtitle = "Modelos locais desligados: o Ollama não abriu" }
                }
            }
        }.resume()
    }

    private func show(_ problem: Problem, log: String) {
        phase = .failed
        window.subtitle = ""
        stack.note("failed \(problem.title)")
        let labels: [Problem.Action: String] = [.retry: "Tentar de novo", .chooseFolder: "Escolher a pasta…", .openDocker: "Abrir o Docker"]
        showSplash("failed", [
            "title": problem.title, "body": problem.body, "details": lastLines(log, 30),
            "actions": problem.actions.map { ["id": $0.rawValue, "label": labels[$0]!] },
        ])
    }

    // MARK: The opening screen

    private func stepList(_ p: StartProgress) -> [[String: String]] { p.steps.map { ["name": $0.0, "state": $0.1.rawValue] } }

    private func showSplash(_ kind: String, _ fields: [String: Any]) {
        var state = fields
        state["kind"] = kind
        state["elapsed"] = Date().timeIntervalSince(startedAt)
        let json = String(decoding: try! JSONSerialization.data(withJSONObject: state), as: UTF8.self)
        pendingScript = "render(\(json))"
        if splashReady { return runPending() }
        if web.url?.isFileURL != true || !web.isLoading {
            let page = Bundle.main.url(forResource: "splash", withExtension: "html")!
            web.loadFileURL(page, allowingReadAccessTo: page.deletingLastPathComponent())
        }
    }

    private func runPending() {
        guard let script = pendingScript else { return }
        pendingScript = nil
        web.evaluateJavaScript(script)
    }

    /// Buttons of the opening screen. Only that page may press them: the pages of the web cannot command the app.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.request.url?.isFileURL == true,
              let action = message.body as? String else { return }
        switch action {
        case "retry": if phase == .failed { turnOn() }
        case "cancel": if phase == .starting { NSApp.terminate(nil) }
        case "openLog": NSWorkspace.shared.open(stack.startLog)
        case "chooseFolder": chooseFolder(nil)
        case "openDocker":
            let ids = ["com.docker.docker", "dev.kdrag0n.MacVirt"]
            if let app = ids.lazy.compactMap({ NSWorkspace.shared.urlForApplication(withBundleIdentifier: $0) }).first {
                NSWorkspace.shared.openApplication(at: app, configuration: .init())
            }
        default: break
        }
    }

    // MARK: Closing

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard sender === window else { return true }
        NSApp.terminate(nil)
        return false
    }

    func windowWillClose(_ notification: Notification) {
        extraWindows.removeAll { $0 === notification.object as? NSWindow }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        // Shutting down or logging out: the Mac waits for this answer and Docker stops its containers by itself.
        let reason = NSAppleEventManager.shared().currentAppleEvent?.attributeDescriptor(forKeyword: AEKeyword(kAEQuitReason))?.enumCodeValue
        if mayQuit || reason != nil { return .terminateNow }
        if phase == .closing { return .terminateCancel }
        if keepOn {
            stack.note("closed, left on")
            return .terminateNow
        }
        let wasReady = phase == .ready
        phase = .closing
        stack.cancelStart()
        if wasReady {
            stack.runningJobs { jobs in jobs > 0 ? self.askAboutJobs(jobs) : self.turnOffAndQuit() }
        } else {
            turnOffAndQuit()
        }
        return .terminateCancel
    }

    private func askAboutJobs(_ jobs: Int) {
        stack.note("closing with running jobs=\(jobs)")
        let alert = NSAlert()
        alert.messageText = jobs == 1 ? "Há um trabalho em andamento" : "Há \(jobs) trabalhos em andamento"
        alert.informativeText = "Se você desligar, \(jobs == 1 ? "ele tem" : "eles têm") até 2 minutos para terminar. O que não "
            + "terminar volta para a fila e recomeça quando você abrir o MATRIX de novo."
        alert.addButton(withTitle: "Fechar e deixar ligado")
        alert.addButton(withTitle: "Desligar")
        alert.addButton(withTitle: "Cancelar").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { answer in
            switch answer {
            case .alertFirstButtonReturn:
                self.stack.note("closed, left on")
                self.quitNow()
            case .alertSecondButtonReturn: self.turnOffAndQuit()
            default: self.phase = .ready
            }
        }
    }

    private func turnOffAndQuit() {
        phase = .closing
        startedAt = Date()
        extraWindows.forEach { $0.orderOut(nil) }
        window.subtitle = ""
        showSplash("closing", ["note": ""])
        var waiting = false
        stack.stop(onOutput: { log in
            // The line of the wait stays in the output, so it only counts until compose starts to stop the containers.
            let now = waitsForBackup(log) && !log.contains("Container ")
            if now != waiting {
                waiting = now
                self.showSplash("closing", ["note": now ? backupNote : ""])
            }
        }, completion: { ok, log in
            self.stack.note("stopped ok=\(ok) seconds=\(Int(Date().timeIntervalSince(self.startedAt)))")
            if ok { return self.quitNow() }
            let alert = NSAlert()
            alert.messageText = "Não consegui desligar o MATRIX"
            alert.informativeText = "Ele pode continuar ligado, usando memória. Seus dados estão guardados.\n\n" + lastLines(log, 4)
            alert.addButton(withTitle: "Tentar de novo")
            alert.addButton(withTitle: "Fechar assim mesmo")
            alert.beginSheetModal(for: self.window) { $0 == .alertFirstButtonReturn ? self.turnOffAndQuit() : self.quitNow() }
        })
    }

    private func quitNow() {
        mayQuit = true
        NSApp.terminate(nil)
    }

    // MARK: The web

    private func makeWebView(_ config: WKWebViewConfiguration) -> WKWebView {
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = self
        view.uiDelegate = self
        view.allowsBackForwardNavigationGestures = true
        view.underPageBackgroundColor = NSColor(red: 0x09 / 255, green: 0x09 / 255, blue: 0x0b / 255, alpha: 1)
        if #available(macOS 13.3, *) { view.isInspectable = true }
        return view
    }

    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
        if view === web && view.url?.isFileURL == true {
            splashReady = true
            runPending()
        } else if view === web {
            view.evaluateJavaScript("[document.title, isSecureContext, !!navigator.clipboard].join(' ')") { result, _ in
                self.stack.note("page \(view.url?.path ?? "") \(result ?? "")")
            }
            #if FAKE_TOUCH_ID
            if let script = UserDefaults.standard.string(forKey: "e2eScript") { view.evaluateJavaScript(script) }
            #endif
        }
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let error = error as NSError
        // Replaced by another navigation, or turned into a download.
        if error.code == NSURLErrorCancelled || error.domain == "WebKitErrorDomain" { return }
        stack.note("navigation failed \(error.code)")
        if view === web && phase == .ready { show(stoppedAnswering, log: "") }
    }

    func webViewWebContentProcessDidTerminate(_ view: WKWebView) {
        stack.note("web process ended")
        if view === web && view.url?.isFileURL == true { splashReady = false }
        view.reload()
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if action.shouldPerformDownload && sameOrigin(url, stack.webURL) { return decisionHandler(.download) }
        if action.targetFrame?.isMainFrame == false || url.isFileURL || sameOrigin(url, stack.webURL)
            || ["about", "blob"].contains(url.scheme) {
            return decisionHandler(.allow)
        }
        openOutside(url)
        decisionHandler(.cancel)
    }

    func webView(_ view: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let disposition = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        decisionHandler(!response.canShowMIMEType || disposition.lowercased().hasPrefix("attachment") ? .download : .allow)
    }

    /// Links that open a new tab in a browser: a second window for MATRIX, the browser for everything else.
    func webView(_ view: WKWebView, createWebViewWith config: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard let url = action.request.url else { return nil }
        guard sameOrigin(url, stack.webURL) || url.scheme == "blob" else {
            openOutside(url)
            return nil
        }
        let extra = makeWebView(config)
        let win = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1000, height: 720),
                           styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        win.title = "MATRIX"
        win.appearance = NSAppearance(named: .darkAqua)
        win.contentView = extra
        win.isReleasedWhenClosed = false
        win.delegate = self
        win.cascadeTopLeft(from: NSPoint(x: window.frame.minX + 30, y: window.frame.maxY - 30))
        win.makeKeyAndOrderFront(nil)
        extraWindows.append(win)
        return extra
    }

    private func openOutside(_ url: URL) {
        if ["http", "https", "mailto"].contains(url.scheme) { NSWorkspace.shared.open(url) }
    }

    func webView(_ view: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.beginSheetModal(for: view.window ?? window) { _ in completionHandler() }
    }

    func webView(_ view: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancelar").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: view.window ?? window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    func webView(_ view: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.beginSheetModal(for: view.window ?? window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    // MARK: Downloads

    func webView(_ view: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ view: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.beginSheetModal(for: window) { answer in
            guard answer == .OK, let url = panel.url else { return completionHandler(nil) }
            try? FileManager.default.removeItem(at: url)  // the panel already asked before replacing; WebKit refuses to
            completionHandler(url)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        let alert = NSAlert()
        alert.messageText = "O arquivo não foi baixado"
        alert.informativeText = error.localizedDescription
        alert.beginSheetModal(for: window)
    }

    // MARK: Menu

    private func mainMenu() -> NSMenu {
        func item(_ title: String, _ action: Selector?, _ key: String = "", _ mask: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let it = NSMenuItem(title: title, action: action, keyEquivalent: key)
            it.keyEquivalentModifierMask = mask
            return it
        }
        func menu(_ title: String, _ items: [NSMenuItem]) -> NSMenuItem {
            let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            holder.submenu = NSMenu(title: title)
            items.forEach(holder.submenu!.addItem)
            return holder
        }
        let bar = NSMenu()
        let windowMenu = menu("Janela", [item("Minimizar", #selector(NSWindow.performMiniaturize(_:)), "m"),
                                         item("Zoom", #selector(NSWindow.performZoom(_:)))])
        [
            menu("MATRIX", [
                item("Sobre o MATRIX", #selector(NSApplication.orderFrontStandardAboutPanel(_:))),
                .separator(),
                menu("Ao fechar", [item("Desligar o MATRIX", #selector(turnOffWhenClosed(_:))),
                                   item("Deixar o MATRIX ligado", #selector(leaveOnWhenClosed(_:)))]),
                item("Ligar de novo com o código atual", #selector(rebuild(_:))),
                item("Escolher a pasta do MATRIX…", #selector(chooseFolder(_:))),
                item("Abrir no navegador", #selector(openInBrowser(_:))),
                .separator(),
                item("Ocultar o MATRIX", #selector(NSApplication.hide(_:)), "h"),
                item("Ocultar Outros", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
                .separator(),
                item("Encerrar o MATRIX", #selector(NSApplication.terminate(_:)), "q"),
            ]),
            menu("Arquivo", [item("Fechar", #selector(NSWindow.performClose(_:)), "w")]),
            menu("Editar", [
                item("Desfazer", Selector(("undo:")), "z"), item("Refazer", Selector(("redo:")), "z", [.command, .shift]),
                .separator(),
                item("Recortar", #selector(NSText.cut(_:)), "x"), item("Copiar", #selector(NSText.copy(_:)), "c"),
                item("Colar", #selector(NSText.paste(_:)), "v"), item("Selecionar Tudo", #selector(NSText.selectAll(_:)), "a"),
            ]),
            menu("Visualizar", [
                item("Recarregar", #selector(reload(_:)), "r"),
                item("Voltar", #selector(back(_:)), "["), item("Avançar", #selector(forward(_:)), "]"),
                .separator(),
                item("Tamanho Real", #selector(zoomReset(_:)), "0"), item("Aumentar", #selector(zoomIn(_:)), "+"),
                item("Diminuir", #selector(zoomOut(_:)), "-"),
                .separator(),
                item("Tela Cheia", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
            ]),
            windowMenu,
        ].forEach(bar.addItem)
        NSApp.windowsMenu = windowMenu.submenu
        return bar
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        switch item.action {
        case #selector(turnOffWhenClosed(_:)): item.state = keepOn ? .off : .on
        case #selector(leaveOnWhenClosed(_:)): item.state = keepOn ? .on : .off
        case #selector(rebuild(_:)), #selector(chooseFolder(_:)): return phase == .ready || phase == .failed
        case #selector(reload(_:)), #selector(back(_:)), #selector(forward(_:)), #selector(zoomIn(_:)), #selector(zoomOut(_:)),
             #selector(zoomReset(_:)), #selector(openInBrowser(_:)): return phase == .ready
        default: break
        }
        return true
    }

    private var frontWeb: WKWebView { NSApp.keyWindow?.contentView as? WKWebView ?? web }

    @objc private func turnOffWhenClosed(_ sender: Any?) { keepOn = false }
    @objc private func leaveOnWhenClosed(_ sender: Any?) { keepOn = true }
    @objc private func rebuild(_ sender: Any?) { turnOn(rebuild: true) }
    @objc private func openInBrowser(_ sender: Any?) { openOutside(web.url ?? stack.webURL) }
    @objc private func reload(_ sender: Any?) { frontWeb.reload() }
    @objc private func back(_ sender: Any?) { frontWeb.goBack() }
    @objc private func forward(_ sender: Any?) { frontWeb.goForward() }
    @objc private func zoomIn(_ sender: Any?) { frontWeb.pageZoom = min(frontWeb.pageZoom * 1.1, 3) }
    @objc private func zoomOut(_ sender: Any?) { frontWeb.pageZoom = max(frontWeb.pageZoom / 1.1, 0.5) }
    @objc private func zoomReset(_ sender: Any?) { frontWeb.pageZoom = 1 }

    @objc private func chooseFolder(_ sender: Any?) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.message = "Escolha a pasta do projeto MATRIX"
        panel.beginSheetModal(for: window) { answer in
            guard answer == .OK, let url = panel.url else { return }
            self.stack.folder = url.path
            self.turnOn()
        }
    }
}

if CommandLine.arguments.contains("--check-touch-id") { exit(TouchID.check()) }

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()

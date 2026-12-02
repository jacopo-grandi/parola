// Dictation in any app (decision 0062): hold the right Option key, speak, release. The audio goes
// to the engine (Parakeet v3, fillers taken out) and the text is pasted into the focused field of
// the app in front. Nothing is kept: the audio lives in memory until it is posted, and only the
// last text stays, in memory, for "Incolla di nuovo".

import AppKit
import ApplicationServices
import AVFoundation
import Carbon.HIToolbox
import SwiftUI

@MainActor
final class DictationController: ObservableObject {
    enum Phase: Equatable {
        case idle, listening, transcribing
        case message(String)
    }

    /// Off until the person turns it on from the menu bar: then the permissions are asked.
    @Published var enabled: Bool {
        didSet {
            UserDefaults.standard.set(enabled, forKey: Self.defaultsKey)
            if enabled && !oldValue { explainAndAsk() }
            apply()
        }
    }
    @Published private(set) var phase: Phase = .idle
    /// dBFS of the last audio buffer, for the indicator's meter.
    @Published private(set) var level: Double = -60
    @Published private(set) var lastText: String?
    /// The privacy permissions still missing, by their name in System Settings.
    @Published private(set) var missing: [String] = []

    static let defaultsKey = "dictationEnabled"
    /// Shorter presses are not dictation: a stray Option, or the start of a shortcut.
    static let minHold: TimeInterval = 0.3
    static let rightOptionKeycode: Int64 = 61  // kVK_RightOption
    static let rightOptionMask: UInt64 = 0x40  // NX_DEVICERALTKEYMASK
    static let leftOptionMask: UInt64 = 0x20  // NX_DEVICELALTKEYMASK

    private weak var engine: Engine?
    private var tap: CFMachPort?
    private var tapSource: CFRunLoopSource?
    private var watch: Timer?
    private let mic = MicCapture()
    private var keyIsDown = false
    private var pressedAt: Date?
    private var showTimer: Timer?
    /// The current press is not dictation (a shortcut, a blocked state, Esc).
    private var cancelled = true
    private var messageTask: Task<Void, Never>?
    private lazy var indicator = DictationIndicator(controller: self)

    init() {
        enabled = UserDefaults.standard.bool(forKey: Self.defaultsKey)
    }

    func attach(engine: Engine) {
        self.engine = engine
        apply()
    }

    // MARK: - Turning it on and off

    private func apply() {
        watch?.invalidate()
        watch = nil
        guard enabled else {
            removeTap()
            missing = []
            return
        }
        refreshPermissions()
        // Every 2 s: a permission given in System Settings takes effect without a restart,
        // and the menu stops asking for it.
        watch = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.refreshPermissions() }
        }
    }

    private func refreshPermissions() {
        var m: [String] = []
        if AVCaptureDevice.authorizationStatus(for: .audio) != .authorized { m.append("Microfono") }
        if !CGPreflightListenEventAccess() { m.append("Monitoraggio input") }
        if !AXIsProcessTrusted() { m.append("Accessibilità") }
        if m != missing {
            missing = m
            DictationLog.write("permissions missing: \(m.isEmpty ? "none" : m.joined(separator: ", "))")
        }
        if tap == nil && CGPreflightListenEventAccess() { installTap() }
    }

    /// Once, when it is turned on: what each permission is for, then the system's own requests.
    private func explainAndAsk() {
        let alert = NSAlert()
        alert.messageText = "Dettatura in qualsiasi app"
        alert.informativeText = """
        Tieni premuto ⌥ destro, parla, lascia: il testo compare dove stai scrivendo. Tutto resta \
        su questo Mac e l'audio non viene salvato.

        macOS chiederà tre permessi:
        • Microfono, per sentirti mentre tieni premuto il tasto.
        • Monitoraggio input, per accorgersi di quando premi ⌥ destro. P.A.R.O.L.A. vede che \
        premi un tasto, ma non registra né salva cosa scrivi.
        • Accessibilità, per incollare il testo nell'app in primo piano.

        Se macOS apre Impostazioni di Sistema, attiva P.A.R.O.L.A. nella lista.
        """
        alert.addButton(withTitle: "Continua")
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
        if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
            AVCaptureDevice.requestAccess(for: .audio) { _ in }
        }
        if !CGPreflightListenEventAccess() { CGRequestListenEventAccess() }
        if !AXIsProcessTrusted() {
            let prompt = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
            AXIsProcessTrustedWithOptions([prompt: true] as CFDictionary)
        }
    }

    /// The System Settings page of the first missing permission.
    func openSettings() {
        let pane: String
        switch missing.first {
        case "Microfono": pane = "Privacy_Microphone"
        case "Monitoraggio input": pane = "Privacy_ListenEvent"
        default: pane = "Privacy_Accessibility"
        }
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)") {
            NSWorkspace.shared.open(url)
        }
    }

    // MARK: - The key

    private func installTap() {
        let types: [CGEventType] = [.flagsChanged, .keyDown, .leftMouseDown, .rightMouseDown]
        let mask = types.reduce(CGEventMask(0)) { $0 | (CGEventMask(1) << CGEventMask($1.rawValue)) }
        // Listen only: the events go on to the apps unchanged, nothing is ever swallowed.
        guard let tap = CGEvent.tapCreate(
            tap: .cgSessionEventTap, place: .tailAppendEventTap, options: .listenOnly,
            eventsOfInterest: mask, callback: dictationTapCallback,
            userInfo: Unmanaged.passUnretained(self).toOpaque())
        else { return }
        let source = CFMachPortCreateRunLoopSource(nil, tap, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
        CGEvent.tapEnable(tap: tap, enable: true)
        self.tap = tap
        tapSource = source
        DictationLog.write("key listener installed")
        mic.prepareSpare()
    }

    private func removeTap() {
        cancel()
        if let tapSource { CFRunLoopRemoveSource(CFRunLoopGetMain(), tapSource, .commonModes) }
        if let tap { CFMachPortInvalidate(tap) }
        tap = nil
        tapSource = nil
    }

    fileprivate func handle(type: CGEventType, keycode: Int64, flags: UInt64) {
        switch type {
        case .tapDisabledByTimeout, .tapDisabledByUserInput:
            DictationLog.write("key listener disabled by the system (\(type.rawValue)): enabled again")
            if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
        case .flagsChanged:
            if keycode == Self.rightOptionKeycode {
                let down = flags & Self.rightOptionMask != 0
                if down && !keyIsDown {
                    keyIsDown = true
                    let others: CGEventFlags = [.maskCommand, .maskControl, .maskShift]
                    let chord = flags & others.rawValue != 0 || flags & Self.leftOptionMask != 0
                    press(chord: chord)
                } else if !down && keyIsDown {
                    keyIsDown = false
                    release()
                }
            } else if keyIsDown {
                cancel()  // another modifier joined: a shortcut, not dictation
            }
        case .keyDown, .leftMouseDown, .rightMouseDown:
            // ⌥ò is @ on the Italian keyboard, ⌥-click is a click: not dictation. Esc lands here
            // too, and cancels.
            if keyIsDown { cancel() }
        default:
            break
        }
    }

    private func press(chord: Bool) {
        cancelled = true
        guard enabled, !chord, phase != .transcribing else {
            if enabled { DictationLog.write("press ignored: \(chord ? "chord" : "still transcribing")") }
            return
        }
        pressedAt = Date()
        if let reason = blockReason() {
            DictationLog.write("press blocked: \(reason)")
            // Said only if the key stays down: a quick ⌥ for a shortcut never shows anything.
            showTimer = Timer.scheduledTimer(withTimeInterval: Self.minHold, repeats: false) { [weak self] _ in
                MainActor.assumeIsolated {
                    guard let self, self.keyIsDown else { return }
                    self.flash(reason)
                }
            }
            return
        }
        // Opened off the main thread: starting an audio engine takes a few hundred milliseconds,
        // and the key events must keep flowing meanwhile (a release must not wait for it).
        mic.start(level: { [weak self] db in
            Task { @MainActor in self?.level = db }
        }, done: { [weak self] error, ms, input in
            Task { @MainActor in
                guard let self else { return }
                if let error {
                    DictationLog.write("microphone did not start: \(error)")
                    self.cancelled = true
                    self.flash("Il microfono non parte")
                } else {
                    DictationLog.write("microphone open after \(ms) ms (\(input))")
                }
            }
        })
        DictationLog.write("press")
        cancelled = false
        engine?.dictationWarm()  // the model loads while the person speaks
        showTimer = Timer.scheduledTimer(withTimeInterval: Self.minHold, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, !self.cancelled, self.keyIsDown else { return }
                self.messageTask?.cancel()
                self.phase = .listening
                self.indicator.show()
            }
        }
    }

    private func release() {
        showTimer?.invalidate()
        guard !cancelled, let pressedAt else { return }
        cancelled = true
        let held = Date().timeIntervalSince(pressedAt)
        guard held >= Self.minHold else {
            DictationLog.write(String(format: "release after %.2f s: too short, dropped", held))
            mic.stop { _, _, _ in }
            phase = .idle
            indicator.hide()
            return
        }
        phase = .transcribing
        indicator.show()
        mic.stop { [weak self] audio, seconds, errors in
            Task { @MainActor in
                guard let self else { return }
                DictationLog.write(String(format: "release after %.2f s: %.2f s of audio, %d conversion errors",
                                          held, seconds, errors))
                // Held long enough but nothing heard: the input gave no audio (a device that
                // changed or went away). Said here, instead of sending an empty file.
                guard seconds >= 0.2 else {
                    return self.flash("Non sento il microfono: riprova, o scegline un altro dalla rotella")
                }
                await self.transcribe(audio)
            }
        }
    }

    private func cancel() {
        showTimer?.invalidate()
        guard !cancelled else { return }
        DictationLog.write("cancelled: another key, modifier or click")
        cancelled = true
        mic.stop { _, _, _ in }
        if phase == .listening {
            phase = .idle
            indicator.hide()
        }
    }

    private func blockReason() -> String? {
        guard let engine, engine.url != nil else { return "P.A.R.O.L.A. si sta avviando" }
        if !engine.modelsReady { return "Prima scarica i modelli da P.A.R.O.L.A." }
        switch engine.recordingState {
        case "recording": return "Non durante la registrazione di una call"
        case "transcribing": return "Aspetta: sto trascrivendo una call"
        default: break
        }
        if engine.listening { return "Non mentre i sottotitoli sono attivi" }
        if IsSecureEventInputEnabled() { return "Campo protetto: qui non si detta" }
        if AVCaptureDevice.authorizationStatus(for: .audio) != .authorized {
            return "Serve il permesso del microfono"
        }
        return nil
    }

    // MARK: - Text

    private func transcribe(_ wav: Data) async {
        guard let url = engine?.url else { return flash("P.A.R.O.L.A. non è pronta") }
        var request = URLRequest(url: url.appendingPathComponent("api/dictation"))
        request.httpMethod = "POST"
        request.setValue("audio/wav", forHTTPHeaderField: "Content-Type")
        request.httpBody = wav
        request.timeoutInterval = 60
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            DictationLog.write("engine answered \(status)")
            guard status == 200,
                  let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let text = json["text"] as? String
            else {
                return flash(status == 409 ? "P.A.R.O.L.A. è occupata" : "Trascrizione non riuscita")
            }
            DictationLog.write("text: \(text.count) characters, \(json["ms"] ?? "?") ms")
            guard !text.isEmpty else { return flash("Non ho sentito niente") }
            lastText = text
            phase = .idle
            indicator.hide()
            insert(text)
        } catch {
            DictationLog.write("engine unreachable: \(error.localizedDescription)")
            flash("Il motore non risponde")
        }
    }

    private func insert(_ text: String) {
        if IsSecureEventInputEnabled() {
            Paster.copy(text)
            return flash("Campo protetto: il testo è negli appunti")
        }
        if !AXIsProcessTrusted() {
            DictationLog.write("no Accessibility: text left on the clipboard")
            Paster.copy(text)
            return flash("Manca il permesso Accessibilità: il testo è negli appunti")
        }
        Paster.paste(text)
    }

    /// From the menu bar, when a paste did not land (the field lost focus, an app that ignores ⌘V).
    func pasteAgain() {
        guard let lastText else { return }
        // Once the menu has closed and the app in front has its focus back.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
            MainActor.assumeIsolated { self?.insert(lastText) }
        }
    }

    private func flash(_ message: String) {
        messageTask?.cancel()
        phase = .message(message)
        indicator.show()
        messageTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 2_500_000_000)
            guard !Task.isCancelled, let self, self.phase == .message(message) else { return }
            self.phase = .idle
            self.indicator.hide()
        }
    }
}

/// The event tap's C callback: on the main run loop, so on the main thread.
private func dictationTapCallback(proxy: CGEventTapProxy, type: CGEventType, event: CGEvent,
                                  refcon: UnsafeMutableRawPointer?) -> Unmanaged<CGEvent>? {
    if let refcon {
        let controller = Unmanaged<DictationController>.fromOpaque(refcon).takeUnretainedValue()
        let keycode = event.getIntegerValueField(.keyboardEventKeycode)
        let flags = event.flags.rawValue
        MainActor.assumeIsolated { controller.handle(type: type, keycode: keycode, flags: flags) }
    }
    return Unmanaged.passUnretained(event)
}

// MARK: - Pasting

enum Paster {
    /// The text on the clipboard for good (when it cannot be pasted).
    static func copy(_ text: String) {
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString(text, forType: .string)
    }

    /// ⌘V with the text, then the clipboard as it was. The text is marked transient, so clipboard
    /// managers that follow the nspasteboard.org convention do not keep it.
    static func paste(_ text: String) {
        let pb = NSPasteboard.general
        let saved: [NSPasteboardItem] = (pb.pasteboardItems ?? []).map { item in
            let copy = NSPasteboardItem()
            for type in item.types {
                if let data = item.data(forType: type) { copy.setData(data, forType: type) }
            }
            return copy
        }
        pb.clearContents()
        pb.setString(text, forType: .string)
        pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.TransientType"))
        pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.AutoGeneratedType"))
        let ours = pb.changeCount
        let source = CGEventSource(stateID: .hidSystemState)
        let v = CGKeyCode(kVK_ANSI_V)
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: source, virtualKey: v, keyDown: down)
            event?.flags = .maskCommand
            event?.post(tap: .cghidEventTap)
        }
        // The app reads the clipboard when it handles ⌘V; give it time before putting it back.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            guard pb.changeCount == ours else { return }  // copied something meanwhile: keep it
            pb.clearContents()
            if !saved.isEmpty { pb.writeObjects(saved) }
        }
    }
}

// MARK: - The microphone

/// The default input while the key is held, converted to 16 kHz mono 16-bit, kept in memory.
/// A new engine for every utterance, and a converter made from each buffer's own format: after
/// the first utterance a reused engine delivered buffers the converter refused, and the engine
/// got an empty file (2026-12-02). Starting an engine took ~0.4 s on the main thread, so a short
/// utterance had no audio at all: now the next engine is made and prepared in advance, and
/// starting and stopping run on a serial queue of their own.
final class MicCapture {
    private let queue = DispatchQueue(label: "parola.dictation.mic")
    private var engine: AVAudioEngine?  // the one recording (queue)
    private var spare: AVAudioEngine?  // the next one, prepared (queue)
    private var spareObserver: NSObjectProtocol?
    private let target = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000,
                                       channels: 1, interleaved: true)!
    private var converter: AVAudioConverter?
    private let lock = NSLock()  // samples, errors and converter: shared with the audio thread
    private var samples: [Int16] = []
    private var errors = 0

    struct NoInput: Error {}

    /// Make the next engine ready, off the main thread. A change of the default input (headphones
    /// in or out, a choice in the settings gear) throws it away and prepares another.
    func prepareSpare() {
        queue.async { self.makeSpare() }
    }

    private func makeSpare() {
        guard spare == nil else { return }
        let e = AVAudioEngine()
        _ = e.inputNode  // creates the input unit on the current default device
        e.prepare()
        spare = e
        spareObserver = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: e, queue: nil
        ) { [weak self] _ in
            self?.queue.async {
                guard let self, self.spare === e else { return }
                self.dropSpare()
                self.makeSpare()
            }
        }
    }

    private func dropSpare() {
        if let spareObserver { NotificationCenter.default.removeObserver(spareObserver) }
        spareObserver = nil
        spare = nil
    }

    /// Starts recording; ``done`` gets the error, if any, the milliseconds it took and the input's
    /// format. ``level`` is called on the audio thread with the dBFS of each buffer.
    func start(level: @escaping (Double) -> Void,
               done: @escaping (Error?, Int, String) -> Void) {
        let asked = Date()
        queue.async {
            self.stopNow()
            let e = self.spare ?? AVAudioEngine()
            self.dropSpare()
            let input = e.inputNode
            let format = input.outputFormat(forBus: 0)
            let description = "\(Int(format.sampleRate)) Hz, \(format.channelCount) ch"
            guard format.sampleRate > 0, format.channelCount > 0 else {
                return done(NoInput(), 0, description)
            }
            self.lock.lock()
            self.samples.removeAll(keepingCapacity: true)
            self.errors = 0
            self.converter = nil
            self.lock.unlock()
            input.installTap(onBus: 0, bufferSize: 1024, format: nil) { buffer, _ in
                self.consume(buffer, level: level)  // the capture lives as long as the app
            }
            do {
                try e.start()
            } catch {
                input.removeTap(onBus: 0)
                return done(error, 0, description)
            }
            self.engine = e
            done(nil, Int(Date().timeIntervalSince(asked) * 1000), description)
        }
    }

    /// Stops after any pending start; ``done`` gets the wav, the seconds of audio and the
    /// buffers the converter refused. Then the next engine is prepared.
    func stop(done: @escaping (Data, Double, Int) -> Void) {
        queue.async {
            let (pcm, errors) = self.stopNow()
            done(Self.wav(pcm, rate: 16_000), Double(pcm.count) / 16_000, errors)
            self.makeSpare()
        }
    }

    @discardableResult
    private func stopNow() -> ([Int16], Int) {
        if let engine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        engine = nil
        lock.lock()
        defer { lock.unlock() }
        let pcm = samples
        let errors = self.errors
        samples.removeAll()
        converter = nil
        return (pcm, errors)
    }

    private func consume(_ buffer: AVAudioPCMBuffer, level: (Double) -> Void) {
        lock.lock()
        defer { lock.unlock() }
        if converter == nil || converter?.inputFormat != buffer.format {
            converter = AVAudioConverter(from: buffer.format, to: target)
        }
        guard let converter else {
            errors += 1
            return
        }
        let ratio = target.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return }
        var fed = false
        var error: NSError?
        // .noDataNow, not end of stream: the converter keeps its state between buffers.
        converter.convert(to: out, error: &error) { _, status in
            if fed {
                status.pointee = .noDataNow
                return nil
            }
            fed = true
            status.pointee = .haveData
            return buffer
        }
        guard error == nil, let channel = out.int16ChannelData?[0] else {
            errors += 1
            return
        }
        let chunk = UnsafeBufferPointer(start: channel, count: Int(out.frameLength))
        var peak: Int16 = 0
        for s in chunk { peak = max(peak, s == Int16.min ? Int16.max : abs(s)) }
        samples.append(contentsOf: chunk)
        let db = peak > 0 ? 20 * log10(Double(peak) / Double(Int16.max)) : -60
        level(max(-60, db))
    }

    static func wav(_ pcm: [Int16], rate: UInt32) -> Data {
        var d = Data()
        func u32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        func u16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        let bytes = UInt32(pcm.count * 2)
        d.append(contentsOf: Array("RIFF".utf8)); u32(36 + bytes)
        d.append(contentsOf: Array("WAVE".utf8))
        d.append(contentsOf: Array("fmt ".utf8)); u32(16); u16(1); u16(1); u32(rate); u32(rate * 2)
        u16(2); u16(16)
        d.append(contentsOf: Array("data".utf8)); u32(bytes)
        pcm.withUnsafeBytes { d.append(contentsOf: $0) }
        return d
    }
}

// MARK: - The log

/// ~/Library/Logs/P.A.R.O.L.A./dictation.log: what the key, the microphone and the engine did,
/// to understand a dictation that did not work. Never the audio or the text, only sizes and times.
enum DictationLog {
    private static let url: URL = {
        let folder = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/P.A.R.O.L.A.", isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return folder.appendingPathComponent("dictation.log")
    }()
    private static let stamp: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd HH:mm:ss.SSS"
        return f
    }()

    static func write(_ line: String) {
        let text = "\(stamp.string(from: Date())) \(line)\n"
        if let handle = try? FileHandle(forWritingTo: url) {
            handle.seekToEndOfFile()
            handle.write(text.data(using: .utf8)!)
            try? handle.close()
        } else {
            try? text.data(using: .utf8)!.write(to: url)
        }
    }
}

// MARK: - The indicator

/// A small pill at the bottom of the screen where the mouse is: listening, transcribing, or a
/// short message. It never takes the focus and lets clicks through.
@MainActor
final class DictationIndicator {
    private let controller: DictationController
    private var panel: RecorderPanel?

    init(controller: DictationController) {
        self.controller = controller
    }

    func show() {
        let panel = self.panel ?? make()
        self.panel = panel
        place(panel)
        panel.orderFrontRegardless()
    }

    func hide() {
        panel?.orderOut(nil)
    }

    private func make() -> RecorderPanel {
        let panel = RecorderPanel(contentRect: NSRect(x: 0, y: 0, width: 200, height: 36),
                                  styleMask: [.borderless, .nonactivatingPanel],
                                  backing: .buffered, defer: false)
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true
        panel.contentView = NSHostingView(rootView: DictationPill(controller: controller))
        return panel
    }

    private func place(_ panel: NSPanel) {
        let mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) } ?? NSScreen.main
        guard let area = screen?.visibleFrame else { return }
        let size = NSSize(width: 360, height: 36)
        panel.setFrame(NSRect(x: area.midX - size.width / 2, y: area.minY + 48,
                              width: size.width, height: size.height), display: true)
    }
}

struct DictationPill: View {
    @ObservedObject var controller: DictationController

    var body: some View {
        HStack(spacing: 8) {
            switch controller.phase {
            case .listening:
                Circle().fill(Color.red).frame(width: 8, height: 8)
                Text("Ascolto").foregroundStyle(.white)
                meter
            case .transcribing:
                ProgressView().controlSize(.small).tint(.white)
                Text("Trascrivo…").foregroundStyle(.white)
            case .message(let text):
                Text(text).foregroundStyle(.white).lineLimit(1)
            case .idle:
                EmptyView()
            }
        }
        .font(.system(size: 13, weight: .medium))
        .padding(.horizontal, 14)
        .frame(height: 32)
        .background(Capsule().fill(Color.black.opacity(0.88)))
        .overlay(Capsule().strokeBorder(Color.white.opacity(0.12)))
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var meter: some View {
        let value = max(0, min(1, (controller.level + 60) / 60))
        return ZStack(alignment: .leading) {
            Capsule().fill(Color.white.opacity(0.15))
            Capsule().fill(Color.white.opacity(0.8)).frame(width: 44 * value)
        }
        .frame(width: 44, height: 3)
    }
}

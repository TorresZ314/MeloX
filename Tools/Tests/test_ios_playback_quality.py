"""Exercise iOS quality selection and source resolution without network or audio hardware."""

from pathlib import Path
import subprocess
import tempfile
import unittest

if __package__:
    from .test_playback_song_switch import ROOT, method
else:
    from test_playback_song_switch import ROOT, method


FIXTURE = r"""
import Foundation

enum L10n {
    static func string(_ key: String) -> String { key }
    static func format(_ key: String, _ args: CVarArg...) -> String { key }
}
// API_ERROR
enum LocalMusicLibrary { static let identifiers = -100..<0 }
enum ScenePhase { case active, inactive, background }
@MainActor final class PlaybackLifecycle {
    final class Player {
        var refreshes = 0
        func refreshNeteaseOnReturn() async { refreshes += 1 }
    }
    let player = Player()
    var foregroundPlaybackRefresh: Task<Void, Never>?
    var lastPlaybackScenePhase: ScenePhase?
    // SCENE_UPDATE
    // SCENE_TRANSITION
    func check(_ phases: [ScenePhase], refreshAt expected: [Int]) {
        let refreshed = phases.indices.filter { didReturnFromBackground(entering: phases[$0]) }
        precondition(refreshed == expected, "Unexpected refresh indices: \(refreshed)")
    }
    func checkRapidReturns() async {
        updatePlaybackScenePhase(.active)
        updatePlaybackScenePhase(.inactive)
        updatePlaybackScenePhase(.active)
        precondition(foregroundPlaybackRefresh == nil)
        updatePlaybackScenePhase(.background)
        updatePlaybackScenePhase(.active)
        guard let first = foregroundPlaybackRefresh else { fatalError("Missing first refresh") }
        updatePlaybackScenePhase(.inactive)
        precondition(!first.isCancelled)
        updatePlaybackScenePhase(.background)
        precondition(first.isCancelled && foregroundPlaybackRefresh == nil)
        updatePlaybackScenePhase(.active)
        guard let second = foregroundPlaybackRefresh else { fatalError("Missing second refresh") }
        await first.value
        await second.value
        precondition(!second.isCancelled && player.refreshes == 1)
    }
}
struct Song {
    var id = 7
    var audioAvailability = SongAudioAvailability.unknown
    var musicSource: String?
    var isPodcastProgram = false
}
struct LocalMusicFolderAccess: Equatable, Sendable {}
final class DownloadStore {
    var source: PlaybackSource?
    private(set) var calls: [Int] = []
    func localPlaybackSource(songID: Int) -> PlaybackSource? {
        calls.append(songID)
        return source
    }
}
@MainActor final class MusicSourceLibrary {
    static let shared = MusicSourceLibrary()
    var results: [Result<PlaybackSource?, Error>] = []
    var calls: [(Int, MusicQuality)] = []
    var beforeResponse: (() -> Void)?
    func fullQQPlaybackSource(for song: Song, quality: MusicQuality) async throws -> PlaybackSource? {
        precondition(!results.isEmpty, "Unexpected request to the independent source")
        calls.append((song.id, quality))
        beforeResponse?()
        return try results.removeFirst().get()
    }
}
final class Settings {
    var quality = MusicQuality.high
    var cellularQuality = MusicQuality.standard
}
@MainActor final class NeteaseAPI {
    let settings: Settings
    init(_ settings: Settings) { self.settings = settings }
    var isCellularData = false
    var playbackQuality: MusicQuality { isCellularData ? settings.cellularQuality : settings.quality }
    var calls: [(Int, MusicQuality, SongAudioAvailability, Bool)] = []
    var results: [Result<PlaybackSource, Error>] = []
    var beforeResponse: (() -> Void)?
    func playbackSource(id: Int, quality: MusicQuality, availability: SongAudioAvailability,
                        allowsAnonymousFallback: Bool) async throws -> PlaybackSource {
        precondition(!results.isEmpty, "Unexpected NetEase request")
        precondition(!allowsAnonymousFallback, "Routing needs a verified response")
        calls.append((id, quality, availability, allowsAnonymousFallback))
        beforeResponse?()
        return try results.removeFirst().get()
    }
}

@MainActor final class Store {
    let settings = Settings()
    lazy var api = NeteaseAPI(settings)
    struct Engine { var currentPlaybackTime: TimeInterval? = 29.5 }
    var engine = Engine()
    let downloads = DownloadStore()
    var currentSong: Song? = Song()
    var currentSongAudioAvailability = SongAudioAvailability.unknown
    var isResolvingCurrentSongAudioAvailability = false
    var effectivePlaybackQuality: MusicQuality? = .high
    var isLoading = false
    var isPlaying = false
    var currentLoadShouldAutoplay = false
    var isUsingDownloadedSource = false
    var loadGeneration = 1
    var seekRevision = 0
    var position = 33.0
    func estimatedProgress() -> TimeInterval { position }

    struct Load: Equatable {
        let autoplay: Bool
        let startAt: TimeInterval
        let quality: MusicQuality?
    }
    var loads: [Load] = []
    var didLoad: (() -> Void)?
    func loadCurrentSong(autoplay: Bool, startAt: TimeInterval, requestedQuality: MusicQuality?) async {
        loads.append(Load(autoplay: autoplay, startAt: startAt, quality: requestedQuality))
        didLoad?()
    }
    func selectAndWait(_ quality: MusicQuality) async {
        await withCheckedContinuation { continuation in
            didLoad = { continuation.resume() }
            selectPlaybackQuality(quality)
        }
        didLoad = nil
    }
    func resolve(_ quality: MusicQuality?, detail: Song? = nil) async throws -> PlaybackSource {
        try await playbackSourceRetryingTransientFailure(
            for: currentSong!, cachedDetailedSong: detail, generation: loadGeneration,
            requestedQuality: quality
        )
    }
    // METHODS
}

@main enum Regression {
    static func source(_ platform: PlaybackSource.Platform, _ quality: MusicQuality?,
                       preview: Bool = false, reportedLevel: String? = nil) -> PlaybackSource {
        let url = platform == .local ? URL(fileURLWithPath: "/fixture.mp3")
                                     : URL(string: "https://fixture.invalid/audio")!
        return PlaybackSource(url: url, bitrate: nil, format: nil, quality: quality,
                              platform: platform, isPreview: preview, reportedLevel: reportedLevel)
    }

    @MainActor static func expectRoute(
        _ responses: [Result<PlaybackSource, Error>],
        qq: [Result<PlaybackSource?, Error>] = [],
        download: PlaybackSource? = nil, song: Song = Song(), to expected: PlaybackSource
    ) async throws {
        let store = Store()
        store.currentSong = song
        store.downloads.source = download
        store.api.results = responses
        let library = MusicSourceLibrary.shared
        library.calls.removeAll()
        library.results = qq
        library.beforeResponse = {
            precondition(store.api.results.isEmpty, "Alternate source queried before NetEase finished")
        }
        defer { library.beforeResponse = nil }
        let played = try await store.resolve(.lossless)
        precondition(played == expected && store.isUsingDownloadedSource == expected.url.isFileURL)
        precondition(store.api.results.isEmpty && library.results.isEmpty, "Wrong order or attempt count")
        precondition(store.api.calls.allSatisfy { $0.0 == song.id && $0.1 == .lossless })
        precondition(library.calls.allSatisfy { $0.0 == song.id && $0.1 == .lossless })
        precondition(store.downloads.calls == (expected.url.isFileURL ? [song.id] : []))
    }

    @MainActor static func testRoutes() async throws {
        let full = source(.netease, .high)
        let preview = source(.netease, .standard, preview: true)
        let authorizedQQ = source(.qqMusic, .high)
        var qqAfterPreview = authorizedQQ
        qqAfterPreview.hasNeteasePreview = true
        let local = source(.local, .lossless)
        let noURL = Result<PlaybackSource, Error>.failure(APIError.noPlayableSource)
        let denied = APIError.server(statusCode: 451, message: "fixture region")
        try await expectRoute([.success(full)], download: local, to: full)
        try await expectRoute([.failure(URLError(.timedOut)), .success(full)], to: full)
        try await expectRoute([.success(preview)], qq: [.success(authorizedQQ)], to: qqAfterPreview)
        try await expectRoute([.success(preview)], qq: [.success(nil)], to: preview)
        try await expectRoute([.success(preview)], qq: [.failure(URLError(.timedOut))], to: preview)
        try await expectRoute([noURL, noURL, noURL], qq: [.success(authorizedQQ)], to: authorizedQQ)
        try await expectRoute([.failure(denied)], qq: [.success(authorizedQQ)], to: authorizedQQ)
        let regionMessage = APIError.server(statusCode: 403, message: "Not available in your country")
        try await expectRoute([.failure(regionMessage)], qq: [.success(authorizedQQ)], to: authorizedQQ)
        try await expectRoute([.success(preview)], song: Song(isPodcastProgram: true), to: preview)
        try await expectRoute([.failure(URLError(.notConnectedToInternet))], download: local, to: local)

        let store = Store()
        let library = MusicSourceLibrary.shared
        store.api.results = [noURL, noURL, noURL]
        library.results = [.success(nil)]
        do {
            _ = try await store.resolve(.lossless)
            fatalError("No source must preserve the original NetEase error")
        } catch APIError.noPlayableSource {}
        precondition(store.api.results.isEmpty && library.results.isEmpty)

        store.api.results = [.failure(denied)]
        library.results = [.failure(URLError(.timedOut))]
        do {
            _ = try await store.resolve(.lossless)
            fatalError("An unavailable alternate must preserve the original region error")
        } catch APIError.server(let code, let message) {
            precondition(code == 451 && message == "fixture region")
        }
        precondition(store.api.results.isEmpty && library.results.isEmpty)

        store.api.results = [.failure(APIError.notLoggedIn)]
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Authentication errors must propagate")
        } catch APIError.notLoggedIn {}
        store.api.results = [.failure(APIError.server(statusCode: 403, message: "Forbidden"))]
        do {
            _ = try await store.resolve(.lossless)
            fatalError("An unrelated forbidden response must not trigger an alternate request")
        } catch APIError.server(let code, let message) {
            precondition(code == 403 && message == "Forbidden")
        }
        store.api.results = [.failure(URLError(.notConnectedToInternet))]
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Offline without a local file must report the transport error")
        } catch let error as URLError {
            precondition(error.code == .notConnectedToInternet)
        }

        let cancelled = Task { @MainActor in try await store.resolve(.lossless) }
        cancelled.cancel()
        do {
            _ = try await cancelled.value
            fatalError("Cancelled selection must not request any audio")
        } catch is CancellationError {}
        store.api.results = [.failure(URLError(.cancelled))]
        do {
            _ = try await store.resolve(.lossless)
            fatalError("A cancelled request must not select another source")
        } catch is CancellationError {}
        store.api.results = [.success(preview)]
        library.results = [.failure(CancellationError())]
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Cancellation during alternate resolution must not start the preview")
        } catch is CancellationError {}
        store.api.results = [.success(preview)]
        library.results = [.success(authorizedQQ)]
        library.beforeResponse = { store.loadGeneration += 1 }
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Superseded alternate source must not start")
        } catch is CancellationError {}
        library.beforeResponse = nil
        store.api.results = [.success(full)]
        store.api.beforeResponse = { store.loadGeneration += 1 }
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Superseded requests must not resume the previous song")
        } catch is CancellationError {}
    }

    @MainActor static func main() async throws {
        PlaybackLifecycle().check([.inactive, .active, .inactive, .active], refreshAt: [])
        PlaybackLifecycle().check([.background, .inactive, .active], refreshAt: [])
        PlaybackLifecycle().check([.active, .inactive, .background, .inactive, .active, .active,
                                   .background, .background, .active], refreshAt: [4, 8])
        await PlaybackLifecycle().checkRapidReturns()
        try await testRoutes()
        let store = Store()
        let detailed = try JSONDecoder().decode(SongAudioAvailability.self, from: Data(#"{"h":{"br":320000}}"#.utf8))
        store.api.results = [.success(source(.netease, .high))]
        let streamed = try await store.resolve(.lossless, detail: Song(audioAvailability: detailed))
        precondition(streamed.quality == .high && store.api.calls[0].2 == detailed)
        // A playlist row can contain just one quality even when other tiers exist.
        store.currentSong?.audioAvailability = detailed
        store.api.results = [.success(source(.netease, nil))]
        let unreported = try await store.resolve(.lossless)
        precondition(unreported.qualityTitle == nil && store.api.calls.last?.2 == .unknown)
        store.api.results = [.success(source(.netease, nil, reportedLevel: "future-level"))]
        let newTier = try await store.resolve(.lossless)
        precondition(newTier.quality == nil && newTier.qualityTitle == "future-level")
        precondition(source(.netease, .high, reportedLevel: "exhigh").qualityTitle == MusicQuality.high.title)

        let controls = Store()
        precondition(controls.availablePlaybackQualities == MusicQuality.allCases)
        controls.currentSongAudioAvailability = detailed
        precondition(controls.availablePlaybackQualities == [.high])
        controls.selectPlaybackQuality(.lossless, forCellularData: true)
        precondition(controls.settings.cellularQuality == .lossless && controls.settings.quality == .high)
        precondition(controls.seekRevision == 0 && controls.loads.isEmpty)
        await controls.selectAndWait(.lossless)
        precondition(controls.loads == [.init(autoplay: false, startAt: 29.5, quality: .lossless)])

        // Repeat the active preference when its actual rendition had fallen back.
        controls.isPlaying = true
        controls.engine.currentPlaybackTime = nil
        await controls.selectAndWait(.lossless)
        precondition(controls.loads.last == .init(autoplay: true, startAt: 33, quality: .lossless))
        controls.effectivePlaybackQuality = .lossless
        let revision = controls.seekRevision
        controls.selectPlaybackQuality(.lossless)
        precondition(controls.seekRevision == revision && controls.loads.count == 2)
        controls.currentSong = Song(id: -5)
        controls.selectPlaybackQuality(.standard)
        precondition(controls.seekRevision == revision && controls.availablePlaybackQualities.isEmpty)
        controls.currentSong = Song(musicSource: "plugin")
        controls.selectPlaybackQuality(.high)
        precondition(controls.seekRevision == revision && controls.availablePlaybackQualities.isEmpty)
        print("PASS: iOS quality selection, NetEase retry, preview, QQ, offline, cancellation and resume")
    }
}
"""


class PlaybackQualityTests(unittest.TestCase):
    def test_source_and_controls(self):
        source = (ROOT / "MeloX/Core/Playback/Session/PlayerStore.swift").read_text()
        signatures = (
            "var supportsStreamingQualitySelection:",
            "var availablePlaybackQualities:",
            "func selectPlaybackQuality(",
            "private func playbackSourceRetryingTransientFailure(",
        )
        swift = FIXTURE.replace("// METHODS", "\n".join(method(source, sig) for sig in signatures))
        api = (ROOT / "MeloX/Core/Networking/NeteaseAPI.swift").read_text()
        swift = swift.replace("// API_ERROR", method(api, "enum APIError:"))
        app = (ROOT / "MeloX/App/MeloXApp.swift").read_text()
        swift = swift.replace("// SCENE_UPDATE", method(app, "private func updatePlaybackScenePhase("))
        swift = swift.replace("// SCENE_TRANSITION", method(app, "private func didReturnFromBackground("))
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "Fixture.swift"
            fixture.write_text(swift)
            executable = Path(tmp) / "quality_checks"
            subprocess.run(
                ["swiftc", "-parse-as-library", str(fixture),
                 str(ROOT / "MeloX/Core/Networking/NeteaseAPI+PlaybackFallback.swift"),
                 str(ROOT / "MeloX/Core/Playback/Queue/PlaybackSource.swift"),
                 str(ROOT / "MeloX/Core/Settings/Playback/MusicQuality.swift"),
                 str(ROOT / "MeloX/Core/Models/Music/SongAudioAvailability.swift"),
                 "-o", str(executable)], check=True,
            )
            subprocess.run([str(executable)], check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()

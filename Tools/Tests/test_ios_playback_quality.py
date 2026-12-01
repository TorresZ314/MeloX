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

enum L10n { static func string(_ key: String) -> String { key } }
enum APIError: Error {
    case noPlayableSource, emptyResponse, invalidResponse, requestEncoding, notLoggedIn
    case server(Int, String)
}
enum LocalMusicLibrary { static let identifiers = -100..<0 }
struct Song {
    var id = 7
    var audioAvailability = SongAudioAvailability.unknown
    var musicSource: String?
}
struct PlaybackSource: Equatable { let quality: MusicQuality? }
struct Downloads {
    var source: PlaybackSource?
    func localPlaybackSource(songID: Int) -> PlaybackSource? { source }
}
final class Settings {
    var quality = MusicQuality.high
    var cellularQuality = MusicQuality.standard
}
@MainActor final class API {
    let settings: Settings
    init(_ settings: Settings) { self.settings = settings }
    var isCellularData = false
    var playbackQuality: MusicQuality { isCellularData ? settings.cellularQuality : settings.quality }
    var calls: [(Int, MusicQuality, SongAudioAvailability, Bool)] = []
    var result: Result<PlaybackSource, Error> = .success(PlaybackSource(quality: .high))
    var beforeResponse: (() -> Void)?
    func playbackSource(id: Int, quality: MusicQuality, availability: SongAudioAvailability,
                        allowsAnonymousFallback: Bool) async throws -> PlaybackSource {
        calls.append((id, quality, availability, allowsAnonymousFallback))
        beforeResponse?()
        return try result.get()
    }
}

@MainActor final class Store {
    let settings = Settings()
    lazy var api = API(settings)
    struct Engine { var currentPlaybackTime: TimeInterval? = 29.5 }
    var engine = Engine()
    var downloads = Downloads()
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
    @MainActor static func main() async throws {
        let store = Store()
        let low = PlaybackSource(quality: .standard)
        let high = PlaybackSource(quality: .high)
        let unknown = PlaybackSource(quality: nil)
        store.downloads.source = low

        let normal = try await store.resolve(nil)
        let same = try await store.resolve(.standard)
        precondition(normal == low && same == low && store.isUsingDownloadedSource)
        precondition(store.api.calls.isEmpty)
        let cancelled = Task { @MainActor in try await store.resolve(.standard) }
        cancelled.cancel()
        do {
            _ = try await cancelled.value
            fatalError("Cancelled selection must not start the matching download")
        } catch is CancellationError {}

        // Server may return a lower quality or omit its quality metadata.
        let detailed = try JSONDecoder().decode(SongAudioAvailability.self, from: Data(#"{"h":{"br":320000}}"#.utf8))
        store.api.result = .success(high)
        let streamed = try await store.resolve(.lossless, detail: Song(audioAvailability: detailed))
        precondition(streamed == high && !store.isUsingDownloadedSource)
        precondition(store.api.calls.count == 1)
        let request = store.api.calls[0]
        precondition(request.0 == 7 && request.1 == .lossless && request.2 == detailed && !request.3)
        // A playlist row can contain just one quality even when other tiers exist.
        store.currentSong?.audioAvailability = detailed
        store.api.result = .success(unknown)
        store.downloads.source = unknown
        let unreported = try await store.resolve(.lossless)
        precondition(unreported.quality == nil && !store.isUsingDownloadedSource)
        precondition(store.api.calls.last?.2 == .unknown)

        store.downloads.source = low
        store.api.result = .failure(APIError.notLoggedIn)
        let offline = try await store.resolve(.lossless)
        precondition(offline == low && store.isUsingDownloadedSource)
        store.downloads.source = nil
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Failed request without a download must propagate")
        } catch APIError.notLoggedIn {}
        precondition(store.api.calls.last?.3 == true)
        store.downloads.source = low
        store.api.result = .failure(CancellationError())
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Cancelled request must not fall back to a download")
        } catch is CancellationError {}
        store.api.result = .failure(APIError.notLoggedIn)
        store.api.beforeResponse = { store.loadGeneration += 1 }
        do {
            _ = try await store.resolve(.lossless)
            fatalError("Superseded requests must not resume the previous song")
        } catch is CancellationError {}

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
        print("PASS: iOS quality selection, explicit source requests, fallback, cancellation and resume")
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
            "private static func isRetryablePlaybackSourceError(",
        )
        swift = FIXTURE.replace("// METHODS", "\n".join(method(source, sig) for sig in signatures))
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "Fixture.swift"
            fixture.write_text(swift)
            executable = Path(tmp) / "quality_checks"
            subprocess.run(
                ["swiftc", "-parse-as-library", str(fixture),
                 str(ROOT / "MeloX/Core/Settings/Playback/MusicQuality.swift"),
                 str(ROOT / "MeloX/Core/Models/Music/SongAudioAvailability.swift"),
                 "-o", str(executable)], check=True,
            )
            subprocess.run([str(executable)], check=True, timeout=15)


if __name__ == "__main__":
    unittest.main()

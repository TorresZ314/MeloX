"""Compile the iOS foreground refresh against a controllable playback engine and resolver."""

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
struct LocalMusicFolderAccess: Equatable, Sendable {}
enum LocalMusicLibrary { static let identifiers = -100..<0 }
struct Song {
    var id = 7
    var musicSource: String?
    var isPodcastProgram = false
    var audioAvailability = SongAudioAvailability.unknown
}
final class DownloadStore {}
@MainActor final class API {
    var playbackQuality = MusicQuality.lossless
    var result: Result<PlaybackSource, Error>?
    var beforeResponse: (() -> Void)?
    var calls: [Int] = []

    func playableSource(for song: Song, quality: MusicQuality, availability: SongAudioAvailability,
                        downloads: DownloadStore, checkCurrent: () throws -> Void) async throws -> PlaybackSource {
        try Task.checkCancellation()
        try checkCurrent()
        calls.append(song.id)
        guard let result else { fatalError("Unexpected resolver call") }
        beforeResponse?()
        try Task.checkCancellation()
        try checkCurrent()
        return try result.get()
    }
}

@MainActor final class Store {
    let api = API()
    let downloads = DownloadStore()
    struct Engine { var currentPlaybackTime: TimeInterval? = 11; var hasCurrentItem = true }
    var engine = Engine()
    var loadGeneration = 1
    var currentSong: Song? = Song()
    var currentPlaybackSource: PlaybackSource?
    var playbackIssue: String?
    var isLoading = false
    var isResolvingSource = false
    var isPlaying = false
    var currentLoadShouldAutoplay = false
    var isUsingDownloadedSource = false
    var detailedPlaybackSongs: [Int: Song] = [:]
    var currentSongAudioAvailability = SongAudioAvailability.unknown
    var position: Double = 14
    func estimatedProgress() -> TimeInterval { position }

    struct Load { let autoplay: Bool; let position: TimeInterval; let source: PlaybackSource? }
    var loads: [Load] = []
    func loadCurrentSong(autoplay: Bool, startAt: TimeInterval, preparedSource: PlaybackSource? = nil) async {
        loads.append(Load(autoplay: autoplay, position: startAt, source: preparedSource))
    }
    // METHODS
}

@main enum Checks {
    static func source(_ platform: PlaybackSource.Platform, _ quality: MusicQuality? = .lossless,
                       preview: Bool = false, url: String = "old", level: String? = nil) -> PlaybackSource {
        PlaybackSource(url: URL(string: "https://fixture.invalid/" + url)!, bitrate: nil, format: nil,
                       quality: quality, platform: platform, isPreview: preview, reportedLevel: level)
    }

    @MainActor static func main() async {
        let store = Store()
        let playing = source(.netease)
        store.currentPlaybackSource = playing
        store.isPlaying = true
        store.api.result = .success(source(.netease, url: "renewed"))
        await store.refreshNeteaseOnReturn()
        precondition(store.api.calls == [7] && store.loads.isEmpty, "Do not interrupt unchanged playback")

        let qq = source(.qqMusic, .high)
        store.currentPlaybackSource = qq
        var refreshedQQ = source(.qqMusic, .high, url: "renewed-qq")
        refreshedQQ.hasNeteasePreview = true
        store.api.result = .success(refreshedQQ)
        await store.refreshNeteaseOnReturn()
        precondition(store.loads.isEmpty && store.currentPlaybackSource?.url == qq.url)
        precondition(store.currentPlaybackSource?.hasNeteasePreview == true,
                     "Update the alternate-service preview flag without changing the playing URL")
        store.api.result = .success(qq)
        await store.refreshNeteaseOnReturn()
        precondition(store.currentPlaybackSource?.hasNeteasePreview == false && store.loads.isEmpty)
        store.api.result = .success(playing)
        store.api.beforeResponse = {
            store.engine.currentPlaybackTime = 47.75
            store.isPlaying = false
            store.currentLoadShouldAutoplay = false
        }
        await store.refreshNeteaseOnReturn()
        precondition(store.loads.count == 1 && store.loads[0].source == playing)
        precondition(!store.loads[0].autoplay && store.loads[0].position == 47.75,
                     "Respect a pause and the latest clock after resolution")

        store.api.beforeResponse = nil
        store.engine.currentPlaybackTime = nil
        store.isPlaying = true
        store.currentLoadShouldAutoplay = true
        store.currentPlaybackSource = source(.netease, preview: true)
        await store.refreshNeteaseOnReturn()
        precondition(store.loads.count == 2 && store.loads[1].autoplay && store.loads[1].position == 14,
                     "An upgraded preview resumes at the timeline position")

        store.currentPlaybackSource = source(.netease, nil, level: "old-tier")
        store.api.result = .success(source(.netease, nil, level: "new-tier"))
        await store.refreshNeteaseOnReturn()
        precondition(store.loads.count == 3, "Recognize a change in a server-reported tier")

        let excluded = Store()
        excluded.currentPlaybackSource = playing
        for item in [nil, Song(id: -3), Song(musicSource: "plugin"), Song(isPodcastProgram: true)] as [Song?] {
            excluded.currentSong = item
            await excluded.refreshNeteaseOnReturn()
        }
        precondition(excluded.api.calls.isEmpty && excluded.loads.isEmpty)
        excluded.currentSong = Song()
        excluded.isResolvingSource = true
        excluded.currentLoadShouldAutoplay = true
        await excluded.refreshNeteaseOnReturn()
        precondition(excluded.api.calls.isEmpty && excluded.loads.count == 1)
        precondition(excluded.loads[0].source == nil && excluded.loads[0].autoplay &&
                     excluded.loads[0].position == excluded.position,
                     "Restart an unresolved song with a fresh generation and the existing intent")
        await Task { @MainActor in
            withUnsafeCurrentTask { $0?.cancel() }
            await excluded.refreshNeteaseOnReturn()
        }.value
        precondition(excluded.loads.count == 1, "A cancelled foreground entry cannot unload a pending song")

        let failed = Store()
        failed.currentPlaybackSource = qq
        failed.api.result = .failure(URLError(.notConnectedToInternet))
        await failed.refreshNeteaseOnReturn()
        precondition(failed.loads.isEmpty && failed.currentPlaybackSource == qq)

        let superseded = Store()
        superseded.currentPlaybackSource = qq
        superseded.api.result = .success(playing)
        superseded.api.beforeResponse = {
            superseded.loadGeneration += 1
            superseded.currentSong = Song(id: 42)
        }
        await superseded.refreshNeteaseOnReturn()
        precondition(superseded.loads.isEmpty, "An old request cannot replace the newly selected song")

        let cancelled = Store()
        cancelled.currentPlaybackSource = qq
        cancelled.api.result = .success(playing)
        cancelled.api.beforeResponse = { withUnsafeCurrentTask { $0?.cancel() } }
        await Task { @MainActor in await cancelled.refreshNeteaseOnReturn() }.value
        precondition(cancelled.loads.isEmpty, "Leaving the foreground cannot start a stale source")

        let recover = Store()
        recover.playbackIssue = "prior failure"
        recover.api.result = .success(playing)
        await recover.refreshNeteaseOnReturn()
        precondition(recover.loads.count == 1 && recover.loads[0].source == playing)
        print("Foreground playback checks passed")
    }
}
"""


class ForegroundPlaybackTests(unittest.TestCase):
    def test_refresh_reuses_or_replaces_eligible_sources(self):
        store = (ROOT / "MeloX/Core/Playback/Session/PlayerStore.swift").read_text()
        signatures = ("var supportsStreamingQualitySelection:", "func refreshNeteaseOnReturn(",
                      "private func playbackSourceRetryingTransientFailure(")
        checks = FIXTURE.replace("// METHODS", "\n".join(method(store, name) for name in signatures))
        with tempfile.TemporaryDirectory() as directory:
            swift = Path(directory) / "Checks.swift"
            swift.write_text(checks)
            executable = Path(directory) / "foreground-checks"
            subprocess.run([
                "swiftc", "-parse-as-library", str(swift),
                str(ROOT / "MeloX/Core/Playback/Queue/PlaybackSource.swift"),
                str(ROOT / "MeloX/Core/Settings/Playback/MusicQuality.swift"),
                str(ROOT / "MeloX/Core/Models/Music/SongAudioAvailability.swift"),
                "-o", str(executable),
            ], check=True)
            subprocess.run([str(executable)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()

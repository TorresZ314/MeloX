// From the repository root, compile this file together with
// MeloX/Core/Playback/Queue/PlaybackPersistence.swift using swiftc -parse-as-library.
import Foundation

// The persistence contract only requires an encodable song with a stable ID.
struct Song: Codable {
    let id: Int
}

@main
struct PlaybackPersistenceChecks {
    @MainActor
    static func main() throws {
        let suite = "MeloX.PlaybackPersistenceChecks.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let storage = PlaybackPersistence(defaults: defaults)
        let snapshotKey = "player.playbackSnapshot"
        let progressKey = "player.playbackProgress"

        let legacy = Data("""
            {"queue":[{"id":7},{"id":7},{"id":9}],"currentIndex":1,"progress":22.25,
             "repeatMode":"all","isShuffled":true,"shuffledOrder":[1,2,0],"volume":0.4}
            """.utf8)
        defaults.set(legacy, forKey: snapshotKey)
        let restored = storage.load()!
        precondition(restored.progress == 22.25 && restored.shuffledOrder == [1, 2, 0])
        precondition(restored.volume == 0.4 && restored.autoMixEnabled == nil)

        storage.save(restored)
        let baseline = defaults.data(forKey: snapshotKey)!
        for second in 23...180 {
            storage.saveProgress(Double(second), index: 1, songID: 7)
        }
        storage.saveProgress(12.75, index: 1, songID: 7) // Backward seek, including fractions.
        storage.saveProgress(99, index: 0, songID: 7) // Duplicate song at another index.
        storage.saveProgress(99, index: 1, songID: 9)
        precondition(defaults.data(forKey: snapshotKey) == baseline)
        let previousCheckpoint = defaults.data(forKey: progressKey)!
        let reopened = PlaybackPersistence(defaults: defaults).load()!
        precondition(reopened.currentIndex == 1 && reopened.progress == 12.75)
        precondition(reopened.queue.map(\.id) == [7, 7, 9] && reopened.repeatMode == "all")

        // Same song and index in a new queue snapshot must still invalidate old progress.
        var replacement = restored
        replacement.progress = 0
        storage.save(replacement)
        defaults.set(previousCheckpoint, forKey: progressKey)
        precondition(storage.load()?.progress == 0)
        storage.saveProgress(4, index: 1, songID: 7)
        precondition(storage.load()?.progress == 4)
        defaults.set(Data("broken".utf8), forKey: progressKey)
        precondition(storage.load()?.progress == 0)
        storage.clear()
        precondition(storage.load() == nil && defaults.object(forKey: progressKey) == nil)
        print("Playback persistence checks passed")
    }
}

import Foundation

struct PlaybackSnapshot: Codable {
    let queue: [Song]
    let currentIndex: Int
    var progress: TimeInterval
    let repeatMode: String
    let isShuffled: Bool
    let shuffledOrder: [Int]
    let volume: Double
    let historySourceID: Int?
    let heartModeEnabled: Bool?
    let autoplayEnabled: Bool?
    let autoMixEnabled: Bool?
    let queueModeIndicator: String?
    var revision: UUID?
}

@MainActor
final class PlaybackPersistence {
    private enum Key {
        static let snapshot = "player.playbackSnapshot"
        static let progress = "player.playbackProgress"
    }

    private struct Progress: Codable {
        let revision: UUID
        let index: Int
        let songID: Int
        var seconds: TimeInterval

        init?(snapshot: PlaybackSnapshot) {
            guard let revision = snapshot.revision,
                  snapshot.queue.indices.contains(snapshot.currentIndex) else { return nil }
            self.revision = revision
            index = snapshot.currentIndex
            songID = snapshot.queue[index].id
            seconds = snapshot.progress
        }
    }

    private let defaults: UserDefaults
    private var savedProgress: Progress?

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    func load() -> PlaybackSnapshot? {
        savedProgress = nil
        guard let data = defaults.data(forKey: Key.snapshot),
              var snapshot = try? JSONDecoder().decode(PlaybackSnapshot.self, from: data) else { return nil }
        savedProgress = Progress(snapshot: snapshot)
        if let expected = savedProgress,
           let data = defaults.data(forKey: Key.progress),
           let progress = try? JSONDecoder().decode(Progress.self, from: data),
           progress.revision == expected.revision,
           progress.index == expected.index, progress.songID == expected.songID {
            snapshot.progress = progress.seconds
            savedProgress = progress
        }
        return snapshot
    }

    func save(_ snapshot: PlaybackSnapshot) {
        var snapshot = snapshot
        snapshot.revision = UUID()
        guard let data = try? JSONEncoder().encode(snapshot) else { return }
        // The snapshot contains a starting position; a checkpoint from a previous
        // revision cannot override it if the app exits between these writes.
        defaults.set(data, forKey: Key.snapshot)
        savedProgress = Progress(snapshot: snapshot)
    }

    func saveProgress(_ seconds: TimeInterval, index: Int, songID: Int?) {
        guard var progress = savedProgress,
              progress.index == index, progress.songID == songID,
              progress.seconds != seconds else { return }
        progress.seconds = seconds
        guard let data = try? JSONEncoder().encode(progress) else { return }
        defaults.set(data, forKey: Key.progress)
        savedProgress = progress
    }

    func clear() {
        savedProgress = nil
        defaults.removeObject(forKey: Key.snapshot)
        defaults.removeObject(forKey: Key.progress)
    }
}

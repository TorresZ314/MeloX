import Foundation
import Observation

@MainActor
@Observable
final class MusicSourceLibrary {
    static let shared = MusicSourceLibrary()
    private(set) var packages: [MusicSourcePackage] = []
    private(set) var disabled = Set(UserDefaults.standard.stringArray(forKey: "disabledMusicSources") ?? [])
    private let directory = URL.applicationSupportDirectory.appending(path: "MusicSources")
    private(set) var builtInIDs: Set<String> = []
    #if os(iOS)
    private let bundledQQMusic: MusicSourcePackage?
    #endif

    private init() {
        let bundled = Bundle.main.urls(forResourcesWithExtension: "meisource", subdirectory: nil) ?? []
        let bundledPackages = bundled.compactMap { try? MusicSourcePackage(url: $0) }
        #if os(iOS)
        bundledQQMusic = bundledPackages.first {
            $0.id == "org.meilox.qqmusic" && $0.manifest.providerId == "qqmusic"
        }
        #endif
        packages = bundledPackages
        builtInIDs = Set(packages.map(\.id))
        let files = (try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)) ?? []
        packages += files.filter { $0.pathExtension == "meisource" }.compactMap { try? MusicSourcePackage(url: $0) }
        packages.sort { $0.manifest.name.localizedStandardCompare($1.manifest.name) == .orderedAscending }
    }

    var enabled: [MusicSourcePackage] { packages.filter { !disabled.contains($0.id) } }

    func setEnabled(_ value: Bool, id: String) {
        if value { disabled.remove(id) } else { disabled.insert(id) }
        UserDefaults.standard.set(Array(disabled), forKey: "disabledMusicSources")
    }

    func install(_ package: MusicSourcePackage) throws {
        guard !packages.contains(where: { $0.id == package.id }) else { throw MusicSourceError("ALREADY_INSTALLED") }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try package.data.write(to: file(for: package), options: .atomic)
        packages.append(package)
        setEnabled(true, id: package.id)
    }

    func remove(_ package: MusicSourcePackage) throws {
        try MusicSourceConfiguration.save([:], for: package)
        try FileManager.default.removeItem(at: file(for: package))
        packages.removeAll { $0.id == package.id }
    }

    func search(_ query: String, in id: String) async throws -> [Song] {
        try await search(query, in: package(id: id), limit: 50)
    }

    private func search(_ query: String, in package: MusicSourcePackage, limit: Int) async throws -> [Song] {
        let page = try await MusicSourceOperation.run("catalog.search", parameters: [
            "type": "track", "query": query, "limit": limit, "offset": 0
        ], package: package)
        guard let items = page["items"] as? [[String: Any]] else { throw MusicSourceError("INVALID_RESPONSE") }
        var seen = Set<String>()
        return items.compactMap { item in
            let track = item["track"] as? [String: Any] ?? item
            guard let trackID = track["trackId"] as? String, seen.insert(trackID).inserted,
                  let title = track["title"] as? String else { return nil }
            let ref = MusicSourceTrackID(packageID: package.id, trackID: trackID)
            let names = track["artists"] as? [String] ?? (track["artists"] as? [[String: Any]])?.compactMap { $0["name"] as? String } ?? []
            let album = track["album"] as? String ?? (track["album"] as? [String: Any])?["title"] as? String
            let art = (track["artworkUrl"] as? String).flatMap(URL.init(string:)).flatMap { package.manifest.allows($0) ? $0.absoluteString : nil }
            #if os(iOS)
            let version = (track["version"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            let aliases = package.digest == bundledQQMusic?.digest && !version.isEmpty ? [version] : []
            #else
            let aliases: [String] = []
            #endif
            return Song(id: ref.songID, name: title, artists: names.map { Artist(id: ref.songID, name: $0) },
                        album: Album(id: ref.songID, name: album ?? "", picURL: art),
                        durationMS: track["durationMs"] as? Int ?? 0, aliases: aliases, musicSource: ref)
        }
    }

    func resolve(_ ref: MusicSourceTrackID) async throws -> PlaybackSource {
        let package = try package(id: ref.packageID)
        let response = try await MusicSourceOperation.run("playback.resolve", parameters: [
            "trackId": ref.trackID, "quality": "standard"
        ], package: package)
        #if os(iOS)
        if package.digest == bundledQQMusic?.digest {
            return try fullQQSource(response, from: package, quality: .standard)
        }
        #endif
        guard let uri = response["uri"] as? String else { throw MusicSourceError("UNAVAILABLE") }
        let url: URL
        if uri.hasPrefix("asset://") { url = try package.asset(uri) }
        else if let remote = URL(string: uri), package.manifest.allows(remote) { url = remote }
        else { throw MusicSourceError("PERMISSION_DENIED") }
        let headers = response["headers"] as? [String: String] ?? [:]
        #if os(iOS)
        let isPreview = package.id == "org.melox.itunes-previews" || response["isPreview"] as? Bool == true
        return PlaybackSource(url: url, bitrate: nil, format: url.pathExtension, headers: headers, platform: .other, isPreview: isPreview)
        #else
        return PlaybackSource(url: url, bitrate: nil, format: url.pathExtension, headers: headers)
        #endif
    }

    private func package(id: String) throws -> MusicSourcePackage {
        guard let package = enabled.first(where: { $0.id == id }) else { throw MusicSourceError("MISSING_PROVIDER") }
        return package
    }

    private func file(for package: MusicSourcePackage) -> URL {
        directory.appending(path: package.digest + ".meisource")
    }
}

#if os(iOS)
extension MusicSourceLibrary {
    func fullQQPlaybackSource(for song: Song, quality: MusicQuality) async throws -> PlaybackSource? {
        guard let package = bundledQQMusic, !disabled.contains(package.id),
              let cookie = try MusicSourceConfiguration.read(package)["cookie"],
              !cookie.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              let artist = song.artists.first?.name else { return nil }

        let results = try await search("\(song.name) \(artist)", in: package, limit: 20)
        let matches = results.filter { QQRecordingMatcher.matches(original: song, candidate: $0) }
        guard matches.count == 1, let ref = matches.first?.musicSource else { return nil }

        for candidate in quality.playbackFallbacks where [.standard, .high, .lossless, .hiResolution].contains(candidate) {
            try Task.checkCancellation()
            guard !disabled.contains(package.id) else { return nil }
            do {
                let response = try await MusicSourceOperation.run("playback.resolve", parameters: [
                    "trackId": ref.trackID, "quality": candidate.apiLevel
                ], package: package)
                try Task.checkCancellation()
                guard !disabled.contains(package.id) else { return nil }
                return try fullQQSource(response, from: package, quality: candidate)
            } catch let error as MusicSourceError where error.code == "UNAVAILABLE" {
                continue
            }
        }
        return nil
    }

    // Only the bundled QQ adapter validates trial flags, the recording ID and the
    // authorized filename before emitting this full-track, streaming-only result.
    private func fullQQSource(_ result: [String: Any], from package: MusicSourcePackage,
                              quality: MusicQuality) throws -> PlaybackSource {
        guard result["cachePolicy"] as? String == "NO_STORE",
              result["isPreview"] as? Bool != true,
              let level = result["quality"] as? String,
              let reportedQuality = MusicQuality(apiLevel: level), reportedQuality == quality,
              let uri = result["uri"] as? String, let url = URL(string: uri),
              package.manifest.allows(url), url.host?.lowercased().hasSuffix(".stream.qqmusic.qq.com") == true,
              !url.lastPathComponent.isEmpty,
              let contentID = result["contentId"] as? String, contentID.hasPrefix(url.lastPathComponent + ":"),
              let mime = result["mimeType"] as? String, ["audio/mpeg", "audio/flac", "audio/mp4"].contains(mime)
        else { throw MusicSourceError("INVALID_RESPONSE") }

        let headers = (result["headers"] as? [String: String] ?? [:]).filter {
            ["referer", "user-agent"].contains($0.key.lowercased())
        }
        return PlaybackSource(url: url, bitrate: nil, format: url.pathExtension, quality: reportedQuality,
                              headers: headers, platform: .qqMusic)
    }
}
#endif

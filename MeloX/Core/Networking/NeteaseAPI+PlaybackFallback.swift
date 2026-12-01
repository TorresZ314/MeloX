import Foundation

extension NeteaseAPI {
    func playableSource(
        for song: Song,
        quality: MusicQuality,
        availability: SongAudioAvailability,
        downloads: DownloadStore,
        checkCurrent: () throws -> Void = {}
    ) async throws -> PlaybackSource {
        func checkPlayback() throws {
            try Task.checkCancellation()
            try checkCurrent()
        }

        var preview: PlaybackSource?
        var neteaseError: Error = APIError.noPlayableSource
        for attempt in 0..<3 {
            if attempt > 0 {
                try await Task.sleep(for: .milliseconds(400 * attempt))
            }
            try checkPlayback()
            do {
                let source = try await playbackSource(
                    id: song.id, quality: quality, availability: availability,
                    allowsAnonymousFallback: false
                )
                try checkPlayback()
                guard source.isPreview else { return source }
                preview = source
                break
            } catch {
                try checkPlayback()
                neteaseError = error
                if let transport = error as? URLError {
                    switch transport.code {
                    case .cancelled: throw CancellationError()
                    case .notConnectedToInternet:
                        if let download = downloads.localPlaybackSource(songID: song.id) { return download }
                        throw error
                    case .timedOut, .networkConnectionLost, .cannotConnectToHost, .cannotFindHost, .dnsLookupFailed:
                        continue
                    default: throw error
                    }
                }
                guard let apiError = error as? APIError else { throw error }
                if case .server(let code, let message) = apiError,
                   code == 451 || Self.indicatesUnavailableRegion(message) {
                    break
                }
                switch apiError {
                case .emptyResponse, .invalidResponse, .noPlayableSource: continue
                case .server(let code, _) where (500...599).contains(code): continue
                default: throw error
                }
            }
        }

        if !song.isPodcastProgram {
            try checkPlayback()
            let qqSource: PlaybackSource?
            do {
                qqSource = try await MusicSourceLibrary.shared.fullQQPlaybackSource(for: song, quality: quality)
            } catch is CancellationError {
                throw CancellationError()
            } catch let error as URLError where error.code == .cancelled {
                throw CancellationError()
            } catch {
                qqSource = nil
            }
            try checkPlayback()
            if var qqSource {
                qqSource.hasNeteasePreview = preview != nil
                return qqSource
            }
        }
        if let preview { return preview }
        throw neteaseError
    }

    private static func indicatesUnavailableRegion(_ message: String) -> Bool {
        let message = message.lowercased()
        return ["所在地区", "所在国家", "地区不可用", "地区限制", "not available in your region",
                "unavailable in your region", "not available in your country", "region restricted"]
            .contains(where: message.contains)
    }
}

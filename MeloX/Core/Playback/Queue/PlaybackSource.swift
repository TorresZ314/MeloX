import Foundation

struct PlaybackSource: Equatable, Sendable {
    enum Platform: Equatable, Sendable { case netease, qqMusic, local, other }

    let platform: Platform
    var hasNeteasePreview: Bool
    let isPreview: Bool
    let url: URL
    let headers: [String: String]
    let bitrate: Int?
    let format: String?
    let folderAccess: LocalMusicFolderAccess?
    let quality: MusicQuality?
    let reportedLevel: String?

    var qualityTitle: String? { quality?.title ?? reportedLevel }

    nonisolated init(
        url: URL,
        bitrate: Int?,
        format: String?,
        quality: MusicQuality? = nil,
        headers: [String: String] = [:],
        folderAccess: LocalMusicFolderAccess? = nil,
        platform: Platform? = nil,
        isPreview: Bool = false,
        reportedLevel: String? = nil
    ) {
        self.platform = platform ?? (url.isFileURL ? .local : .netease)
        self.hasNeteasePreview = self.platform == .netease && isPreview
        self.isPreview = isPreview
        self.folderAccess = folderAccess
        self.headers = headers
        self.url = url
        self.bitrate = bitrate
        self.format = format
        self.quality = quality
        self.reportedLevel = reportedLevel?.isEmpty == false ? reportedLevel : nil
    }

    var preferredForwardBufferDuration: TimeInterval {
        guard !url.isFileURL else { return 0 }
        if quality?.prefersExtendedBuffering == true
            || (bitrate ?? 0) >= 1_000_000 {
            return 16
        }
        return 8
    }
}

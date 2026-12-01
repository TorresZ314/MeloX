import Foundation

/// A playback fallback needs a closer match than a lyric search. In particular,
/// keep title qualifiers and require the full set of credited artists.
nonisolated enum QQRecordingMatcher {
    static func matches(original: Song, candidate: Song) -> Bool {
        let artists = Set(original.artists.map { key($0.name) })
        let otherArtists = Set(candidate.artists.map { key($0.name) })
        let unspecifiedArtists: Set<String> = ["", "unknown artist", "various artists", "未知歌手", "群星"]
        guard !artists.isEmpty, artists.isDisjoint(with: unspecifiedArtists), artists == otherArtists,
              original.durationMS > 0, candidate.durationMS > 0 else { return false }

        let album = key(original.album?.name ?? "")
        let otherAlbum = key(candidate.album?.name ?? "")
        let bothHaveAlbums = !album.isEmpty && !otherAlbum.isEmpty
        guard !bothHaveAlbums || album == otherAlbum else { return false }
        // QQ returns integer seconds. Without two matching album names,
        // accept only a rounding difference in the duration.
        let tolerance = bothHaveAlbums ? 2_000 : 1_000
        guard abs(original.durationMS - candidate.durationMS) <= tolerance else { return false }

        // NetEase aliases may be unrelated translations. For QQ, the host
        // carries the catalog's version subtitle in aliases. Preserve unfamiliar
        // subtitles unless both catalogs also list them or they just credit a film.
        let originalTitle = key(original.name)
        let otherTitle = key(candidate.name)
        guard !originalTitle.isEmpty, !otherTitle.isEmpty else { return false }
        let originalVersions = original.aliases.filter(isVersion)
        let otherVersions = candidate.aliases.filter { label in
            isVersion(label) || (!isSoundtrackCredit(label)
                && !original.aliases.contains { key($0) == key(label) })
        }
        return qualifiedTitle(originalTitle, versions: originalVersions)
            == qualifiedTitle(otherTitle, versions: otherVersions)
    }

    private static func qualifiedTitle(_ title: String, versions: [String]) -> String {
        var result = title
        for version in versions {
            let label = key(version)
            if !label.isEmpty, result != label, !result.hasSuffix(" " + label) {
                result += " " + label
            }
        }
        return result
    }

    private static func isVersion(_ label: String) -> Bool {
        let pattern = #"\b(live|concert|remix|mix|cover|demo|instrumental|karaoke|acoustic|unplugged|remaster(ed)?|edit|version|ver|mono|stereo|session|sped up|slowed|re recorded)\b|现场|現場|演唱[会會]|翻唱|伴奏|清唱|混音|重[录錄制製]|不插[电電]|原[声聲]版|[语語]版|ライブ|リミックス"#
        return key(label).range(of: pattern, options: .regularExpression) != nil
    }

    private static func isSoundtrackCredit(_ label: String) -> Bool {
        let pattern = #"(主[题題][曲歌]|片[头頭尾]曲|插曲|印象曲|\b(theme song|soundtrack))$"#
        return key(label).range(of: pattern, options: .regularExpression) != nil
    }

    private static func key(_ value: String) -> String {
        value.folding(options: [.caseInsensitive, .widthInsensitive], locale: Locale(identifier: "en_US_POSIX"))
            .components(separatedBy: CharacterSet.alphanumerics.inverted)
            .filter { !$0.isEmpty }
            .joined(separator: " ")
    }
}

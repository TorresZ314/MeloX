// Compile together with MeloX/Core/Playback/Queue/QQRecordingMatcher.swift.
import Foundation

struct Artist { let name: String }
struct Album { let name: String }
struct Song {
    var name = "星光"
    var artists = [Artist(name: "Alice"), Artist(name: "阿明")]
    var album: Album? = Album(name: "冬日")
    var durationMS = 202_700
    var aliases: [String] = []
}

@main
enum QQRecordingMatcherChecks {
    static func main() {
        func check(_ original: Song = Song(), _ candidate: Song, _ expected: Bool, line: UInt = #line) {
            precondition(QQRecordingMatcher.matches(original: original, candidate: candidate) == expected,
                         "Unexpected recording match at line \(line)")
        }

        var candidate = Song()
        candidate.durationMS = 202_000  // QQ duration is rounded to whole seconds.
        candidate.artists = [Artist(name: "阿明"), Artist(name: "ＡＬＩＣＥ")]
        check(Song(), candidate, true)
        check(Song(), Song(name: "星光之夜"), false)
        check(Song(), Song(artists: [Artist(name: "Alice")]), false)
        check(Song(), Song(artists: [Artist(name: "Alice"), Artist(name: "其他歌手")]), false)
        check(Song(artists: []), Song(artists: []), false)
        check(Song(artists: [Artist(name: "")]), Song(artists: [Artist(name: "")]), false)
        check(Song(artists: [Artist(name: "群星")]), Song(artists: [Artist(name: "群星")]), false)
        check(Song(), Song(durationMS: 0), false)
        check(Song(), Song(durationMS: 206_000), false)
        check(Song(), Song(album: Album(name: "冬日（演唱会）")), false)
        check(Song(), Song(album: nil, durationMS: 202_000), true)
        check(Song(), Song(album: nil, durationMS: 201_000), false)

        for label in ["Live", "Remix", "翻唱", "伴奏", "Acoustic", "2023 Remaster", "特别剪辑"] {
            check(Song(), Song(aliases: [label]), false)
            check(Song(name: "星光（\(label)）"), Song(aliases: [label]), true)
        }
        check(Song(name: "星光 [Live]"), Song(name: "星光（Live）", aliases: ["LIVE"]), true)
        check(Song(aliases: ["现场版"]), Song(aliases: ["现场版"]), true)
        check(Song(aliases: ["现场版"]), Song(), false)
        check(Song(name: "星光（Live in Paris）"), Song(aliases: ["Live in Tokyo"]), false)
        check(Song(aliases: ["Starlight"]), Song(aliases: ["电影《冬日》主题曲"]), true)
        check(Song(), Song(aliases: ["电影《冬日》主题曲（Live）"]), false)
        check(Song(), Song(aliases: ["电影《冬日》主题曲（Piano Solo）"]), false)
        print("QQ recording metadata matching checks passed")
    }
}

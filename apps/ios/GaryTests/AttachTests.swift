import Foundation
import GaryKit
import Testing
import UIKit
import UniformTypeIdentifiers

@Suite("Files before upload")
@MainActor
struct AttachTests {
    func image(_ width: CGFloat, _ height: CGFloat) -> UIImage {
        let format = UIGraphicsImageRendererFormat.default()
        format.scale = 1
        return UIGraphicsImageRenderer(size: CGSize(width: width, height: height), format: format).image { context in
            UIColor.orange.setFill()
            context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        }
    }

    @Test func scalesABigPhotoToJPEG() throws {
        let file = try #require(ImagePrep.photo(image(4032, 3024), name: "IMG_0001.HEIC"))
        #expect(file.name == "IMG_0001.jpg")
        #expect(file.mediaType == "image/jpeg")
        let decoded = try #require(UIImage(data: file.data))
        #expect(decoded.size.width * decoded.scale == 2048)
        #expect(decoded.size.height * decoded.scale == 1536)
        #expect(file.data.count < maxImageBytes)
        let thumbnail = try #require(file.thumbnail)
        #expect(max(thumbnail.size.width, thumbnail.size.height) <= 160)
    }

    @Test func leavesOtherFilesAsTheyAre() throws {
        let data = Data("hello".utf8)
        let file = try #require(ImagePrep.file(data: data, name: "notes.txt", type: .plainText))
        #expect(file.data == data)
        #expect(file.mediaType == "text/plain")
        #expect(file.thumbnail == nil)
        #expect(ImagePrep.mimeType(forName: "report.pdf") == "application/pdf")
    }

    @Test func keepsASmallPictureItsSize() throws {
        let png = try #require(image(300, 200).pngData())
        let file = try #require(ImagePrep.file(data: png, name: "shot.png", type: .png))
        let decoded = try #require(UIImage(data: file.data))
        #expect(decoded.size.width * decoded.scale == 300)
        #expect(file.name == "shot.jpg")
    }

    @Test func pastesASmallPictureAsPNG() throws {
        let now = Date(timeIntervalSince1970: 1_796_220_153)  // 2026-12-02 14:02:33 UTC
        let file = try #require(ImagePrep.pasted(image(300, 200), now: now))
        #expect(file.name == "pasted-20261202-140233.png")
        #expect(file.mediaType == "image/png")
        #expect(file.thumbnail != nil)
    }

    @Test func shrinksABigPictureToTheFirstSideThatFits() throws {
        let file = try #require(ImagePrep.shrunk(image(4032, 3024), name: "screen.png"))
        #expect(file.name == "screen.jpg")
        #expect(file.mediaType == "image/jpeg")
        let decoded = try #require(UIImage(data: file.data))
        #expect(decoded.size.width * decoded.scale == 2560)
        #expect(file.data.count <= maxImageBytes)
    }
}

@Suite("Pictures over 5 MB")
struct ShrinkTests {
    @Test func triesTheSidesTheWebTries() {
        let sizes = shrinkSizes(width: 4032, height: 3024)
        #expect(sizes.map { $0.0 } == [2560, 2048, 1600])
        #expect(sizes.map { $0.1 } == [1920, 1536, 1200])
    }

    @Test func neverMakesASmallPictureBigger() {
        let sizes = shrinkSizes(width: 1000, height: 800)
        #expect(sizes.map { $0.0 } == [1000, 1000, 1000])
        #expect(sizes.map { $0.1 } == [800, 800, 800])
    }

    @Test func namesAPastedPicture() {
        let now = Date(timeIntervalSince1970: 1_796_220_153)
        #expect(pastedName("png", now: now) == "pasted-20261202-140233.png")
        #expect(photoName("jpg", now: now) == "photo-20261202-140233.jpg")
    }
}

@Suite("Paste in the text field")
struct PasteTests {
    @Test func aPictureIsAttached() {
        #expect(pasteAction(hasImages: true, hasStrings: false) == .attach)
        // a picture copied with its link: the picture wins, as the paperclip's Paste does
        #expect(pasteAction(hasImages: true, hasStrings: true) == .attach)
    }

    @Test func textGoesIntoTheField() {
        #expect(pasteAction(hasImages: false, hasStrings: true) == .text)
    }

    @Test func nothingToPasteOffersNoPaste() {
        #expect(pasteAction(hasImages: false, hasStrings: false) == .nothing)
    }
}

@Suite("Videos")
struct VideoTests {
    @Test func mediaTypeByExtension() {
        #expect(videoMediaType(forName: "IMG_0042.MOV") == "video/quicktime")
        #expect(videoMediaType(forName: "clip.mp4") == "video/mp4")
        #expect(videoMediaType(forName: "clip.m4v") == "video/mp4")
        #expect(videoMediaType(forName: "photo.jpg") == nil)
        #expect(videoMediaType(forName: "noext") == nil)
    }

    @Test func aVideoIsItsOwnKind() {
        #expect(attachKind(name: "IMG_0042.MOV", type: "video/quicktime") == .video)
        #expect(attachKind(name: "clip", type: "video/mp4") == .video)
        #expect(attachKind(name: "clip.m4v", type: "") == .video)
        #expect(AttachKind(rawValue: "video") == .video)
        // audio (API 22) is a kind of its own; a .m4a is not a video
        #expect(AttachKind(rawValue: "audio") == .audio)
        #expect(attachKind(name: "note.m4a", type: "audio/mp4") == .audio)
        #expect(attachKind(name: "song.mp3", type: "audio/mpeg") == .audio)
        // a kind this app does not know is shown as a file
        #expect((AttachKind(rawValue: "hologram") ?? .file) == .file)
    }

    @Test func videosMayBeUpTo95MB() {
        let limit = 95 * 1024 * 1024
        #expect(maxVideoBytes == limit)
        #expect(refuseFile(name: "a.mov", size: 40 * 1024 * 1024, type: "video/quicktime", count: 0) == nil)
        #expect(refuseFile(name: "a.mov", size: limit, type: "video/quicktime", count: 0) == nil)
        #expect(
            refuseFile(name: "a.mov", size: limit + 1, type: "video/quicktime", count: 0)
                == "a.mov is 95 MB; videos can be at most 95 MB.")
        #expect(
            refuseFile(name: "b.mp4", size: 120 * 1024 * 1024, type: "video/mp4", count: 0)
                == "b.mp4 is 120 MB; videos can be at most 95 MB.")
        // other files keep their 20 MB limit, and the count limit holds for videos too
        #expect(refuseFile(name: "c.zip", size: 40 * 1024 * 1024, type: "application/zip", count: 0) != nil)
        #expect(refuseFile(name: "a.mov", size: 1024, type: "video/quicktime", count: maxFiles) != nil)
        #expect(refuseFile(name: "a.mov", size: 0, type: "video/quicktime", count: 0) == "a.mov is empty.")
    }
}

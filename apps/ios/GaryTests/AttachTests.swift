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
}

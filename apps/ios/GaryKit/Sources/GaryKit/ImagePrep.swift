#if canImport(UIKit)
    import Foundation
    import UIKit
    import UniformTypeIdentifiers

    /// A file ready to upload: its bytes, name and type, and a small picture for a chip.
    public struct PreparedFile: @unchecked Sendable {
        public var data: Data
        public var name: String
        public var mediaType: String
        public var thumbnail: UIImage?
    }

    /// Photos are scaled (longest side 2048 px) and sent as JPEG, so a 12 MP HEIC from the camera
    /// goes up as a few hundred kB instead of being refused; other files go as they are.
    @MainActor
    public enum ImagePrep {
        /// A photo as JPEG, scaled, with a thumbnail.
        public static func photo(_ image: UIImage, name: String? = nil) -> PreparedFile? {
            let size = image.size
            let (w, h) = scaledSize(width: size.width, height: size.height)
            let format = UIGraphicsImageRendererFormat.default()
            format.scale = 1
            format.opaque = true
            let scaled = UIGraphicsImageRenderer(size: CGSize(width: w, height: h), format: format).image { _ in
                image.draw(in: CGRect(x: 0, y: 0, width: w, height: h))
            }
            guard let data = scaled.jpegData(compressionQuality: 0.82) else { return nil }
            let base = name.map { ($0 as NSString).deletingPathExtension } ?? (photoName() as NSString).deletingPathExtension
            return PreparedFile(
                data: data, name: base + ".jpg", mediaType: "image/jpeg", thumbnail: thumbnail(scaled))
        }

        /// Any file: an image is scaled like a photo (a GIF keeps its frames and goes as it is),
        /// anything else goes as it is.
        public static func file(data: Data, name: String, type: UTType?) -> PreparedFile? {
            let mediaType = type?.preferredMIMEType ?? mimeType(forName: name)
            if let type, type.conforms(to: .image), !type.conforms(to: .gif), let image = UIImage(data: data) {
                return photo(image, name: name)
            }
            return PreparedFile(data: data, name: name, mediaType: mediaType, thumbnail: nil)
        }

        /// A pasted picture: as PNG when that is within the 5 MB limit (a screenshot stays
        /// sharp), else made smaller as JPEG (`shrunk`).
        public static func pasted(_ image: UIImage, now: Date = Date()) -> PreparedFile? {
            if let png = image.pngData(), png.count <= maxImageBytes {
                return PreparedFile(
                    data: png, name: pastedName("png", now: now), mediaType: "image/png", thumbnail: thumbnail(image))
            }
            return shrunk(image, name: pastedName("jpg", now: now))
        }

        /// A picture over the 5 MB limit as JPEG, at the first of `shrinkSides` where it fits
        /// (the smallest when none does: the size check then says why it cannot go).
        public static func shrunk(_ image: UIImage, name: String) -> PreparedFile? {
            let base = (name as NSString).deletingPathExtension
            var best: (data: Data, image: UIImage)?
            for (w, h) in shrinkSizes(width: image.size.width * image.scale, height: image.size.height * image.scale) {
                let format = UIGraphicsImageRendererFormat.default()
                format.scale = 1
                format.opaque = true
                let scaled = UIGraphicsImageRenderer(size: CGSize(width: w, height: h), format: format).image { _ in
                    image.draw(in: CGRect(x: 0, y: 0, width: w, height: h))
                }
                guard let data = scaled.jpegData(compressionQuality: 0.85) else { continue }
                best = (data, scaled)
                if data.count <= maxImageBytes { break }
            }
            guard let best else { return nil }
            return PreparedFile(
                data: best.data, name: base + ".jpg", mediaType: "image/jpeg", thumbnail: thumbnail(best.image))
        }

        public static func thumbnail(_ image: UIImage, side: CGFloat = 160) -> UIImage {
            let (w, h) = scaledSize(width: image.size.width, height: image.size.height, limit: side)
            let format = UIGraphicsImageRendererFormat.default()
            format.scale = 1
            return UIGraphicsImageRenderer(size: CGSize(width: w, height: h), format: format).image { _ in
                image.draw(in: CGRect(x: 0, y: 0, width: w, height: h))
            }
        }

        public static func mimeType(forName name: String) -> String {
            let ext = (name as NSString).pathExtension
            return UTType(filenameExtension: ext)?.preferredMIMEType ?? "application/octet-stream"
        }
    }
#endif

// The Finder icon of a project file: a picture of the model on a clear background.
import Cocoa
import Metal
import QuickLookThumbnailing
import SceneKit

func projectPicture(_ url: URL, size: CGSize) throws -> NSImage {
    let project = try projectScene(url)
    project.scene.background.contents = NSColor.clear
    let renderer = SCNRenderer(device: MTLCreateSystemDefaultDevice(), options: nil)
    renderer.scene = project.scene
    renderer.pointOfView = project.camera
    renderer.autoenablesDefaultLighting = true
    return renderer.snapshot(atTime: 0, with: size, antialiasingMode: .multisampling4X)
}

class ThumbnailProvider: QLThumbnailProvider {
    override func provideThumbnail(for request: QLFileThumbnailRequest, _ handler: @escaping (QLThumbnailReply?, Error?) -> Void) {
        let size = request.maximumSize
        let pixels = CGSize(width: size.width * request.scale, height: size.height * request.scale)
        do {
            let picture = try projectPicture(request.fileURL, size: pixels)
            handler(QLThumbnailReply(contextSize: size, currentContextDrawing: {
                picture.draw(in: CGRect(origin: .zero, size: size))
                return true
            }), nil)
        } catch {
            handler(nil, error)
        }
    }
}

// The Quick Look preview of a project file: the model, which the person can orbit, pan and zoom.
import Cocoa
import Quartz
import SceneKit

class PreviewViewController: NSViewController, QLPreviewingController {
    override func loadView() {
        let view = SCNView(frame: NSRect(x: 0, y: 0, width: 800, height: 600))
        view.backgroundColor = backgroundColor
        view.autoenablesDefaultLighting = true
        view.antialiasingMode = .multisampling4X
        self.view = view
    }

    func preparePreviewOfFile(at url: URL, completionHandler handler: @escaping (Error?) -> Void) {
        do {
            let project = try projectScene(url)
            let view = self.view as! SCNView
            view.scene = project.scene
            view.pointOfView = project.camera
            view.allowsCameraControl = true
            view.defaultCameraController.interactionMode = .orbitTurntable
            view.defaultCameraController.worldUp = SCNVector3(0, 0, 1)
            view.defaultCameraController.target = SCNVector3(project.center.x, project.center.y, project.center.z)
            handler(nil)
        } catch {
            handler(error)
        }
    }
}

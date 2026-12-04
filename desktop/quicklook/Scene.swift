// A project file as a SceneKit scene: the model in the app's body color with its edges, seen from an isometric corner.
import Cocoa
import SceneKit

struct ProjectFileError: LocalizedError {
    let errorDescription: String?
}

let bodyColor = NSColor(srgbRed: 0x9d / 255.0, green: 0xb4 / 255.0, blue: 0xcc / 255.0, alpha: 1)
let edgeColor = NSColor(srgbRed: 0x1b / 255.0, green: 0x1d / 255.0, blue: 0x22 / 255.0, alpha: 1)
let backgroundColor = NSColor(srgbRed: 0x1b / 255.0, green: 0x1d / 255.0, blue: 0x22 / 255.0, alpha: 1)
let isometricDirection = simd_normalize(simd_float3(1, -1, 1))  // from the model toward the eye; Z is up, as in the app
let viewMargin: Float = 1.08

private func source(_ values: UnsafeMutablePointer<Float>, _ count: Int, _ semantic: SCNGeometrySource.Semantic) -> SCNGeometrySource {
    SCNGeometrySource(data: Data(bytes: values, count: count * 12), semantic: semantic, vectorCount: count,
                      usesFloatComponents: true, componentsPerVector: 3, bytesPerComponent: 4, dataOffset: 0, dataStride: 12)
}

private func faces(_ mesh: PlblMesh) -> SCNNode {
    let count = Int(mesh.vertex_count)
    let element = SCNGeometryElement(data: Data(bytes: mesh.triangles, count: Int(mesh.index_count) * 4), primitiveType: .triangles,
                                     primitiveCount: Int(mesh.index_count) / 3, bytesPerIndex: 4)
    let geometry = SCNGeometry(sources: [source(mesh.positions, count, .vertex), source(mesh.normals, count, .normal)], elements: [element])
    let material = SCNMaterial()
    material.diffuse.contents = bodyColor
    material.isDoubleSided = true
    geometry.materials = [material]
    return SCNNode(geometry: geometry)
}

private func edges(_ mesh: PlblMesh, towardEye: Float) -> SCNNode {
    let count = Int(mesh.line_point_count)
    let indices = (0..<UInt32(count)).map { $0 }
    let element = SCNGeometryElement(data: indices.withUnsafeBufferPointer { Data(buffer: $0) }, primitiveType: .line,
                                     primitiveCount: count / 2, bytesPerIndex: 4)
    let geometry = SCNGeometry(sources: [source(mesh.lines, count, .vertex)], elements: [element])
    let material = SCNMaterial()
    material.lightingModel = .constant
    material.diffuse.contents = edgeColor
    // The edges lie exactly on the faces; drawing them a little nearer the eye keeps them from flickering.
    material.shaderModifiers = [.geometry: """
        uniform float towardEye;
        #pragma body
        vec4 seen = u_modelViewTransform * _geometry.position;
        seen.z += towardEye;
        _geometry.position = u_inverseModelViewTransform * seen;
        """]
    material.setValue(towardEye, forKey: "towardEye")
    geometry.materials = [material]
    return SCNNode(geometry: geometry)
}

private func isometricCamera(center: simd_float3, radius: Float) -> SCNNode {
    let camera = SCNCamera()
    camera.usesOrthographicProjection = true
    camera.orthographicScale = Double(radius * viewMargin)
    camera.zNear = Double(radius * 0.01)
    camera.zFar = Double(radius * 20)
    let node = SCNNode()
    node.camera = camera
    node.simdPosition = center + isometricDirection * radius * 4
    node.simdLook(at: center, up: simd_float3(0, 0, 1), localFront: simd_float3(0, 0, -1))
    return node
}

/// The scene, its camera node and the model's center (what an orbit turns about).
func projectScene(_ url: URL) throws -> (scene: SCNScene, camera: SCNNode, center: simd_float3) {
    var mesh = PlblMesh()
    guard plbl_mesh(url.path, NSTemporaryDirectory(), &mesh) == 0 else {
        throw ProjectFileError(errorDescription: withUnsafeBytes(of: &mesh.error) { String(cString: $0.bindMemory(to: CChar.self).baseAddress!) })
    }
    defer { plbl_free(&mesh) }
    let scene = SCNScene()
    let model = faces(mesh)
    scene.rootNode.addChildNode(model)
    let (low, high) = model.boundingBox
    let lowCorner = simd_float3(Float(low.x), Float(low.y), Float(low.z)), highCorner = simd_float3(Float(high.x), Float(high.y), Float(high.z))
    let center = (lowCorner + highCorner) / 2
    let radius = max(simd_length(highCorner - lowCorner) / 2, 1e-6)
    if mesh.line_point_count > 0 {
        scene.rootNode.addChildNode(edges(mesh, towardEye: radius * 0.004))
    }
    let camera = isometricCamera(center: center, radius: radius)
    scene.rootNode.addChildNode(camera)
    return (scene, camera, center)
}

/** A picture of the model for the project file (`thumbnail.png` in the .plbl), which file managers can show. It is drawn
 *  when the project is saved: the bodies alone, from an isometric corner with Z up, on a clear background, whatever the
 *  view on screen shows. */
import * as THREE from "three";
import type { Viewport } from "./viewport.ts";

export const PICTURE_SIZE = 512;
/** From the model toward the eye. */
export const ISOMETRIC_DIRECTION = new THREE.Vector3(1, -1, 1).normalize();
const MARGIN = 1.08;

/** The part of the Viewport this file uses. */
export type PictureContext = Pick<Viewport, "bodyGroup" | "camera" | "keyLight" | "model" | "renderer" | "scene">;

/** An orthographic camera that sees the whole box from the isometric corner (a square picture). */
export function isometricCamera(box: THREE.Box3): THREE.OrthographicCamera {
  const center = box.getCenter(new THREE.Vector3());
  const radius = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1e-6);
  const half = radius * MARGIN;
  const camera = new THREE.OrthographicCamera(-half, half, half, -half, radius * 0.01, radius * 8);
  camera.up.set(0, 0, 1);
  camera.position.copy(center).addScaledVector(ISOMETRIC_DIRECTION, radius * 4);
  camera.lookAt(center);
  camera.updateMatrixWorld();
  return camera;
}

/** Pixels as a canvas takes them, from pixels as the graphics card returns them: the rows top first (they come bottom
 *  first) and the colors not multiplied by their alpha (they come multiplied, which would darken the soft edges). */
export function canvasPixels(pixels: Uint8Array, width: number, height: number): Uint8ClampedArray<ArrayBuffer> {
  const out = new Uint8ClampedArray(pixels.length);
  for (let y = 0; y < height; y++) {
    const from = (height - 1 - y) * width * 4;
    const to = y * width * 4;
    for (let x = 0; x < width * 4; x += 4) {
      const alpha = pixels[from + x + 3];
      const scale = alpha > 0 ? 255 / alpha : 0;
      out[to + x] = pixels[from + x] * scale;
      out[to + x + 1] = pixels[from + x + 1] * scale;
      out[to + x + 2] = pixels[from + x + 2] * scale;
      out[to + x + 3] = alpha;
    }
  }
  return out;
}

/** Draw the bodies alone into a square of `size` pixels and return what the graphics card drew. Everything else in the
 *  scene is hidden for the one frame and the headlight rides the picture's camera; all of it is put back afterwards. */
function drawBodies(view: PictureContext, camera: THREE.OrthographicCamera, size: number): Uint8Array {
  const { renderer, scene } = view;
  const kept = new Set<THREE.Object3D>([view.model, view.bodyGroup, camera]);
  const hidden = [...scene.children, ...view.model.children].filter((o) => o.visible && !kept.has(o) && !(o as THREE.Light).isLight);
  const target = new THREE.WebGLRenderTarget(size, size, { samples: 4 });
  target.texture.colorSpace = THREE.SRGBColorSpace;
  const background = scene.background;
  const clearColor = renderer.getClearColor(new THREE.Color());
  const clearAlpha = renderer.getClearAlpha();
  const pixels = new Uint8Array(size * size * 4);
  try {
    for (const o of hidden) o.visible = false;
    scene.background = null;
    scene.add(camera);
    camera.add(view.keyLight);
    renderer.setClearColor(0x000000, 0);
    renderer.setRenderTarget(target);
    renderer.clear();
    renderer.render(scene, camera);
    renderer.readRenderTargetPixels(target, 0, 0, size, size, pixels);
  } finally {
    renderer.setRenderTarget(null);
    renderer.setClearColor(clearColor, clearAlpha);
    view.camera.add(view.keyLight);
    scene.remove(camera);
    scene.background = background;
    for (const o of hidden) o.visible = true;
    target.dispose();
  }
  return pixels;
}

/** The picture as a PNG in base64, or null when there is nothing to draw or it could not be drawn. Saving must never
 *  fail for want of a picture, so a failure here is only noted in the console. */
export function projectPicture(view: PictureContext, size = PICTURE_SIZE): string | null {
  try {
    const box = new THREE.Box3().setFromObject(view.bodyGroup);
    if (box.isEmpty()) return null;
    const pixels = drawBodies(view, isometricCamera(box), size);
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = size;
    canvas.getContext("2d")!.putImageData(new ImageData(canvasPixels(pixels, size, size), size, size), 0, 0);
    return canvas.toDataURL("image/png").replace(/^data:image\/png;base64,/, "");
  } catch (e) {
    console.warn("The project's picture could not be drawn", e);
    return null;
  }
}

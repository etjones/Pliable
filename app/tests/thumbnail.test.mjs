import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "three";
import { ISOMETRIC_DIRECTION, canvasPixels, isometricCamera } from "../src/thumbnail.ts";

test("the picture's camera sees the whole box from the isometric corner with Z up", () => {
  const box = new THREE.Box3(new THREE.Vector3(10, -5, 0), new THREE.Vector3(110, 25, 8));
  const camera = isometricCamera(box);
  const center = box.getCenter(new THREE.Vector3());
  const toEye = camera.position.clone().sub(center).normalize();
  assert.ok(toEye.distanceTo(ISOMETRIC_DIRECTION) < 1e-9);
  assert.ok(ISOMETRIC_DIRECTION.x > 0 && ISOMETRIC_DIRECTION.y < 0 && ISOMETRIC_DIRECTION.z > 0);
  const up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
  assert.ok(up.z > 0.5, "Z is up in the picture");
  camera.updateProjectionMatrix();
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
    const seen = new THREE.Vector3(x, y, z).project(camera);
    assert.ok(Math.abs(seen.x) < 1 && Math.abs(seen.y) < 1 && Math.abs(seen.z) < 1, `corner ${x},${y},${z} is in the picture`);
  }
});

test("a box with no size still gets a camera", () => {
  const point = new THREE.Vector3(1, 2, 3);
  const camera = isometricCamera(new THREE.Box3(point.clone(), point.clone()));
  assert.ok(camera.right > 0 && Number.isFinite(camera.position.length()));
});

test("pixels are turned top first and their colors are divided by the alpha", () => {
  // two rows of one pixel: bottom row opaque red, top row half-clear white (stored multiplied by its alpha)
  const fromCard = new Uint8Array([255, 0, 0, 255, 128, 128, 128, 128]);
  assert.deepEqual([...canvasPixels(fromCard, 1, 2)], [255, 255, 255, 128, 255, 0, 0, 255]);
  assert.deepEqual([...canvasPixels(new Uint8Array([9, 9, 9, 0]), 1, 1)], [0, 0, 0, 0], "a clear pixel has no color");
});

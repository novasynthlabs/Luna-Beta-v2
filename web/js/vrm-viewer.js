/**
 * Luna VRM viewer — Three.js + @pixiv/three-vrm
 * Loads a local VRM URL, idle pose, simple talk lip motion.
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";

export class VrmViewer {
  constructor(canvas) {
    this.canvas = canvas;
    this.vrm = null;
    this.talking = false;
    this._mouth = 0;
    this._clock = new THREE.Clock();
    this._onStatus = null;

    this.renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: true,
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;

    this.scene = new THREE.Scene();

    this.camera = new THREE.PerspectiveCamera(
      30,
      Math.max(canvas.clientWidth, 1) / Math.max(canvas.clientHeight, 1),
      0.1,
      20
    );
    this.camera.position.set(0, 1.35, 2.2);

    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.target.set(0, 1.2, 0);
    this.controls.enableDamping = true;
    this.controls.maxDistance = 6;
    this.controls.minDistance = 0.8;

    const hemi = new THREE.HemisphereLight(0xffffff, 0x444466, 1.1);
    this.scene.add(hemi);
    const key = new THREE.DirectionalLight(0xffffff, 1.4);
    key.position.set(1.2, 1.8, 1.5);
    this.scene.add(key);
    const fill = new THREE.DirectionalLight(0xaaccff, 0.45);
    fill.position.set(-1.5, 1.0, -1.0);
    this.scene.add(fill);

    // Soft floor disc
    const floor = new THREE.Mesh(
      new THREE.CircleGeometry(1.2, 48),
      new THREE.MeshStandardMaterial({
        color: 0x1a1a24,
        roughness: 0.9,
        metalness: 0.05,
      })
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = 0;
    this.scene.add(floor);

    this.loader = new GLTFLoader();
    this.loader.register((parser) => new VRMLoaderPlugin(parser));

    this._resizeObserver = new ResizeObserver(() => this._resize());
    this._resizeObserver.observe(canvas.parentElement || canvas);

    this._animate = this._animate.bind(this);
    requestAnimationFrame(this._animate);
  }

  onStatus(fn) {
    this._onStatus = fn;
  }

  _setStatus(msg) {
    if (this._onStatus) this._onStatus(msg);
  }

  _resize() {
    const w = this.canvas.clientWidth || 1;
    const h = this.canvas.clientHeight || 1;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h, false);
  }

  async loadUrl(url) {
    this._setStatus("Loading VRM…");
    try {
      if (this.vrm) {
        this.scene.remove(this.vrm.scene);
        VRMUtils.deepDispose(this.vrm.scene);
        this.vrm = null;
      }

      const gltf = await this.loader.loadAsync(url);
      const vrm = gltf.userData.vrm;
      if (!vrm) {
        throw new Error("File loaded but is not a valid VRM model.");
      }

      VRMUtils.removeUnnecessaryVertices(gltf.scene);
      VRMUtils.combineSkeletons(gltf.scene);
      VRMUtils.rotateVRM0(vrm);

      vrm.scene.traverse((obj) => {
        obj.frustumCulled = false;
      });

      this.scene.add(vrm.scene);
      this.vrm = vrm;

      // Frame the model
      const box = new THREE.Box3().setFromObject(vrm.scene);
      const size = box.getSize(new THREE.Vector3());
      const center = box.getCenter(new THREE.Vector3());
      this.controls.target.set(center.x, center.y + size.y * 0.05, center.z);
      const dist = Math.max(size.y * 1.35, 1.6);
      this.camera.position.set(center.x, center.y + size.y * 0.12, center.z + dist);
      this.controls.update();

      this._setStatus("VRM ready — drag to orbit, scroll to zoom");
      return true;
    } catch (e) {
      console.error(e);
      this._setStatus(`VRM load failed: ${e.message || e}`);
      return false;
    }
  }

  setTalking(on) {
    this.talking = !!on;
    if (!on && this.vrm?.expressionManager) {
      this.vrm.expressionManager.setValue("aa", 0);
      this.vrm.expressionManager.setValue("oh", 0);
      this.vrm.expressionManager.setValue("happy", 0);
    }
  }

  _animate() {
    requestAnimationFrame(this._animate);
    const dt = this._clock.getDelta();
    this.controls.update();

    if (this.vrm) {
      // Subtle idle sway
      const t = this._clock.elapsedTime;
      this.vrm.scene.rotation.y = Math.sin(t * 0.35) * 0.04;

      if (this.talking && this.vrm.expressionManager) {
        // Soft mouth flap while speaking
        this._mouth = 0.25 + Math.abs(Math.sin(t * 12)) * 0.55;
        this.vrm.expressionManager.setValue("aa", this._mouth * 0.85);
        this.vrm.expressionManager.setValue("oh", this._mouth * 0.25);
        this.vrm.expressionManager.setValue("happy", 0.15);
      } else if (this.vrm.expressionManager) {
        this._mouth *= 0.85;
        this.vrm.expressionManager.setValue("aa", this._mouth);
      }

      this.vrm.update(dt);
    }

    this.renderer.render(this.scene, this.camera);
  }
}

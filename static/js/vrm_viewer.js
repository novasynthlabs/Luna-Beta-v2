/**
 * Luna VRM viewer for Gradio
 * - Loads /static/models/Luna.vrm (or window.LUNA_VRM_URL)
 * - Idle blink + subtle sway
 * - Lip-sync from Gradio's TTS <audio> element (#luna-tts-audio audio, or [data-testid="luna-tts-audio"] audio)
 */
(function () {
  const VRM_URL = window.LUNA_VRM_URL || "/static/models/Luna.vrm";
  const CANVAS_ID = "luna-vrm-canvas";
  const STATUS_ID = "luna-vrm-status";

  let THREE, GLTFLoader, OrbitControls, VRMLoaderPlugin, VRMUtils;
  let renderer, scene, camera, controls, vrm, clock;
  let talking = false;
  let ready = false;

  function setStatus(msg) {
    const el = document.getElementById(STATUS_ID);
    if (el) el.textContent = msg;
  }

  async function loadModules() {
    // Dynamic import via importmap on the page, or esm.sh fallback
    const threeMod = await import("three");
    THREE = threeMod;
    const { GLTFLoader: L } = await import("three/addons/loaders/GLTFLoader.js");
    const { OrbitControls: O } = await import("three/addons/controls/OrbitControls.js");
    const vrmMod = await import("@pixiv/three-vrm");
    GLTFLoader = L;
    OrbitControls = O;
    VRMLoaderPlugin = vrmMod.VRMLoaderPlugin;
    VRMUtils = vrmMod.VRMUtils;
  }

  function findCanvas() {
    return document.getElementById(CANVAS_ID);
  }

  function initScene(canvas) {
    clock = new THREE.Clock();
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    renderer.outputColorSpace = THREE.SRGBColorSpace;

    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(
      30,
      Math.max(canvas.clientWidth, 1) / Math.max(canvas.clientHeight, 1),
      0.1,
      20
    );
    camera.position.set(0, 1.35, 2.2);

    controls = new OrbitControls(camera, canvas);
    controls.target.set(0, 1.2, 0);
    controls.enableDamping = true;

    scene.add(new THREE.HemisphereLight(0xffffff, 0x444466, 1.1));
    const key = new THREE.DirectionalLight(0xffffff, 1.35);
    key.position.set(1.2, 1.8, 1.5);
    scene.add(key);

    const floor = new THREE.Mesh(
      new THREE.CircleGeometry(1.1, 48),
      new THREE.MeshStandardMaterial({ color: 0x1a1a24, roughness: 0.9 })
    );
    floor.rotation.x = -Math.PI / 2;
    scene.add(floor);

    const ro = new ResizeObserver(() => {
      const w = canvas.clientWidth || 1;
      const h = canvas.clientHeight || 1;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h, false);
    });
    ro.observe(canvas.parentElement || canvas);

    requestAnimationFrame(animate);
  }

  async function loadVRM(url) {
    setStatus("Loading VRM…");
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));

    if (vrm) {
      scene.remove(vrm.scene);
      VRMUtils.deepDispose(vrm.scene);
      vrm = null;
    }

    const gltf = await loader.loadAsync(url);
    const next = gltf.userData.vrm;
    if (!next) throw new Error("Not a valid VRM file");

    VRMUtils.removeUnnecessaryVertices(gltf.scene);
    VRMUtils.combineSkeletons(gltf.scene);
    VRMUtils.rotateVRM0(next);
    next.scene.traverse((o) => {
      o.frustumCulled = false;
    });

    scene.add(next.scene);
    vrm = next;

    const box = new THREE.Box3().setFromObject(next.scene);
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    controls.target.set(center.x, center.y + size.y * 0.05, center.z);
    camera.position.set(center.x, center.y + size.y * 0.12, center.z + Math.max(size.y * 1.35, 1.6));
    controls.update();

    ready = true;
    setStatus("Luna ready — drag to orbit");
  }

  function blinkTick(t) {
    if (!vrm?.expressionManager) return;
    // Blink roughly every ~3–5s
    const cycle = t % 4.2;
    let blink = 0;
    if (cycle > 4.0) blink = Math.sin(((cycle - 4.0) / 0.2) * Math.PI);
    vrm.expressionManager.setValue("blink", Math.max(0, blink));
  }

  function lipTick(t) {
    if (!vrm?.expressionManager) return;
    if (talking) {
      const m = 0.2 + Math.abs(Math.sin(t * 14)) * 0.65;
      vrm.expressionManager.setValue("aa", m * 0.9);
      vrm.expressionManager.setValue("oh", m * 0.25);
      vrm.expressionManager.setValue("happy", 0.12);
    } else {
      vrm.expressionManager.setValue("aa", 0);
      vrm.expressionManager.setValue("oh", 0);
    }
  }

  function animate() {
    requestAnimationFrame(animate);
    if (!renderer) return;
    const dt = clock.getDelta();
    const t = clock.elapsedTime;
    controls?.update();
    if (vrm) {
      vrm.scene.rotation.y = Math.sin(t * 0.35) * 0.04; // idle sway
      blinkTick(t);
      lipTick(t);
      vrm.update(dt);
    }
    renderer.render(scene, camera);
  }

  function bindAudioLipSync() {
    // Gradio Audio with elem_id="luna-tts-audio" wraps a real <audio>
    const findAudio = () => {
      const root = document.getElementById("luna-tts-audio");
      if (root) {
        const a = root.querySelector("audio");
        if (a) return a;
      }
      return document.querySelector("#luna-tts-audio audio");
    };

    let bound = null;
    const tryBind = () => {
      const audio = findAudio();
      if (!audio || audio === bound) return;
      bound = audio;
      audio.addEventListener("play", () => {
        talking = true;
      });
      audio.addEventListener("playing", () => {
        talking = true;
      });
      audio.addEventListener("pause", () => {
        talking = false;
      });
      audio.addEventListener("ended", () => {
        talking = false;
      });
      // If Gradio swaps the element, re-bind
    };

    tryBind();
    // Gradio re-renders components often
    const mo = new MutationObserver(() => tryBind());
    mo.observe(document.body, { childList: true, subtree: true });
  }

  async function boot() {
    // Wait for Gradio to inject our HTML
    let canvas = findCanvas();
    for (let i = 0; i < 50 && !canvas; i++) {
      await new Promise((r) => setTimeout(r, 100));
      canvas = findCanvas();
    }
    if (!canvas) {
      console.warn("[Luna VRM] canvas not found yet");
      return;
    }
    try {
      await loadModules();
      initScene(canvas);
      bindAudioLipSync();
      await loadVRM(VRM_URL);
    } catch (e) {
      console.error(e);
      setStatus("VRM failed: " + (e.message || e) + " — place Luna.vrm in static/models/");
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  // Gradio sometimes loads custom JS after DOMContentLoaded
  setTimeout(boot, 500);
})();

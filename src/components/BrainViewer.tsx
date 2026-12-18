import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { publicAsset } from '../lib/learnLive';

export type BrainQuiz = {
  question: string;
  options: string[];
  answer: number;
  explanation: string;
};

export type BrainStructure = {
  id: string;
  name: string;
  node_names?: string[];
  location: string;
  functions: string[];
  beginner: string;
  intermediate: string;
  advanced: string;
  everyday_examples: string;
  review_status?: string;
  related_lessons?: string[];
  quiz: BrainQuiz[];
};

type Props = {
  structures: BrainStructure[];
  selectedId: string;
  hiddenIds: Set<string>;
  reducedDetail: boolean;
  view: string;
  resetToken: number;
  focusId: string;
  onSelect: (id: string) => void;
  onStatus: (status: 'loading' | 'ready' | 'error', message?: string) => void;
};

const VIEW_DIRECTIONS: Record<string, [number, number, number]> = {
  iso: [1, 0.65, 1.35], front: [0, 0.08, 1], back: [0, 0.08, -1],
  left: [-1, 0.08, 0], right: [1, 0.08, 0], top: [0, 1, 0.02], bottom: [0, -1, 0.02],
};

export default function BrainViewer({ structures, selectedId, hiddenIds, reducedDetail, view, resetToken, focusId, onSelect, onStatus }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const meshesRef = useRef<THREE.Mesh[]>([]);
  const modelRef = useRef<THREE.Group | null>(null);
  const radiusRef = useRef(2);
  const targetRef = useRef(new THREE.Vector3());
  const selectRef = useRef(onSelect);
  const statusRef = useRef(onStatus);

  useEffect(() => {
    selectRef.current = onSelect;
    statusRef.current = onStatus;
  }, [onSelect, onStatus]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let disposed = false;
    let frame = 0;
    let renderer: THREE.WebGLRenderer | null = null;
    let resize: ResizeObserver | null = null;
    const nodeMap = new Map<string, string>();
    structures.forEach((structure) => (structure.node_names || []).forEach((name) => nodeMap.set(name, structure.id)));

    const setStatus = (status: 'loading' | 'ready' | 'error', message?: string) => statusRef.current(status, message);
    setStatus('loading');
    try {
      renderer = new THREE.WebGLRenderer({ antialias: !reducedDetail, alpha: true, powerPreference: 'high-performance' });
    } catch (error) {
      setStatus('error', error instanceof Error ? error.message : 'WebGL is unavailable');
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, reducedDetail ? 1 : 2));
    renderer.setClearColor(0xf8fafc, 1);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.domElement.setAttribute('aria-label', 'Interactive 3D brain. Drag to rotate, scroll to zoom, right drag to pan.');
    renderer.domElement.style.display = 'block';
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    sceneRef.current = scene;
    const camera = new THREE.PerspectiveCamera(42, 1, 0.01, 100);
    cameraRef.current = camera;
    const controls = new OrbitControls(camera, renderer.domElement);
    controlsRef.current = controls;
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.enablePan = true;
    controls.screenSpacePanning = true;
    controls.minDistance = 0.35;
    controls.maxDistance = 20;
    scene.add(new THREE.HemisphereLight(0xffffff, 0x64748b, 2.2));
    const key = new THREE.DirectionalLight(0xffffff, 2.5);
    key.position.set(3, 5, 4);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0xbfdbfe, 1.1);
    fill.position.set(-4, 1, -3);
    scene.add(fill);

    const resizeRenderer = () => {
      if (!renderer || !camera || !host.clientWidth || !host.clientHeight) return;
      renderer.setSize(host.clientWidth, host.clientHeight, false);
      camera.aspect = host.clientWidth / host.clientHeight;
      camera.updateProjectionMatrix();
    };
    resize = new ResizeObserver(resizeRenderer);
    resize.observe(host);
    resizeRenderer();

    const loader = new GLTFLoader();
    loader.setMeshoptDecoder(MeshoptDecoder);
    loader.loadAsync(publicAsset('models/brain.glb')).then((gltf) => {
      if (disposed) return;
      const model = gltf.scene;
      modelRef.current = model;
      scene.add(model);
      const box = new THREE.Box3().setFromObject(model);
      const center = box.getCenter(new THREE.Vector3());
      const size = box.getSize(new THREE.Vector3());
      const radius = Math.max(size.length() / 2, 0.5);
      radiusRef.current = radius;
      targetRef.current.copy(center);
      controls.target.copy(center);
      const direction = new THREE.Vector3(...(VIEW_DIRECTIONS.iso));
      camera.position.copy(center).add(direction.normalize().multiplyScalar(radius * 2.7));
      camera.near = Math.max(radius / 1000, 0.001);
      camera.far = radius * 30;
      camera.updateProjectionMatrix();
      controls.update();
      const meshes: THREE.Mesh[] = [];
      model.traverse((object) => {
        if (!(object instanceof THREE.Mesh)) return;
        const names = [object.name, object.parent?.name || ''];
        const structureId = names.map((name) => nodeMap.get(name)).find(Boolean) || '';
        object.userData.structureId = structureId;
        const material = Array.isArray(object.material) ? object.material[0] : object.material;
        if (material instanceof THREE.Material) {
          const cloned = material.clone() as THREE.MeshStandardMaterial;
          object.material = cloned;
          cloned.userData.originalColor = cloned.color?.clone() || new THREE.Color(0x94a3b8);
          cloned.userData.originalEmissive = cloned.emissive?.clone() || new THREE.Color(0x000000);
        }
        meshes.push(object);
      });
      meshesRef.current = meshes;
      setStatus('ready');
    }).catch((error) => {
      if (!disposed) setStatus('error', error instanceof Error ? error.message : 'The 3D model could not be loaded');
    });

    let pointerStart = { x: 0, y: 0 };
    const pointerDown = (event: PointerEvent) => { pointerStart = { x: event.clientX, y: event.clientY }; };
    const pointerUp = (event: PointerEvent) => {
      if (Math.hypot(event.clientX - pointerStart.x, event.clientY - pointerStart.y) > 5 || !renderer || !camera) return;
      const rect = renderer.domElement.getBoundingClientRect();
      const pointer = new THREE.Vector2(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
      const raycaster = new THREE.Raycaster();
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(meshesRef.current.filter((mesh) => mesh.visible), false);
      const id = hits[0]?.object.userData.structureId as string | undefined;
      if (id) selectRef.current(id);
    };
    renderer.domElement.addEventListener('pointerdown', pointerDown);
    renderer.domElement.addEventListener('pointerup', pointerUp);

    const animate = () => {
      if (disposed) return;
      controls.update();
      renderer?.render(scene, camera);
      frame = requestAnimationFrame(animate);
    };
    animate();

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      resize?.disconnect();
      if (renderer) {
        renderer.domElement.removeEventListener('pointerdown', pointerDown);
        renderer.domElement.removeEventListener('pointerup', pointerUp);
      }
      controls.dispose();
      meshesRef.current.forEach((mesh) => {
        mesh.geometry.dispose();
        const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        materials.forEach((material) => material.dispose());
      });
      renderer?.dispose();
      if (renderer?.domElement.parentNode === host) host.removeChild(renderer.domElement);
      sceneRef.current = null;
      cameraRef.current = null;
      controlsRef.current = null;
      meshesRef.current = [];
      modelRef.current = null;
    };
    // The model and renderer are intentionally created once. Structure and
    // visibility changes are applied by the effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    meshesRef.current.forEach((mesh) => {
      const id = mesh.userData.structureId as string;
      const selected = id === selectedId;
      const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      materials.forEach((material) => {
        if (!(material instanceof THREE.MeshStandardMaterial)) return;
        material.color.copy(selected ? new THREE.Color(0xf59e0b) : material.userData.originalColor || new THREE.Color(0x94a3b8));
        material.emissive.copy(selected ? new THREE.Color(0x7c2d12) : material.userData.originalEmissive || new THREE.Color(0x000000));
        material.emissiveIntensity = selected ? 0.65 : 1;
        material.needsUpdate = true;
      });
    });
  }, [selectedId, structures]);

  useEffect(() => {
    meshesRef.current.forEach((mesh) => {
      const id = mesh.userData.structureId as string;
      mesh.visible = !hiddenIds.has(id) && (!reducedDetail || Boolean(id));
    });
  }, [hiddenIds, reducedDetail, structures]);

  const moveCamera = (directionName: string, focus?: string) => {
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    if (!camera || !controls) return;
    let center = targetRef.current.clone();
    if (focus) {
      const selectedMeshes = meshesRef.current.filter((mesh) => mesh.userData.structureId === focus && mesh.visible);
      if (selectedMeshes.length) {
        const box = new THREE.Box3();
        selectedMeshes.forEach((mesh) => box.expandByObject(mesh));
        if (!box.isEmpty()) center = box.getCenter(new THREE.Vector3());
      }
    }
    const direction = new THREE.Vector3(...(VIEW_DIRECTIONS[directionName] || VIEW_DIRECTIONS.iso)).normalize();
    const distance = focus ? radiusRef.current * 1.25 : radiusRef.current * 2.7;
    camera.position.copy(center).add(direction.multiplyScalar(distance));
    controls.target.copy(center);
    controls.update();
  };

  useEffect(() => { moveCamera(view); }, [view]);
  useEffect(() => { if (resetToken > 0) moveCamera('iso'); }, [resetToken]);
  useEffect(() => { if (focusId) moveCamera('iso', focusId); }, [focusId]);

  return <div ref={hostRef} className="h-full min-h-[320px] w-full overflow-hidden rounded-2xl bg-slate-50" data-brain-viewer />;
}

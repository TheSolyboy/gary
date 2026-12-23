/**
 * The 3D memory view's engine: three.js, driven from outside React. One draw call per layer,
 * however many memories there are. The memories are one `Points` buffer drawn twice: as light
 * (a small core and a soft glow, added up: what the cloud is made of from afar) and, those near
 * enough to have a size, as crisp discs with depth, so links end at them and the front one covers
 * the one behind. The links are one instanced quad (a GL line is one device pixel wide on every
 * screen, jagged and too thin to follow close in), the light travelling along links one more
 * `Points`, the rings one more. Every memory floats a little on the GPU (`drift` in graph3d).
 *
 * What a memory looks like follows how large it is on the screen, not only perspective: see
 * `coreRadius` and `depthOf` in graph3d. Close in, the nearest get their words beside them
 * (labels.ts). Rendering pauses while the page or the view is hidden.
 */

import {
  BufferAttribute,
  BufferGeometry,
  Color,
  Group,
  InstancedBufferAttribute,
  InstancedBufferGeometry,
  Matrix4,
  Mesh,
  PerspectiveCamera,
  Points,
  Scene,
  ShaderMaterial,
  Spherical,
  Vector2,
  Vector3,
  WebGLRenderer,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { strongest, strength, type Constellation } from "../../lib/graph";
import { colour as token, hexOf } from "../../lib/theme";
import {
  DIMMED,
  FOV,
  HIDDEN,
  MATCH,
  coreRadius,
  crowdLight,
  depthOf,
  easeInOut,
  homeDistanceOf,
  neighbourDistance,
  drift,
  driftAmplitude,
  focusDistance,
  jitter,
  linkPicker,
  linksPerMemory3d,
  nodeLook,
  nodeStates,
  pick3d,
  previewLineGain,
  previewLines,
  sparkBudget,
  visibility,
  PREVIEW_MIN_PX,
  type Depth,
} from "../../lib/graph3d";
import type { Line, Rect } from "../../lib/memoryLabels";
import { LabelLayer, type Candidate } from "./labels";
import {
  ADD,
  DISC_FRAGMENT,
  DISC_VERTEX,
  DUST_FRAGMENT,
  DUST_VERTEX,
  GROUND_FRAGMENT,
  GROUND_VERTEX,
  LINE_FRAGMENT,
  LINE_VERTEX,
  MARK_FRAGMENT,
  MARK_VERTEX,
  NODE_FRAGMENT,
  NODE_VERTEX,
  OVER,
  SPARK_FRAGMENT,
  SPARK_VERTEX,
  rgbColour,
  shaderColours,
} from "./shaders";

// --- the stage -----------------------------------------------------------------------------------

export interface StageEvents {
  onSelect(index: number): void;
  onHover(index: number, x: number, y: number): void;
  /** The 3D view can't go on: it could not start ("start"), or the GPU context is gone ("lost"). */
  onFail(why: "start" | "lost"): void;
}

/** How long a lost GPU context may take to come back before the view gives up. */
const RESTORE_WAIT_MS = 5000;
/** Losses within LOSS_WINDOW_MS beyond this many mean the GPU can't hold the view. */
const LOSSES_ALLOWED = 3;
const LOSS_WINDOW_MS = 60_000;

/** A camera move: what it looks at, the direction it looks from and how far away it is, each on
 * its own, so a move in or out is even all the way (the distance runs on a log scale). */
interface Flight {
  fromTarget: Vector3;
  toTarget: Vector3;
  fromAway: Vector3;
  toAway: Vector3;
  fromDistance: number;
  toDistance: number;
  /** How far it backs off on the way, for a move across the cloud. */
  hop: number;
  started: number;
  duration: number;
}

/** What lies over the edges of the picture, in CSS pixels: the camera keeps what it shows in
 * the middle of what is left. */
export interface Cover {
  top: number;
  right: number;
  bottom: number;
  left: number;
}
const OPEN: Cover = { top: 0, right: 0, bottom: 0, left: 0 };

/** Words are chosen again at most this often while things move. */
const LABEL_MS = 240;
/** Words show from this dot radius on (CSS pixels): there is room for them. */
const LABEL_FROM = 2.5;
/** How far from the middle an open memory may stand, as a share of half the view. */
const LEAN = 0.24;

interface Spark {
  a: number;
  b: number;
  t: number;
  speed: number;
}

/** Links: `width` in CSS pixels, `hollow` how much a long one fades in the middle, `keep` the least
 * depth leaves of it, `flow` 1 for light running along it. */
function linkMaterial(look: { colour: string; tint: number; flow: number; width: number; hollow: number; keep: number }) {
  return new ShaderMaterial({
    vertexShader: LINE_VERTEX,
    fragmentShader: LINE_FRAGMENT,
    uniforms: {
      uColor: { value: rgbColour(look.colour) },
      uTint: { value: look.tint },
      uFlow: { value: look.flow },
      uWidth: { value: look.width },
      uHollow: { value: look.hollow },
      uKeep: { value: look.keep },
      uFront: { value: look.flow },
      uDim: { value: 1 },
      uFogNear: { value: 1 },
      uFogFar: { value: 4 },
      uFogFloor: { value: 0.16 },
      uNear: { value: 0.5 },
      uTime: { value: 0 },
      uMotion: { value: 1 },
      uDrift: { value: 0 },
      uLineGain: { value: 1 },
      uOut: { value: 0 },
      uPixel: { value: 1 },
      uView: { value: new Vector2(1, 1) },
    },
    ...ADD,
  });
}

const HOME_DIRECTION = new Vector3(0.18, 0.32, 1).normalize();
/** Home's small picture draws at most 30 frames a second (a little slack for the timer). */
const PREVIEW_FRAME_MS = 1000 / 30 - 2;

export class Stage {
  readonly renderer: WebGLRenderer;
  private readonly scene = new Scene();
  private readonly camera = new PerspectiveCamera(FOV, 1, 0.01, 60);
  private readonly controls: OrbitControls;
  private readonly cloud = new Group();
  private readonly canvas: HTMLCanvasElement;
  private width = 1;
  private height = 1;
  private frame = 0;
  private running = false;
  private contextLost = false;
  private visible = true;
  private onScreen = true;
  private last = 0;
  private time = 0;
  private flight: Flight | null = null;
  private intro: number | null = null;
  private quietSince = 0;
  private motion: boolean;
  private data: Constellation | null = null;
  private positions: Float32Array = new Float32Array(0);
  private sizes: Float32Array = new Float32Array(0);
  /** Each memory's float seed, and how far they float (0 with no data). */
  private seeds: Float32Array = new Float32Array(0);
  private colours: Float32Array = new Float32Array(0);
  private amplitude = 0;
  private float = 0;
  /** The share of the links drawn: all of them, less where there is no GPU to draw them. */
  private linkShare = 1;
  private readonly offset = [0, 0, 0];
  private readonly projection = new Matrix4();
  /** How much depth leaves of each memory, 0..1, as last projected. */
  private left: Float32Array = new Float32Array(0);
  /** Each dot's radius as drawn, in CSS pixels, as last projected. */
  private dots: Float32Array = new Float32Array(0);
  private kin = new Set<number>();
  /** The distance that shows the whole cloud, and the closest that still shows a neighbour. */
  private homeAt = 2.6;
  private depth: Depth = depthOf(2.6, 2.6, 2.6);
  private cover: Cover = OPEN;
  private coverNow: Cover = { ...OPEN };
  private wheel: { left: number; anchor: Vector3; x: number; y: number; at: number } | null = null;
  private lastDistance = 0;
  private labels: LabelLayer | null = null;
  private labelsAt = 0;
  private labelsStale = true;
  private settled = false;
  /** Elements lying over the picture that words must keep clear of (the page's own controls). */
  private avoid: () => Rect[] = () => [];
  private states: Float32Array = new Float32Array(0);
  private projected: Float32Array = new Float32Array(0);
  private hover = -1;
  private selected = -1;
  private matched: Set<number> | null = null;
  private hidden: Set<number> = new Set();
  private drawn: number[] = [];
  private lineBoost = 1;
  private pickLink: (random: number) => number = () => -1;
  private pickLit: (random: number) => number = () => -1;
  private litLinks: number[] = [];
  private sparks: (Spark | null)[] = [];
  private sparkDebt = 0;
  private fps = { frames: 0, since: 0, value: 0 };
  private down: { x: number; y: number; at: number; id: number } | null = null;
  private pointers = 0;
  private disposed = false;
  /** Never lower the resolution (`gary.memory3d.sharp` in localStorage: for screenshots). */
  private readonly sharp = (() => {
    try {
      return localStorage.getItem("gary.memory3d.sharp") === "1";
    } catch {
      return false;
    }
  })();

  private nodes: Points;
  private nodeMaterial: ShaderMaterial;
  private discs: Points;
  private discMaterial: ShaderMaterial;
  private readonly night = rgbColour("night");
  private readonly haze = rgbColour("haze0");
  private ground: Mesh;
  private groundMaterial: ShaderMaterial;
  private lines: Mesh;
  private lineMaterial: ShaderMaterial;
  private lit: Mesh;
  private litMaterial: ShaderMaterial;
  private sparkPoints: Points;
  private sparkMaterial: ShaderMaterial;
  private marks: Points;
  private markMaterial: ShaderMaterial;
  private dust: Points;
  private dustMaterial: ShaderMaterial;
  private cleanups: (() => void)[] = [];

  /** Home's small picture: nothing to drag or hover, slower turning, at most 30 frames a
   * second and a lower resolution, so it costs little next to the rest of Home. */
  private readonly preview: boolean;

  constructor(
    private readonly box: HTMLElement,
    private readonly events: StageEvents,
    motion: boolean,
    options: { preview?: boolean } = {},
  ) {
    this.motion = motion;
    this.preview = options.preview ?? false;
    this.renderer = new WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: "high-performance",
      failIfMajorPerformanceCaveat: false,
    });
    this.canvas = this.renderer.domElement;
    this.canvas.setAttribute("data-testid", "memory-3d-canvas");
    this.renderer.setPixelRatio(this.bestRatio());
    this.renderer.setClearColor(new Color(hexOf(token("night"))), 1);
    box.prepend(this.canvas);

    this.groundMaterial = new ShaderMaterial({
      vertexShader: GROUND_VERTEX,
      fragmentShader: GROUND_FRAGMENT,
      uniforms: {
        uNight: { value: rgbColour("night") },
        uHaze: { value: rgbColour("haze0") },
        uEmber: { value: rgbColour("o-ember") },
        uMiddle: { value: new Vector2() },
        uUnit: { value: 300 },
        uWarm: { value: 1 },
      },
      depthTest: false,
      depthWrite: false,
    });
    const groundGeometry = new BufferGeometry();
    groundGeometry.setAttribute("position", new BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
    this.ground = new Mesh(groundGeometry, this.groundMaterial);
    this.ground.frustumCulled = false;
    this.ground.renderOrder = -10;
    this.scene.add(this.ground);
    this.scene.add(this.cloud);

    // dust far around the cloud: it moves against the cloud as the camera turns, which reads
    // as depth
    const dustCount = 700;
    const dustPos = new Float32Array(dustCount * 3);
    const dustSeed = new Float32Array(dustCount);
    for (let i = 0; i < dustCount; i++) {
      const u = jitter(i * 3) * 2 - 1;
      const angle = jitter(i * 3 + 1) * Math.PI * 2;
      const radius = 1.6 + 3.4 * Math.pow(jitter(i * 3 + 2), 0.7);
      const ring = Math.sqrt(1 - u * u);
      dustPos[i * 3] = radius * ring * Math.cos(angle);
      dustPos[i * 3 + 1] = radius * u;
      dustPos[i * 3 + 2] = radius * ring * Math.sin(angle);
      dustSeed[i] = jitter(i + 9001);
    }
    const dustGeometry = new BufferGeometry();
    dustGeometry.setAttribute("position", new BufferAttribute(dustPos, 3));
    dustGeometry.setAttribute("aSeed", new BufferAttribute(dustSeed, 1));
    this.dustMaterial = new ShaderMaterial({
      vertexShader: DUST_VERTEX,
      fragmentShader: shaderColours(DUST_FRAGMENT),
      uniforms: { uTime: { value: 0 }, uMotion: { value: 1 }, uPixel: { value: 1 }, uOut: { value: 1 }, uDrift: { value: 0.01 } },
      ...ADD,
    });
    this.dust = new Points(dustGeometry, this.dustMaterial);
    this.dust.renderOrder = -1;
    this.dust.frustumCulled = false;
    this.cloud.add(this.dust);

    this.lineMaterial = linkMaterial({ colour: "o-line", tint: 0.92, flow: 0, width: 1, hollow: 0.72, keep: 0 });
    this.lines = new Mesh(new InstancedBufferGeometry(), this.lineMaterial);
    this.lines.frustumCulled = false;
    this.lines.visible = false;
    this.lines.renderOrder = 1;
    this.cloud.add(this.lines);

    this.litMaterial = linkMaterial({ colour: "o2", tint: 0.75, flow: 1, width: 1.6, hollow: 0.6, keep: 0.7 });
    this.lit = new Mesh(new InstancedBufferGeometry(), this.litMaterial);
    this.lit.frustumCulled = false;
    this.lit.visible = false;
    // after the discs: over the dimmed ones, under its own ends (see DISC_VERTEX)
    this.lit.renderOrder = 6;
    this.litMaterial.depthTest = true;
    this.cloud.add(this.lit);

    // the two ways a memory is drawn read the same numbers
    const shared = {
      uTime: { value: 0 },
      uMotion: { value: 1 },
      uScale: { value: 1 },
      uPixel: { value: 1 },
      uFogNear: { value: 1 },
      uFogFar: { value: 4 },
      uFogFloor: { value: 0.16 },
      uNear: { value: 0.5 },
      uFade: { value: 1 },
      uFocus: { value: 0 },
      // 1 with the whole cloud in view, 0 in among the memories; 1 for a bank of thousands
      uOut: { value: 1 },
      uMany: { value: 0 },
      // how far memories float (driftAmplitude in graph3d)
      uDrift: { value: 0 },
    };
    this.nodeMaterial = new ShaderMaterial({
      vertexShader: NODE_VERTEX,
      fragmentShader: NODE_FRAGMENT,
      uniforms: {
        ...shared,
        // a crowded cloud adds up to more light: each memory gives a little less
        uGain: { value: 1 },
        // the small pictures: the least a memory is drawn, in pixels, and the soft dot
        uMinPx: { value: 0 },
        uSoft: { value: 0 },
        // how much of the glow is drawn: in a small bank the dots are the picture, in a whole one
        // the light of thousands together is
        uGlow: { value: 1 },
      },
      ...ADD,
    });
    this.nodes = new Points(new BufferGeometry(), this.nodeMaterial);
    this.nodes.frustumCulled = false;
    this.nodes.renderOrder = 3;
    this.cloud.add(this.nodes);

    this.discMaterial = new ShaderMaterial({
      vertexShader: DISC_VERTEX,
      fragmentShader: DISC_FRAGMENT,
      uniforms: { ...shared, uGround: { value: rgbColour("night") } },
      ...OVER,
    });
    this.discs = new Points(this.nodes.geometry, this.discMaterial);
    this.discs.frustumCulled = false;
    this.discs.renderOrder = 5;
    // a small picture never comes close enough for a memory to be a disc
    this.discs.visible = !this.preview;
    this.cloud.add(this.discs);

    this.sparkMaterial = new ShaderMaterial({
      vertexShader: SPARK_VERTEX,
      fragmentShader: shaderColours(SPARK_FRAGMENT),
      uniforms: { uScale: { value: 1 }, uPixel: { value: 1 }, uSize: { value: 0.03 } },
      ...ADD,
    });
    this.sparkPoints = new Points(new BufferGeometry(), this.sparkMaterial);
    this.sparkPoints.frustumCulled = false;
    this.sparkPoints.renderOrder = 4;
    this.cloud.add(this.sparkPoints);

    this.markMaterial = new ShaderMaterial({
      vertexShader: MARK_VERTEX,
      fragmentShader: shaderColours(MARK_FRAGMENT),
      uniforms: { uScale: { value: 1 }, uPixel: { value: 1 }, uTime: { value: 0 }, uMotion: { value: 1 }, uDrift: { value: 0 } },
      ...OVER,
      depthTest: false,
      depthWrite: false,
    });
    const markGeometry = new BufferGeometry();
    markGeometry.setAttribute("position", new BufferAttribute(new Float32Array(6), 3));
    markGeometry.setAttribute("aSize", new BufferAttribute(new Float32Array(2), 1));
    markGeometry.setAttribute("aKind", new BufferAttribute(new Float32Array([0, 1]), 1));
    markGeometry.setAttribute("aSeed", new BufferAttribute(new Float32Array(2), 1));
    this.marks = new Points(markGeometry, this.markMaterial);
    this.marks.frustumCulled = false;
    this.marks.renderOrder = 7;
    this.cloud.add(this.marks);

    this.controls = new OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.075;
    this.controls.rotateSpeed = 0.55;
    this.controls.zoomSpeed = 1.6;
    this.controls.panSpeed = 0.7;
    this.controls.screenSpacePanning = true;
    this.controls.zoomToCursor = true; // a pinch zooms where the fingers are
    this.controls.minDistance = 0.08;
    this.controls.maxDistance = 9;
    this.controls.autoRotateSpeed = this.preview ? 0.55 : 0.85;
    this.controls.enabled = !this.preview;
    this.controls.addEventListener("start", () => {
      // a hand on the picture: stop turning by itself and cancel any flight
      this.hold();
      this.flight = null;
      this.wheel = null;
      this.wake();
    });
    this.controls.addEventListener("change", () => this.wake());

    if (!this.preview) this.labels = new LabelLayer(box, "night", (i) => this.hueOf(i));
    this.listen();
    this.resize();
    this.home(false);
    this.setMotion(motion);
  }

  // --- input ---------------------------------------------------------------------------------

  private listen() {
    const canvas = this.canvas;
    const at = (event: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      return [event.clientX - rect.left, event.clientY - rect.top] as const;
    };
    const down = (event: PointerEvent) => {
      this.pointers++;
      const [x, y] = at(event);
      // event times, not the clock: a slow frame between down and up must not turn a click into a hold
      this.down = this.pointers === 1 ? { x, y, at: event.timeStamp, id: event.pointerId } : null;
    };
    const move = (event: PointerEvent) => {
      if (event.pointerType === "touch") return;
      if (this.pointers > 0) {
        if (this.hover !== -1) this.setHover(-1);
        return;
      }
      const [x, y] = at(event);
      this.setHover(this.pick(x, y));
    };
    const up = (event: PointerEvent) => {
      this.pointers = Math.max(0, this.pointers - 1);
      const start = this.down;
      this.down = null;
      if (!start || start.id !== event.pointerId) return;
      const [x, y] = at(event);
      if (Math.hypot(x - start.x, y - start.y) > 5 || event.timeStamp - start.at > 700) return;
      if (event.button !== 0 && event.pointerType === "mouse") return;
      this.events.onSelect(this.pick(x, y));
    };
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      event.stopPropagation(); // not to OrbitControls: it jumps a step per notch, to the middle
      const [x, y] = at(event as unknown as PointerEvent);
      const lines = event.deltaMode === 1 ? 33 : event.deltaMode === 2 ? 240 : 1;
      const delta = Math.max(-160, Math.min(160, event.deltaY * lines));
      // a pinch on a trackpad comes as a wheel with ctrl held, in small steps
      this.wheelBy(-delta * (event.ctrlKey ? 0.011 : 0.0017), x, y, event.timeStamp);
    };
    const cancel = () => {
      this.pointers = 0;
      this.down = null;
    };
    const leave = (event: PointerEvent) => {
      if (event.pointerType !== "touch" && this.pointers === 0) this.setHover(-1);
    };
    // A lost context is usually the browser taking the GPU back for a moment (a driver reset,
    // too many WebGL pages open, the laptop waking up). three.js rebuilds everything when the
    // context comes back, so wait for that and draw again; only a context that stays gone, or
    // one lost again and again, makes the view give up for the flat map.
    let restoreTimer = 0;
    const losses: number[] = [];
    const lost = (event: Event) => {
      event.preventDefault();
      this.sleep();
      this.contextLost = true;
      const now = performance.now();
      losses.push(now);
      while (losses.length && now - losses[0] > LOSS_WINDOW_MS) losses.shift();
      if (losses.length > LOSSES_ALLOWED) {
        this.events.onFail("lost");
        return;
      }
      window.clearTimeout(restoreTimer);
      restoreTimer = window.setTimeout(() => {
        if (this.contextLost && !this.disposed) this.events.onFail("lost");
      }, RESTORE_WAIT_MS);
    };
    const restored = () => {
      window.clearTimeout(restoreTimer);
      this.contextLost = false;
      if (this.disposed) return;
      this.resize();
      this.wake();
    };
    const visibility = () => {
      this.visible = !document.hidden;
      if (this.visible) this.wake();
      else this.sleep();
    };
    if (!this.preview) {
      this.box.addEventListener("wheel", wheel, { capture: true, passive: false });
      canvas.addEventListener("pointerdown", down);
      canvas.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", cancel);
      canvas.addEventListener("pointerleave", leave);
    }
    canvas.addEventListener("webglcontextlost", lost);
    canvas.addEventListener("webglcontextrestored", restored);
    document.addEventListener("visibilitychange", visibility);
    const observer = new ResizeObserver(() => this.resize());
    observer.observe(this.box);
    const seen = new IntersectionObserver((entries) => {
      this.onScreen = entries.some((entry) => entry.isIntersecting);
      if (this.onScreen) this.wake();
      else this.sleep();
    });
    seen.observe(this.box);
    this.cleanups.push(() => {
      this.box.removeEventListener("wheel", wheel, { capture: true });
      canvas.removeEventListener("pointerdown", down);
      canvas.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      canvas.removeEventListener("pointerleave", leave);
      canvas.removeEventListener("webglcontextlost", lost);
      canvas.removeEventListener("webglcontextrestored", restored);
      window.clearTimeout(restoreTimer);
      document.removeEventListener("visibilitychange", visibility);
      observer.disconnect();
      seen.disconnect();
    });
  }

  private setHover(index: number) {
    if (index === this.hover) return;
    this.hover = index;
    this.canvas.style.cursor = index >= 0 ? "pointer" : "grab";
    this.updateMarks();
    this.placeTip();
    this.wake();
  }

  /** Where the hovered memory is on the screen now, for the tooltip. */
  private placeTip() {
    if (this.hover < 0) {
      this.events.onHover(-1, 0, 0);
      return;
    }
    this.project();
    const i = this.hover;
    if (this.projected[i * 4 + 3] <= 0) {
      this.events.onHover(-1, 0, 0);
      return;
    }
    this.events.onHover(i, this.projected[i * 4], this.projected[i * 4 + 1]);
  }

  /** The memory under a point of the canvas (CSS pixels), or -1. */
  pick(x: number, y: number): number {
    // the words beside a memory open it too
    const read = this.labels?.hit(x, y) ?? -1;
    if (read >= 0 && !this.hidden.has(read)) return read;
    this.project();
    const slack = 6;
    if (this.matched) {
      // while searching, a match near the pointer wins over a dimmed memory under it
      const states = this.states;
      const found = pick3d(this.projected, x, y, slack * 2.5, (i) => states[i] !== MATCH);
      if (found >= 0) return found;
    }
    return pick3d(this.projected, x, y, slack, undefined, this.left);
  }

  /** Every memory's place on the canvas: x, y (CSS pixels), depth -1..1, the dot's radius in pixels.
   * With `only`, just those memories are worked out now (the chat's dots follow a few memories
   * of a whole bank every frame); the rest keep what they had. */
  project(only?: readonly number[]): Float32Array {
    const count = this.positions.length / 3;
    if (this.projected.length !== count * 4) this.projected = new Float32Array(count * 4);
    if (this.left.length !== count) {
      this.left = new Float32Array(count);
      this.dots = new Float32Array(count);
    }
    this.camera.updateMatrixWorld();
    this.cloud.updateMatrixWorld();
    // plain sums: a whole bank goes through here several times a second (the words, the pointer).
    // `m` takes a memory's place to the camera (w is how far away it is, z the depth before the
    // division), and only those on the screen are worth the sines of their float
    const m = this.projection
      .multiplyMatrices(this.camera.projectionMatrix, this.camera.matrixWorldInverse)
      .multiply(this.cloud.matrixWorld).elements;
    const p = this.positions;
    const v = new Vector3();
    const half = { w: this.width / 2, h: this.height / 2 };
    const scale = this.height / (2 * Math.tan((FOV * Math.PI) / 360));
    const total = only ? only.length : count;
    for (let k = 0; k < total; k++) {
      const i = only ? only[k] : k;
      if (i < 0 || i >= count) continue;
      let x = p[i * 3];
      let y = p[i * 3 + 1];
      let z = p[i * 3 + 2];
      let dist = m[3] * x + m[7] * y + m[11] * z + m[15];
      const state = this.states[i];
      if (dist <= 0.02 || state === HIDDEN) {
        this.projected[i * 4 + 3] = 0;
        this.left[i] = 0;
        this.dots[i] = 0;
        continue;
      }
      const wide = dist * 1.15;
      const inView =
        Math.abs(m[0] * x + m[4] * y + m[8] * z + m[12]) < wide && Math.abs(m[1] * x + m[5] * y + m[9] * z + m[13]) < wide;
      if (only || inView) {
        this.at(i, v);
        ({ x, y, z } = v);
        dist = Math.max(m[3] * x + m[7] * y + m[11] * z + m[15], 1e-3);
      }
      const grow = state === MATCH ? 1.5 : state === DIMMED && !this.kin.has(i) ? 0.62 : 1;
      this.projected[i * 4] = (1 + (m[0] * x + m[4] * y + m[8] * z + m[12]) / dist) * half.w;
      this.projected[i * 4 + 1] = (1 - (m[1] * x + m[5] * y + m[9] * z + m[13]) / dist) * half.h;
      this.projected[i * 4 + 2] = (m[2] * x + m[6] * y + m[10] * z + m[14]) / dist;
      this.dots[i] = coreRadius((this.sizes[i] * grow * scale) / dist);
      // a dot smaller than this is still as easy to point at
      this.projected[i * 4 + 3] = Math.max(3, this.dots[i]);
      const seen = visibility(this.depth, dist);
      this.left[i] = this.kin.has(i) ? Math.max(seen, 0.92) : seen;
    }
    return this.projected;
  }

  /** Where memory `i` is now in the cloud: its place plus how far it has floated (the same
   * sums the shaders run, so picking, rings, sparks and the chat's dots stay on it). */
  private at(i: number, out: Vector3): Vector3 {
    const p = this.positions;
    const off = this.offset;
    off[0] = off[1] = off[2] = 0;
    drift(this.seeds[i] ?? 0, this.time, this.motion ? this.float : 0, off);
    return out.set(p[i * 3] + off[0], p[i * 3 + 1] + off[1], p[i * 3 + 2] + off[2]);
  }

  // --- data ---------------------------------------------------------------------------------

  /** Show a scene. With `keep`, it is the same scene with memories added at the end (the
   * chat's memory flow): the view, the turning and the highlights stay as they are, and the
   * cloud does not unfold again. */
  setData(scene: Constellation, options: { keep?: boolean } = {}) {
    const keep = Boolean(options.keep && this.data);
    this.data = scene;
    const count = scene.graph.nodes.length;
    const positions = scene.points3;
    this.positions = positions;
    const look = nodeLook(scene, positions);
    this.sizes = look.size;
    this.seeds = look.seed;
    this.colours = look.colour;
    this.amplitude = driftAmplitude(positions);
    this.floated();
    // no closer than where a neighbour or two is still in the picture
    this.controls.minDistance = Math.min(0.34, Math.max(0.08, this.amplitude * 11));
    this.labels?.clear();
    this.labelsStale = true;
    this.states = nodeStates(count, this.matched, this.hidden);
    this.selected = -1;
    this.hover = -1;

    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new BufferAttribute(positions, 3));
    geometry.setAttribute("aSize", new BufferAttribute(look.size, 1));
    geometry.setAttribute("aColor", new BufferAttribute(look.colour, 3));
    geometry.setAttribute("aBright", new BufferAttribute(look.bright, 1));
    geometry.setAttribute("aSeed", new BufferAttribute(look.seed, 1));
    geometry.setAttribute("aRecent", new BufferAttribute(look.recent, 1));
    geometry.setAttribute("aState", new BufferAttribute(this.states, 1));
    const crowd = crowdLight(positions);
    geometry.setAttribute("aCrowd", new BufferAttribute(crowd, 1));
    geometry.setAttribute("aKin", new BufferAttribute(new Float32Array(count), 1));
    this.nodes.geometry.dispose();
    this.nodes.geometry = geometry;
    this.discs.geometry = geometry;

    // the links: each memory's strongest few, brighter for stronger links
    const edges = scene.graph.edges;
    this.drawn = strongest(count, edges, linksPerMemory3d(count));
    // in no order, so that the first part of them is an even share (see adapt)
    if (!this.preview) this.drawn.sort((a, b) => jitter(a) - jitter(b) || a - b);
    if (this.preview) {
      // a small picture: a share of them, each giving the light of those left out (see previewLines)
      const lines = previewLines(this.drawn, edges, positions);
      this.drawn = lines.drawn;
      this.lineBoost = lines.boost;
      this.previewLook();
    }
    let top = 0;
    for (const index of this.drawn) top = Math.max(top, strength(edges[index]));
    const density = Math.max(scene.density, 0.4);
    const lines = this.drawn.map((index) => {
      const [a, b] = edges[index];
      const alpha = (0.05 + 0.13 * (strength(edges[index]) / (top || 1))) * (0.55 + 0.45 * density);
      return { a, b, from: alpha, to: alpha };
    });
    this.lines.geometry.dispose();
    this.lines.geometry = this.linkGeometry(lines, look.colour, crowd);
    this.lines.visible = lines.length > 0;
    this.shareLinks(1);
    this.pickLink = linkPicker(edges, this.drawn);

    this.nodeMaterial.uniforms.uMany.value = Math.min(1, Math.max(0, Math.log(Math.max(count, 1) / 700) / Math.log(8)));
    this.nodeMaterial.uniforms.uGlow.value = Math.min(1, Math.max(0.4, 0.4 + 0.2 * Math.log(Math.max(count, 1) / 500)));
    this.nodeMaterial.uniforms.uGain.value = 0.7 + 0.3 * scene.density;
    // sizes of sparks and rings follow the crowding
    this.sparkMaterial.uniforms.uSize.value = 0.05 * Math.max(scene.density, 0.45);
    const { slots } = sparkBudget(this.drawn.length, true);
    this.sparks = new Array(slots).fill(null);
    const sparkGeometry = new BufferGeometry();
    sparkGeometry.setAttribute("position", new BufferAttribute(new Float32Array(slots * 3), 3));
    sparkGeometry.setAttribute("aLife", new BufferAttribute(new Float32Array(slots), 1));
    this.sparkPoints.geometry.dispose();
    this.sparkPoints.geometry = sparkGeometry;

    this.applyHidden();
    this.setSelected(-1);
    if (keep) {
      this.wake();
      return;
    }
    this.home(false);
    // the cloud unfolds from the middle when it arrives
    this.intro = this.motion ? performance.now() : null;
    if (!this.motion) {
      this.cloud.scale.setScalar(1);
      this.nodeMaterial.uniforms.uFade.value = 1;
    }
    this.wake();
  }

  /** One quad per link. */
  private linkGeometry(links: { a: number; b: number; from: number; to: number }[], colours: Float32Array, crowd?: Float32Array) {
    const n = links.length;
    const from = new Float32Array(n * 3);
    const to = new Float32Array(n * 3);
    const fromColour = new Float32Array(n * 3);
    const toColour = new Float32Array(n * 3);
    const seeds = new Float32Array(n * 2);
    const alpha = new Float32Array(n * 2);
    const thin = new Float32Array(n);
    links.forEach(({ a, b, from: one, to: other }, k) => {
      from.set(this.positions.subarray(a * 3, a * 3 + 3), k * 3);
      to.set(this.positions.subarray(b * 3, b * 3 + 3), k * 3);
      fromColour.set(colours.subarray(a * 3, a * 3 + 3), k * 3);
      toColour.set(colours.subarray(b * 3, b * 3 + 3), k * 3);
      seeds[k * 2] = this.seeds[a] ?? 0;
      seeds[k * 2 + 1] = this.seeds[b] ?? 0;
      thin[k] = crowd ? Math.sqrt(Math.min(crowd[a], crowd[b])) : 1;
      alpha[k * 2] = one;
      alpha[k * 2 + 1] = other;
    });
    const geometry = new InstancedBufferGeometry();
    geometry.instanceCount = n;
    geometry.setAttribute("corner", new BufferAttribute(new Float32Array([0, -1, 1, -1, 1, 1, 0, 1]), 2));
    geometry.setIndex([0, 1, 2, 0, 2, 3]);
    geometry.setAttribute("aFrom", new InstancedBufferAttribute(from, 3));
    geometry.setAttribute("aTo", new InstancedBufferAttribute(to, 3));
    geometry.setAttribute("aFromColor", new InstancedBufferAttribute(fromColour, 3));
    geometry.setAttribute("aToColor", new InstancedBufferAttribute(toColour, 3));
    geometry.setAttribute("aSeeds", new InstancedBufferAttribute(seeds, 2));
    geometry.setAttribute("aCrowd", new InstancedBufferAttribute(thin, 1));
    geometry.setAttribute("aAlpha", new InstancedBufferAttribute(alpha, 2));
    geometry.userData.base = alpha.slice();
    return geometry;
  }

  setMatched(matched: Set<number> | null) {
    this.matched = matched;
    this.labelsStale = true;
    this.refreshStates();
    this.lineMaterial.uniforms.uDim.value = (matched ? 0.35 : 1) * (this.selected >= 0 ? 0.4 : 1);
    this.refreshLinkPicker();
    // sparks on links that are now dimmed go out
    if (matched && this.data) {
      this.sparks = this.sparks.map((spark) =>
        spark && (matched.has(spark.a) || matched.has(spark.b)) ? spark : null,
      );
    }
  }

  /** The links sparks may run along: not to deleted memories, and while searching, to a match. */
  private refreshLinkPicker() {
    if (!this.data) return;
    const edges = this.data.graph.edges;
    const matched = this.matched;
    this.pickLink = linkPicker(
      edges,
      this.drawn.filter((index) => {
        const [a, b] = edges[index];
        if (this.hidden.has(a) || this.hidden.has(b)) return false;
        return !matched || matched.has(a) || matched.has(b);
      }),
    );
  }

  setHidden(hidden: Set<number>) {
    this.hidden = hidden;
    this.labelsStale = true;
    this.refreshStates();
    this.applyHidden();
  }

  private refreshStates() {
    if (!this.data) return;
    const states = nodeStates(this.data.graph.nodes.length, this.matched, this.hidden);
    this.states.set(states);
    const attribute = this.nodes.geometry.getAttribute("aState") as BufferAttribute | undefined;
    if (attribute) attribute.needsUpdate = true;
    this.wake();
  }

  private applyHidden() {
    if (!this.data) return;
    const geometry = this.lines.geometry;
    const alpha = geometry.getAttribute("aAlpha") as BufferAttribute | undefined;
    const base = geometry.userData.base as Float32Array | undefined;
    if (!alpha || !base) return;
    const edges = this.data.graph.edges;
    this.drawn.forEach((index, k) => {
      const [a, b] = edges[index];
      const gone = this.hidden.has(a) || this.hidden.has(b);
      alpha.array[k * 2] = alpha.array[k * 2 + 1] = gone ? 0 : base[k * 2];
    });
    alpha.needsUpdate = true;
    this.refreshLinkPicker();
  }

  setSelected(index: number) {
    const scene = this.data;
    this.selected = scene && index >= 0 && index < scene.graph.nodes.length ? index : -1;
    // the selected memory's links light up, strongest first, at most 36
    const mine =
      this.selected >= 0 && scene
        ? [...(scene.neighbours[this.selected] ?? [])]
            .filter(({ other }) => !this.hidden.has(other))
            .sort((a, b) => b.weight - a.weight)
            .slice(0, 36)
        : [];
    this.litLinks = mine.map(({ other }) => other);
    const kin = this.nodes.geometry.getAttribute("aKin") as BufferAttribute | undefined;
    if (kin) {
      (kin.array as Float32Array).fill(0);
      if (this.selected >= 0) {
        kin.array[this.selected] = 1;
        // the neighbours whose links are lit, so a memory linked to everything still stands out
        for (const other of this.litLinks) kin.array[other] = 1;
      }
      kin.needsUpdate = true;
    }
    this.kin = new Set(this.selected >= 0 ? [this.selected, ...this.litLinks] : []);
    this.labelsStale = true;
    this.nodeMaterial.uniforms.uFocus.value = this.selected >= 0 ? 1 : 0;
    this.lineMaterial.uniforms.uDim.value = (this.matched ? 0.35 : 1) * (this.selected >= 0 ? 0.4 : 1);
    this.lit.geometry.dispose();
    this.lit.geometry = this.linkGeometry(
      mine.map(({ other, weight }) => ({
        a: this.selected,
        b: other,
        from: 0.44,
        to: 0.22 + 0.2 * Math.min(weight, 1),
      })),
      this.colours,
    );
    this.lit.visible = mine.length > 0;
    this.pickLit = (random: number) =>
      this.litLinks.length ? Math.min(Math.floor(random * this.litLinks.length), this.litLinks.length - 1) : -1;
    this.updateMarks();
    this.wake();
  }

  private updateMarks() {
    const geometry = this.marks.geometry;
    const pos = geometry.getAttribute("position") as BufferAttribute;
    const size = geometry.getAttribute("aSize") as BufferAttribute;
    const seed = geometry.getAttribute("aSeed") as BufferAttribute;
    [this.selected, this.hover].forEach((index, slot) => {
      const shown = index >= 0 && !(slot === 1 && index === this.selected);
      if (shown) {
        pos.setXYZ(slot, this.positions[index * 3], this.positions[index * 3 + 1], this.positions[index * 3 + 2]);
        seed.setX(slot, this.seeds[index] ?? 0);
        size.setX(slot, this.sizes[index] * (this.states[index] === MATCH ? 1.5 : 1));
      } else size.setX(slot, 0);
    });
    pos.needsUpdate = true;
    size.needsUpdate = true;
    seed.needsUpdate = true;
  }

  setMotion(motion: boolean) {
    this.motion = motion;
    const value = motion ? 1 : 0;
    this.nodeMaterial.uniforms.uMotion.value = value;
    this.lineMaterial.uniforms.uMotion.value = value;
    this.litMaterial.uniforms.uMotion.value = value;
    this.markMaterial.uniforms.uMotion.value = value;
    this.dustMaterial.uniforms.uMotion.value = value;
    this.labels?.element.classList.toggle("still", !motion);
    if (!motion) {
      this.controls.autoRotate = false;
      // stop at once: one update without damping uses up what was left of the last turn
      this.controls.enableDamping = false;
      this.controls.update();
      this.controls.enableDamping = true;
      this.sparks.fill(null);
      this.intro = null;
      this.cloud.scale.setScalar(1);
      this.nodeMaterial.uniforms.uFade.value = 1;
    } else if (this.selected < 0 && !this.flight) this.controls.autoRotate = true;
    this.wake();
  }

  /** A hand took over (drag, zoom, keys, a flight to a memory): stop turning by itself until
   * the view is reset. */
  private hold() {
    this.controls.autoRotate = false;
  }

  // --- the camera -----------------------------------------------------------------------------

  /** The tangents of half the view the camera has left, down and across. */
  private freeView(): { v: number; h: number } {
    const half = Math.tan((FOV * Math.PI) / 360);
    const free = (length: number, a: number, b: number) => Math.max(length - a - b, length * 0.25);
    return {
      v: (half * free(this.height, this.cover.top, this.cover.bottom)) / this.height,
      h: (half * free(this.width, this.cover.left, this.cover.right)) / this.height,
    };
  }

  /**
   * What lies over the picture's edges (a sheet from below, a phone's controls): what the camera
   * looks at moves to the middle of the part that can be seen.
   */
  setCover(cover: Partial<Cover>) {
    const next = { ...OPEN, ...cover };
    const same = (Object.keys(next) as (keyof Cover)[]).every((k) => Math.abs(next[k] - this.cover[k]) < 1);
    if (same) return;
    this.cover = next;
    this.homeAt = this.homeDistance();
    if (!this.motion) this.coverNow = { ...next };
    this.applyCover();
    this.labelsStale = true;
    this.wake();
  }

  /** Where the page's own controls lie over the picture, for the words to keep clear of. */
  setAvoid(avoid: () => Rect[]) {
    this.avoid = avoid;
  }

  private applyCover() {
    const { top, right, bottom, left } = this.coverNow;
    const x = (right - left) / 2;
    const y = (bottom - top) / 2;
    if (Math.abs(x) < 0.5 && Math.abs(y) < 0.5) this.camera.clearViewOffset();
    else this.camera.setViewOffset(this.width, this.height, x, y, this.width, this.height);
  }

  private homeDistance() {
    const { v, h } = this.freeView();
    return homeDistanceOf(this.positions, v, h);
  }

  /** Back to the whole cloud, turning slowly again. */
  home(animate = true) {
    this.homeAt = this.homeDistance();
    const pos = HOME_DIRECTION.clone().multiplyScalar(this.homeAt);
    const target = new Vector3();
    this.wheel = null;
    this.controls.autoRotate = this.motion;
    if (animate) this.fly(pos, target);
    else {
      this.flight = null;
      this.camera.position.copy(pos);
      this.controls.target.copy(target);
      this.controls.update();
    }
    this.wake();
  }

  zoomBy(factor: number) {
    const target = this.flight ? this.flight.toTarget : this.controls.target;
    const offset = this.flight
      ? this.flight.toAway.clone().multiplyScalar(this.flight.toDistance)
      : this.camera.position.clone().sub(target);
    const distance = Math.min(Math.max(offset.length() / factor, this.controls.minDistance), this.controls.maxDistance);
    offset.setLength(distance);
    this.hold();
    this.wheel = null;
    const to = target.clone();
    if (factor > 1 && this.selected >= 0) {
      // towards the open memory, which may stand a little beside the middle
      const at = this.at(this.selected, new Vector3()).applyMatrix4(this.cloud.matrixWorld);
      if (at.distanceTo(to) < distance) to.lerp(at, 1 - 1 / factor);
    }
    this.recentre(to, distance, factor < 1 ? 0.6 : 0);
    this.fly(to.clone().add(offset), to, 380);
  }

  /**
   * The wheel: towards what is under the pointer. A memory near it is what the camera comes
   * closer to; else the depth the camera looks at. The turn of the wheel is spent over a few
   * frames (`stepWheel`), so a notch is a glide and not a jump.
   */
  private wheelBy(amount: number, x: number, y: number, at: number) {
    this.hold();
    this.flight = null;
    const w = this.wheel;
    if (w && at - w.at < 400 && Math.hypot(x - w.x, y - w.y) < 8) {
      w.left += amount;
      w.at = at;
    } else {
      this.wheel = { left: (w?.left ?? 0) + amount, anchor: this.anchorAt(x, y), x, y, at };
    }
    if (!this.motion) this.stepWheel(1);
    this.wake();
  }

  /** The point of the scene under a point of the canvas, at the depth of the memory nearest to it
   * (within a finger's width), or of what the camera looks at. */
  private anchorAt(x: number, y: number): Vector3 {
    this.project();
    const near = pick3d(this.projected, x, y, 26, undefined, this.left);
    const forward = this.camera.getWorldDirection(new Vector3());
    let depth = this.camera.position.distanceTo(this.controls.target);
    if (near >= 0) {
      this.cloud.updateMatrixWorld();
      const at = this.at(near, new Vector3()).applyMatrix4(this.cloud.matrixWorld);
      depth = Math.max(at.sub(this.camera.position).dot(forward), 0.02);
    }
    const ray = new Vector3((x / this.width) * 2 - 1, 1 - (y / this.height) * 2, 0.5)
      .unproject(this.camera)
      .sub(this.camera.position)
      .normalize();
    return ray.multiplyScalar(depth / Math.max(ray.dot(forward), 0.05)).add(this.camera.position);
  }

  /** Spend `share` of what is left of the wheel: everything scales about the anchor, so what is
   * under the pointer stays under it. */
  private stepWheel(share: number) {
    const w = this.wheel;
    if (!w) return;
    const step = Math.abs(w.left) < 0.002 ? w.left : w.left * share;
    w.left -= step;
    const target = this.controls.target;
    const distance = this.camera.position.distanceTo(target);
    const wanted = Math.min(Math.max(distance * Math.exp(-step), this.controls.minDistance), this.controls.maxDistance);
    const scale = wanted / Math.max(distance, 1e-6);
    if (Math.abs(wanted - distance * Math.exp(-step)) > 1e-6) w.left = 0;
    this.camera.position.sub(w.anchor).multiplyScalar(scale).add(w.anchor);
    target.sub(w.anchor).multiplyScalar(scale).add(w.anchor);
    if (w.left === 0) this.wheel = null;
  }

  /** On the way out the cloud comes back to the middle, wherever the zoom in went. */
  private recentre(target: Vector3, distance: number, share: number): Vector3 {
    const t = Math.min(Math.max((distance / this.homeAt - 0.35) / 0.6, 0), 1);
    const shift = target.clone().multiplyScalar(-Math.min(1, share) * t);
    target.add(shift);
    return shift;
  }

  /** Turn the camera around what it looks at, in radians. */
  orbit(dTheta: number, dPhi: number) {
    const target = this.controls.target.clone();
    const offset = this.camera.position.clone().sub(target);
    const spherical = new Spherical().setFromVector3(offset);
    spherical.theta += dTheta;
    spherical.phi = Math.min(Math.max(spherical.phi + dPhi, 0.08), Math.PI - 0.08);
    offset.setFromSpherical(spherical);
    this.hold();
    this.fly(target.clone().add(offset), target, 260);
  }

  /** Fly to a memory: look at it from where the camera is, near enough to read what it is linked
   * to. A camera that is closer already stays about as close. */
  focus(index: number) {
    if (!this.data || index < 0 || index * 3 >= this.positions.length) return;
    this.cloud.updateMatrixWorld();
    // where it has floated to now; it keeps floating a little in the middle of the view
    const point = this.at(index, new Vector3()).applyMatrix4(this.cloud.matrixWorld);
    const offset = this.camera.position.clone().sub(this.controls.target);
    // how far back the camera must be for each of the strongest links' other ends, seen from the
    // side it looks from
    const { v, h } = this.freeView();
    const across = new Vector3().setFromMatrixColumn(this.camera.matrixWorld, 0);
    const up = new Vector3().setFromMatrixColumn(this.camera.matrixWorld, 1);
    const back = offset.clone().normalize();
    const others = [...(this.data.neighbours[index] ?? [])]
      .filter((link) => !this.hidden.has(link.other))
      .sort((a, b) => b.weight - a.weight)
      .slice(0, 12)
      .map((link) => {
        const other = this.at(link.other, new Vector3()).applyMatrix4(this.cloud.matrixWorld).sub(point);
        return { x: other.dot(across), y: other.dot(up), z: other.dot(back) };
      });
    const needs = others.map(({ x, y, z }) => Math.max(Math.abs(x) / h, Math.abs(y) / v) + z);
    const near = neighbourDistance(needs, focusDistance(this.data.graph.nodes.length));
    const distance = Math.max(Math.min(offset.length(), near), near * 0.6, this.controls.minDistance);
    offset.setLength(distance);
    // a little to the side where its neighbours are: one in a corner of its group would else leave
    // half the picture empty
    const lean = (of: (o: { x: number; y: number }) => number, half: number) => {
      const seen = others.map(of).filter((d) => Math.abs(d) < half * distance);
      if (!seen.length) return 0;
      const middle = (Math.min(0, ...seen) + Math.max(0, ...seen)) / 2;
      return Math.max(-LEAN, Math.min(LEAN, middle / (half * distance))) * half * distance;
    };
    const target = point.clone().addScaledVector(across, lean((o) => o.x, h)).addScaledVector(up, lean((o) => o.y, v));
    this.hold();
    this.wheel = null;
    this.fly(target.clone().add(offset), target);
  }

  /** Move the camera there. Without a `duration` the move takes as long as it is far. */
  private fly(toPos: Vector3, toTarget: Vector3, duration?: number) {
    const fromAway = this.camera.position.clone().sub(this.controls.target);
    const toAway = toPos.clone().sub(toTarget);
    const fromDistance = Math.max(fromAway.length(), 1e-4);
    const toDistance = Math.max(toAway.length(), 1e-4);
    const travel = this.controls.target.distanceTo(toTarget) / Math.max(fromDistance, toDistance);
    const zoom = Math.abs(Math.log(toDistance / fromDistance));
    const time = duration ?? Math.min(1150, 420 + 260 * zoom + 300 * Math.min(travel, 2));
    this.flight = {
      fromTarget: this.controls.target.clone(),
      toTarget: toTarget.clone(),
      fromAway: fromAway.divideScalar(fromDistance),
      toAway: toAway.divideScalar(toDistance),
      fromDistance,
      toDistance,
      hop: Math.min(0.7, Math.max(0, travel - 0.6) * 0.5),
      started: performance.now(),
      duration: this.motion ? time : 1,
    };
    this.wake();
  }

  private stepFlight(now: number) {
    const f = this.flight;
    if (!f) return;
    const t = Math.min(1, Math.max(0, (now - f.started) / Math.max(f.duration, 1)));
    const k = easeInOut(t);
    const away = f.fromAway.clone().lerp(f.toAway, k);
    if (away.lengthSq() < 1e-6) away.copy(f.toAway);
    const distance = f.fromDistance * Math.pow(f.toDistance / f.fromDistance, k) * (1 + f.hop * Math.sin(Math.PI * k));
    this.controls.target.lerpVectors(f.fromTarget, f.toTarget, k);
    this.camera.position.copy(this.controls.target).addScaledVector(away.normalize(), distance);
    if (t >= 1) this.flight = null;
  }

  // --- size and the loop ---------------------------------------------------------------------

  resize() {
    const width = Math.max(this.box.clientWidth, 1);
    const height = Math.max(this.box.clientHeight, 1);
    if (width === this.width && height === this.height) return;
    this.width = width;
    this.height = height;
    this.renderer.setSize(width, height, false);
    this.canvas.style.width = `${width}px`;
    this.canvas.style.height = `${height}px`;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.applyCover();
    const ratio = this.renderer.getPixelRatio();
    // sizes are worked out in CSS pixels; uPixel makes them the canvas's
    const scale = height / (2 * Math.tan((FOV * Math.PI) / 360));
    for (const material of [this.nodeMaterial, this.sparkMaterial, this.markMaterial]) {
      material.uniforms.uScale.value = scale;
      material.uniforms.uPixel.value = ratio;
    }
    this.dustMaterial.uniforms.uPixel.value = ratio;
    for (const material of [this.lineMaterial, this.litMaterial]) {
      material.uniforms.uPixel.value = ratio;
      (material.uniforms.uView.value as Vector2).set(width * ratio, height * ratio);
    }
    this.homeAt = this.homeDistance();
    this.labelsStale = true;
    if (this.preview) this.previewLook();
    this.wake();
  }

  /**
   * A small picture looks like the Memory page scaled down to its size: memories too small for a
   * pixel or two are drawn as soft dots with the same light, and links give the light per area
   * they give on the page (thinner on a smaller canvas; brighter when only a share is drawn).
   */
  private previewLook() {
    const ratio = this.renderer.getPixelRatio();
    this.nodeMaterial.uniforms.uMinPx.value = PREVIEW_MIN_PX * ratio;
    this.nodeMaterial.uniforms.uSoft.value = 1;
    this.lineMaterial.uniforms.uWidth.value = 1 / ratio;
    this.lineMaterial.uniforms.uLineGain.value = previewLineGain(this.height, this.lineBoost);
  }

  /** Start the loop if it may run: on screen, page visible. */
  wake() {
    this.quietSince = performance.now();
    this.settled = false;
    if (this.disposed || this.contextLost || this.running || !this.visible || !this.onScreen) return;
    this.running = true;
    this.last = performance.now();
    this.frame = requestAnimationFrame(this.tick);
  }

  /** Stop drawing now (the page or the view is hidden). */
  private sleep() {
    cancelAnimationFrame(this.frame);
    this.running = false;
  }

  private tick = (now: number) => {
    if (this.disposed) return;
    if (!this.visible || !this.onScreen) {
      this.running = false;
      return;
    }
    if (this.preview && now - this.last < PREVIEW_FRAME_MS) {
      this.frame = requestAnimationFrame(this.tick);
      return;
    }
    const dt = Math.min((now - this.last) / 1000, 0.1);
    this.last = now;
    if (this.motion) this.time += dt;

    this.stepFlight(now);
    if (this.wheel) this.stepWheel(1 - Math.exp(-dt * 13));
    // damping by time, not by frame, so a slow machine doesn't glide on for seconds
    this.controls.dampingFactor = 1 - Math.pow(1 - 0.075, Math.max(dt, 1 / 240) * 60);
    this.controls.update(dt);
    this.stepCover(dt);

    if (this.intro !== null) {
      const t = Math.min((now - this.intro) / 1600, 1);
      const k = 1 - Math.pow(1 - t, 3);
      this.cloud.scale.setScalar(0.3 + 0.7 * k);
      this.nodeMaterial.uniforms.uFade.value = Math.min(1, t * 1.6);
      if (t >= 1) this.intro = null;
    }

    this.stepDepth();
    this.stepSparks(dt);
    this.stepLabels(now);
    if (this.hover >= 0) this.placeTip();

    this.renderer.render(this.scene, this.camera);

    this.fps.frames++;
    if (now - this.fps.since >= 1000) {
      this.fps.value = (this.fps.frames * 1000) / (now - this.fps.since);
      this.fps.frames = 0;
      this.fps.since = now;
      this.adapt();
    }

    // with motion the cloud is alive and always drawn; without, draw until the camera settles
    const busy = this.motion || this.flight !== null || this.intro !== null || this.wheel !== null;
    if (busy) this.quietSince = now;
    if (busy || now - this.quietSince < 700) this.frame = requestAnimationFrame(this.tick);
    else if (!this.settled) {
      // the last picture: choose the words once more, now that nothing moves
      this.settled = true;
      this.labelsStale = true;
      this.frame = requestAnimationFrame(this.tick);
    } else this.running = false;
  };

  /** What the camera's place changes: the depth range, the light behind the cloud, how far
   * memories float and how wide links are. */
  private stepDepth() {
    const target = this.controls.target;
    let away = this.camera.position.distanceTo(target);
    if (!this.flight && this.intro === null && away > this.lastDistance * 1.0005 && this.lastDistance > 0) {
      const shift = this.recentre(target, away, 2.5 * (1 - this.lastDistance / away));
      this.camera.position.add(shift);
    }
    this.lastDistance = away;
    away = Math.max(away, 1e-3);
    this.camera.updateMatrixWorld();
    const centre = new Vector3().setFromMatrixPosition(this.cloud.matrixWorld);
    const distance = this.camera.position.distanceTo(centre);
    this.depth = depthOf(distance, away, this.homeAt);
    // 0 in among a few memories, 1 with the whole cloud in view
    const out = Math.min(Math.max((away / this.homeAt - 0.12) / 0.76, 0), 1);
    for (const material of [this.nodeMaterial, this.lineMaterial, this.litMaterial]) {
      material.uniforms.uFogNear.value = this.depth.near;
      material.uniforms.uFogFar.value = this.depth.far;
      material.uniforms.uFogFloor.value = this.depth.floor;
      material.uniforms.uNear.value = this.depth.lens;
    }
    for (const material of [this.nodeMaterial, this.lineMaterial, this.litMaterial, this.markMaterial, this.dustMaterial]) {
      material.uniforms.uTime.value = this.time;
    }
    this.floated(away);
    if (!this.preview) {
      this.lineMaterial.uniforms.uWidth.value = 1.25 - 0.45 * out;
      const crowd = this.data?.density ?? 1;
      // a whole bank from afar has tens of thousands of links, each a hair of light: half of them
      // give the same light at twice the strength for half the work, and the rest come on the way in
      const share = 1 - 0.5 * (this.nodeMaterial.uniforms.uMany.value as number) * Math.max(0, out * 2 - 1);
      (this.lines.geometry as InstancedBufferGeometry).instanceCount = Math.ceil(this.drawn.length * this.linkShare * share);
      this.lineMaterial.uniforms.uLineGain.value = ((0.75 + 0.75 * crowd) * (1 + 0.25 * out)) / share;
    }
    this.dustMaterial.uniforms.uOut.value = out * out;
    this.nodeMaterial.uniforms.uOut.value = out;
    this.lineMaterial.uniforms.uOut.value = out;
    // a whole bank from afar has no discs: nothing to send the GPU
    this.discs.visible = !this.preview && !(out > 0.8 && (this.nodeMaterial.uniforms.uMany.value as number) >= 1);
    // the light is where the cloud is, and steps back as the camera goes in: among the memories
    // it would only wash them out. It never breathes
    const ratio = this.renderer.getPixelRatio();
    const middle = centre.clone().project(this.camera);
    // it slides to the middle of the view on the way in: the cloud's own middle ends up beside or
    // behind the camera there, and the ground went dark from one step to the next
    const lean = (v: number) => (middle.z > 1 ? 0 : Math.min(1, Math.max(-1, v)) * out * out);
    (this.groundMaterial.uniforms.uMiddle.value as Vector2).set(
      (lean(middle.x) * 0.5 + 0.5) * this.width * ratio,
      (lean(middle.y) * 0.5 + 0.5) * this.height * ratio,
    );
    const unit = this.height / (2 * Math.tan((FOV * Math.PI) / 360) * Math.max(distance, this.homeAt * 0.45));
    this.groundMaterial.uniforms.uUnit.value = unit * ratio;
    const warm = 0.55 + 0.45 * out;
    this.groundMaterial.uniforms.uWarm.value = warm;
    // what a disc fades towards is the ground behind it, not black
    (this.discMaterial.uniforms.uGround.value as Color).lerpColors(this.night, this.haze, warm * 0.3);
  }

  /** How far memories float now: less close in, where the same float would carry a memory and its
   * words across the screen. */
  private floated(away = this.homeAt) {
    this.float = this.amplitude * Math.min(1, 0.12 + away / (this.homeAt * 0.6));
    for (const material of [this.nodeMaterial, this.lineMaterial, this.litMaterial, this.markMaterial]) {
      material.uniforms.uDrift.value = this.float;
    }
    this.dustMaterial.uniforms.uDrift.value = this.amplitude;
  }

  /** The free part of the view glides to its new middle (a sheet came up, or went). */
  private stepCover(dt: number) {
    const keys = Object.keys(this.cover) as (keyof Cover)[];
    if (keys.every((k) => this.coverNow[k] === this.cover[k])) return;
    const share = this.motion ? 1 - Math.exp(-dt * 9) : 1;
    for (const k of keys) {
      const left = this.cover[k] - this.coverNow[k];
      this.coverNow[k] = Math.abs(left) < 0.5 ? this.cover[k] : this.coverNow[k] + left * share;
    }
    this.applyCover();
    this.quietSince = performance.now();
  }

  /** The words beside the nearest memories: chosen a few times a second, following every frame. */
  private stepLabels(now: number) {
    const layer = this.labels;
    if (!layer || !this.data) return;
    const place = (i: number) =>
      this.projected[i * 4 + 3] > 0
        ? { x: this.projected[i * 4], y: this.projected[i * 4 + 1], r: this.dotOf(i) }
        : null;
    const due = this.labelsStale || this.motion || this.flight !== null || now - this.quietSince < 400;
    if (this.intro !== null || !due || (now - this.labelsAt < LABEL_MS && !this.labelsStale)) {
      const following = layer.following;
      if (following.length) {
        this.project(following);
        layer.follow(place);
      }
      return;
    }
    this.labelsAt = now;
    this.labelsStale = false;
    // the whole of a large bank is a picture, not a page: a few sentences on it would only be in
    // the way. They come as soon as the camera goes in
    const out = this.nodeMaterial.uniforms.uOut.value as number;
    const searching = this.matched !== null;
    if (this.left.length > 150 && out > 0.92 && this.selected < 0 && !searching) {
      layer.fade();
      return;
    }
    this.project();
    const free: Rect = {
      left: this.cover.left + 8,
      top: this.cover.top + 8,
      right: this.width - this.cover.right - 8,
      bottom: this.height - this.cover.bottom - 8,
    };
    const candidates: Candidate[] = [];
    const dots: { index: number; x: number; y: number; r: number }[] = [];
    for (let i = 0; i < this.left.length; i++) {
      const r = this.dots[i];
      const visible = this.left[i];
      if (r <= 0 || visible < 0.25) continue;
      const main = i === this.selected;
      const kin = this.kin.has(i);
      const match = searching && this.states[i] === MATCH;
      // the small lights far out: nobody reads there, and most of a whole bank ends here
      if (r <= 2 && !kin && !match && visible < 0.5) continue;
      const x = this.projected[i * 4];
      const y = this.projected[i * 4 + 1];
      if (x < free.left || x > free.right || y < free.top || y > free.bottom) continue;
      // words may cover what an open memory or a search has dimmed, not what it lights
      const lights = this.selected >= 0 ? kin : searching ? match : true;
      if (lights && ((r >= 2 && visible >= 0.35) || kin)) dots.push({ index: i, x, y, r: this.dotOf(i) });
      // with a memory open the words are its own and its neighbours'; in a search, the matches'
      if (!lights || (!kin && !match && !(r >= LABEL_FROM && visible >= 0.4))) continue;
      // on a phone the open memory's sheet, right under the picture, says it in full
      if (main && free.right - free.left < 520) continue;
      candidates.push({
        index: i,
        x,
        y,
        r: this.dotOf(i),
        visible,
        main,
        score: r * (0.35 + 0.65 * visible) + (main ? 1000 : 0) + (kin ? 30 : 0) + (match ? 12 : 0),
      });
    }
    // words stand clear of the open memory's lit links
    const lines: Line[] = [];
    if (this.selected >= 0 && this.projected[this.selected * 4 + 3] > 0) {
      const at = (i: number): [number, number] => [this.projected[i * 4], this.projected[i * 4 + 1]];
      for (const other of this.litLinks) {
        if (this.projected[other * 4 + 3] > 0) lines.push([...at(this.selected), ...at(other)]);
      }
    }
    layer.choose(candidates, this.data.graph.nodes, { view: free, taken: this.avoid(), dots, lines });
  }

  private hueOf(i: number): [number, number, number] {
    return [0, 1, 2].map((k) => Math.round(this.colours[i * 3 + k] * 255)) as [number, number, number];
  }

  /** A dot's radius with the ring it may have, in CSS pixels. */
  private dotOf(i: number): number {
    return this.projected[i * 4 + 3] + (i === this.selected || i === this.hover ? 6 : 0);
  }

  /** The memories with words beside them now (the end-to-end tests read it). */
  get labelled(): number[] {
    return this.labels?.shown ?? [];
  }

  /** How far the camera is from what it looks at. */
  get distance(): number {
    return this.camera.position.distanceTo(this.controls.target);
  }

  /** Light travelling along links: now and then on any link, often on the selected one's. */
  private stepSparks(dt: number) {
    if (!this.data || !this.sparks.length) return;
    const geometry = this.sparkPoints.geometry;
    const pos = geometry.getAttribute("position") as BufferAttribute | undefined;
    const life = geometry.getAttribute("aLife") as BufferAttribute | undefined;
    if (!pos || !life) return;
    if (this.motion) {
      const { perSecond } = sparkBudget(this.drawn.length, true);
      const extra = this.selected >= 0 ? Math.min(14, 3 + this.litLinks.length * 0.4) : 0;
      this.sparkDebt += (perSecond + extra) * dt;
      while (this.sparkDebt >= 1) {
        this.sparkDebt -= 1;
        const slot = this.sparks.indexOf(null);
        if (slot < 0) break;
        const own = this.selected >= 0 && Math.random() < extra / (perSecond + extra);
        if (own) {
          const k = this.pickLit(Math.random());
          if (k >= 0) this.sparks[slot] = { a: this.selected, b: this.litLinks[k], t: 0, speed: 0.7 + Math.random() * 0.5 };
        } else {
          const index = this.pickLink(Math.random());
          if (index >= 0) {
            const [a, b] = this.data.graph.edges[index];
            const flip = Math.random() < 0.5;
            this.sparks[slot] = { a: flip ? b : a, b: flip ? a : b, t: 0, speed: 0.35 + Math.random() * 0.35 };
          }
        }
      }
    }
    const from = new Vector3();
    const to = new Vector3();
    this.sparks.forEach((spark, slot) => {
      if (!spark) {
        life.setX(slot, 0);
        return;
      }
      spark.t += dt * spark.speed;
      if (spark.t >= 1 || this.hidden.has(spark.a) || this.hidden.has(spark.b)) {
        this.sparks[slot] = null;
        life.setX(slot, 0);
        return;
      }
      // along the link as it floats now
      this.at(spark.a, from);
      this.at(spark.b, to);
      from.lerp(to, spark.t);
      pos.setXYZ(slot, from.x, from.y, from.z);
      const t = spark.t;
      life.setX(slot, Math.sin(Math.PI * t) * 0.9);
    });
    pos.needsUpdate = true;
    life.needsUpdate = true;
  }

  /**
   * Keep it smooth on a slow GPU (or none: WebGL on the CPU): when it draws under 30 frames a
   * second while moving, draw fewer pixels; when it has room again, sharpen back up.
   */
  private adapt() {
    if ((!this.motion && !this.flight) || this.sharp) return;
    const ratio = this.renderer.getPixelRatio();
    const best = this.bestRatio();
    let next = ratio;
    // at the lowest resolution and still slow (no GPU): a share of the links
    if (!this.preview) {
      if (this.fps.value < 20 && ratio <= 0.76) this.shareLinks(this.linkShare * 0.6);
      else if (this.fps.value > 45 && this.linkShare < 1) this.shareLinks(this.linkShare / 0.7);
    }
    if (this.fps.value < 30 && ratio > 0.75) next = Math.max(0.75, ratio * 0.75);
    else if (this.fps.value > 55 && ratio < best) next = Math.min(best, ratio / 0.8);
    if (Math.abs(next - ratio) < 0.01) return;
    this.renderer.setPixelRatio(next);
    this.width = 0; // make resize() apply the new ratio
    this.resize();
  }

  private shareLinks(share: number) {
    this.linkShare = Math.min(1, Math.max(0.2, share)); // drawn from the next frame on (stepDepth)
  }

  /** The sharpest resolution worth drawing at: the screen's, up to 2x (1.5x for Home's). */
  private bestRatio(): number {
    return Math.min(window.devicePixelRatio || 1, this.preview ? 1.5 : 2);
  }

  /** The mean brightness (0 to 255) of the picture as it is now: draws it once and reads it
   * back. For the end-to-end tests that prove the cloud no longer pulses. */
  meanBrightness(): number {
    this.renderer.render(this.scene, this.camera);
    const gl = this.renderer.getContext();
    const width = gl.drawingBufferWidth;
    const height = gl.drawingBufferHeight;
    const pixels = new Uint8Array(width * height * 4);
    gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    let sum = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      sum += 0.2126 * pixels[i] + 0.7152 * pixels[i + 1] + 0.0722 * pixels[i + 2];
    }
    return sum / (width * height);
  }

  /** The cloud's own clock in seconds: it runs only with motion. */
  get clock(): number {
    return this.time;
  }

  /** Frames drawn per second, averaged over the last second (for tests and the curious). */
  get framesPerSecond(): number {
    return this.fps.value;
  }

  get isRunning(): boolean {
    return this.running;
  }

  /** Whether the cloud turns by itself right now. */
  get isTurning(): boolean {
    return this.controls.autoRotate;
  }

  /** The memory the detail panel shows, -1 for none (the end-to-end tests read it). */
  get selectedIndex(): number {
    return this.selected;
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    for (const cleanup of this.cleanups) cleanup();
    this.controls.dispose();
    this.labels?.dispose();
    for (const object of [this.nodes, this.lines, this.lit, this.sparkPoints, this.marks, this.dust, this.ground]) {
      object.geometry.dispose();
    }
    for (const material of [
      this.nodeMaterial,
      this.discMaterial,
      this.lineMaterial,
      this.litMaterial,
      this.sparkMaterial,
      this.markMaterial,
      this.dustMaterial,
      this.groundMaterial,
    ]) {
      material.dispose();
    }
    this.renderer.dispose();
    this.canvas.remove();
    // Giving the context back waits for the GPU to finish what it was drawing (seconds with
    // WebGL on the CPU): do it once the next screen has drawn and the page is idle.
    const renderer = this.renderer;
    const lose = () => renderer.forceContextLoss();
    if (window.requestIdleCallback) window.requestIdleCallback(lose, { timeout: 2000 });
    else window.setTimeout(lose, 250);
  }
}

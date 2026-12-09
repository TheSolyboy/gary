/**
 * The 3D memory view's engine: three.js, driven from outside React. One draw call per layer,
 * however many memories there are: the memories are one `Points` buffer drawn by a shader
 * (a hot core and a soft additive glow per memory, each floating a little around its place on
 * the GPU, see `drift` in graph3d), the links one `LineSegments` whose ends float with their
 * memories, the light travelling along links one more `Points`, the rings on the selected
 * and hovered memory one more. Depth fog, a warm haze and a little dust give the cloud depth.
 * Rendering pauses while the page or the view is hidden.
 */

import {
  AddEquation,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  CustomBlending,
  Group,
  LineSegments,
  OneFactor,
  PerspectiveCamera,
  Points,
  Scene,
  ShaderMaterial,
  Spherical,
  Sprite,
  SpriteMaterial,
  SRGBColorSpace,
  Vector3,
  WebGLRenderer,
  AdditiveBlending,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { strongest, strength, type Constellation } from "../../lib/graph";
import { colour as token, hexOf, isDefaultLook } from "../../lib/theme";
import {
  DIMMED,
  FOV,
  MATCH,
  easeInOut,
  fitDistance,
  DRIFT_GLSL,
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
  PREVIEW_MIN_PX,
} from "../../lib/graph3d";

// --- shaders ---------------------------------------------------------------------------------

const NODE_VERTEX = /* glsl */ `
attribute float aSize;
attribute vec3 aColor;
attribute float aBright;
attribute float aSeed;
attribute float aRecent;
attribute float aState;
attribute float aKin;
uniform float uFocus;
uniform float uMinPx;
uniform float uTime;
uniform float uMotion;
uniform float uScale;
uniform float uFogNear;
uniform float uFogFar;
uniform float uFade;
uniform float uNear;
uniform float uGain;
varying vec3 vColor;
varying float vAlpha;
varying float vHot;
varying float vPx;
${DRIFT_GLSL}
void main() {
  // each memory floats a little around its place; its size and brightness never change
  vec4 mv = modelViewMatrix * vec4(position + drift(aSeed), 1.0);
  float dist = -mv.z;
  float size = aSize;
  float alpha = aBright * 0.86 + 0.2 * aRecent;
  // the newest memories stay a little lighter, in their own hue (their type)
  vec3 lift = min(aColor * 1.3 + vec3(0.14), vec3(1.0));
  vec3 col = mix(aColor, lift, clamp(aRecent * 0.35, 0.0, 1.0));
  if (aState > 2.5) {
    size = 0.0;
    alpha = 0.0;
  } else if (aState > 1.5) {
    size *= 0.62;
    alpha *= 0.16;
    col = mix(col, vec3(0.42, 0.25, 0.14), 0.6);
  } else if (aState > 0.5) {
    size *= 1.5;
    alpha = max(alpha, 1.0);
    col = mix(col, vec3(1.0, 0.76, 0.42), 0.6);
  }
  float fog = 1.0 - smoothstep(uFogNear, uFogFar, dist);
  // memories that come very close to the camera fade away instead of filling the screen
  float near = smoothstep(uNear * 0.3, uNear, dist);
  alpha *= mix(0.16, 1.0, fog) * near * uFade * uGain;
  // with a memory open, it and its neighbours stay bright and the rest steps back
  alpha *= mix(1.0, 0.3 + 0.7 * aKin, uFocus);
  float px = size * uScale / max(dist, 0.03);
  // a small picture (uMinPx 0 on the Memory page): a memory under uMinPx pixels is drawn that
  // big with the same light spread over it, as a scaled-down Memory page would show it
  if (px < uMinPx) {
    alpha *= px * px / (uMinPx * uMinPx);
    px = uMinPx;
  }
  vPx = px;
  gl_PointSize = clamp(px, 0.0, 160.0);
  vColor = col;
  vAlpha = alpha;
  vHot = clamp((aBright - 0.4) / 0.6 + aRecent * 0.3 + (aState > 0.5 && aState < 1.5 ? 0.5 : 0.0), 0.0, 1.0);
  gl_Position = projectionMatrix * mv;
}`;

const NODE_FRAGMENT = /* glsl */ `
uniform float uSoft;
varying vec3 vColor;
varying float vAlpha;
varying float vHot;
varying float vPx;
void main() {
  vec2 c = gl_PointCoord * 2.0 - 1.0;
  float d = length(c);
  if (d > 1.0) discard;
  // a small hot core, a tight inner glow and a wide soft one that fades to nothing at the edge
  float core = 1.0 - smoothstep(0.12, 0.19, d);
  float inner = exp(-d * d * 34.0);
  float outer = exp(-d * d * 6.5) * (1.0 - d * d);
  // the core whitens a little on the most linked, but keeps the type's hue
  vec3 hot = mix(vColor, vec3(1.0, 0.93, 0.8), 0.06 + 0.28 * vHot);
  vec3 col = hot * core + vColor * (inner * 0.55 + outer * 0.32);
  // a few pixels wide, the core falls between pixels and the dot sparkles as it floats: in a
  // small picture (uSoft 1) it is a soft dot with about the same light instead
  float soft = uSoft * (1.0 - smoothstep(2.5, 6.0, vPx));
  col = mix(col, mix(vColor, hot, 0.5) * (1.0 - d * d) * 0.16, soft);
  gl_FragColor = vec4(col * vAlpha, 1.0);
}`;

const LINE_VERTEX = /* glsl */ `
attribute float aAlpha;
attribute float aT;
attribute vec3 aEnd;
attribute float aSeed;
uniform float uFogNear;
uniform float uFogFar;
uniform float uNear;
uniform float uTime;
uniform float uMotion;
uniform float uLineGain;
varying float vAlpha;
varying float vT;
varying vec3 vEnd;
${DRIFT_GLSL}
void main() {
  vEnd = aEnd;
  // each end floats with its memory (the same seed), so a link never comes loose
  vec4 mv = modelViewMatrix * vec4(position + drift(aSeed), 1.0);
  float fog = 1.0 - smoothstep(uFogNear, uFogFar, -mv.z);
  float near = smoothstep(uNear * 0.2, uNear, -mv.z);
  vAlpha = aAlpha * uLineGain * mix(0.12, 1.0, fog) * mix(0.25, 1.0, near);
  vT = aT;
  gl_Position = projectionMatrix * mv;
}`;

const LINE_FRAGMENT = /* glsl */ `
uniform vec3 uColor;
uniform float uTint;
uniform float uDim;
uniform float uTime;
uniform float uMotion;
uniform float uFlow;
varying float vAlpha;
varying float vT;
varying vec3 vEnd;
void main() {
  // on the selected memory's links, a band of light runs outwards
  float band = pow(1.0 - fract(vT - uTime * 0.42), 7.0);
  float a = vAlpha * uDim * (1.0 + uFlow * uMotion * 2.2 * band);
  // a plain link takes the colours of the memories at its ends; a lit one stays orange
  gl_FragColor = vec4(mix(uColor, vEnd, uTint) * a, 1.0);
}`;

const SPARK_VERTEX = /* glsl */ `
attribute float aLife;
uniform float uScale;
uniform float uSize;
varying float vAlpha;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vAlpha = aLife;
  gl_PointSize = aLife > 0.0 ? clamp(uSize * uScale / max(-mv.z, 0.03), 1.5, 48.0) : 0.0;
  gl_Position = projectionMatrix * mv;
}`;

const SPARK_FRAGMENT = /* glsl */ `
varying float vAlpha;
void main() {
  float d = length(gl_PointCoord * 2.0 - 1.0);
  if (d > 1.0) discard;
  float a = (exp(-d * d * 10.0) + (1.0 - smoothstep(0.1, 0.22, d))) * vAlpha;
  gl_FragColor = vec4(vec3(/*SPARK*/) * a, 1.0);
}`;

const MARK_VERTEX = /* glsl */ `
attribute float aSize;
attribute float aKind;
attribute float aSeed;
uniform float uScale;
uniform float uTime;
uniform float uMotion;
varying float vKind;
${DRIFT_GLSL}
void main() {
  // the ring floats with the memory it marks
  vec4 mv = modelViewMatrix * vec4(position + drift(aSeed), 1.0);
  vKind = aKind;
  gl_PointSize = aSize > 0.0 ? clamp(aSize * uScale / max(-mv.z, 0.03), 26.0, 300.0) : 0.0;
  gl_Position = projectionMatrix * mv;
}`;

const MARK_FRAGMENT = /* glsl */ `
uniform float uTime;
uniform float uMotion;
varying float vKind;
void main() {
  float d = length(gl_PointCoord * 2.0 - 1.0);
  if (d > 1.0) discard;
  float ring = 1.0 - smoothstep(0.0, 0.045, abs(d - 0.42));
  float a;
  if (vKind < 0.5) {
    // selected: a steady ring and a slow ripple going out from it
    float r = fract(uTime * 0.55);
    float ripple = (1.0 - smoothstep(0.0, 0.05, abs(d - (0.42 + 0.55 * r)))) * (1.0 - r) * uMotion;
    a = ring * 0.95 + ripple * 0.6;
  } else {
    a = ring * 0.4;
  }
  gl_FragColor = vec4(vec3(/*MARK*/) * a, 1.0);
}`;

const DUST_VERTEX = /* glsl */ `
attribute float aSeed;
uniform float uTime;
uniform float uMotion;
uniform float uPixel;
varying float vAlpha;
${DRIFT_GLSL}
void main() {
  // dust floats too, a little further than the memories, and keeps its brightness
  vec4 mv = modelViewMatrix * vec4(position + 3.0 * drift(aSeed), 1.0);
  vAlpha = (0.16 + 0.2 * aSeed) * 0.85;
  gl_PointSize = (1.1 + 1.4 * aSeed) * uPixel;
  gl_Position = projectionMatrix * mv;
}`;

const DUST_FRAGMENT = /* glsl */ `
varying float vAlpha;
void main() {
  float d = length(gl_PointCoord * 2.0 - 1.0);
  if (d > 1.0) discard;
  float a = (1.0 - d * d) * vAlpha;
  gl_FragColor = vec4(vec3(/*DUST*/) * a, 1.0);
}`;

const ADD = {
  transparent: true,
  depthWrite: false,
  depthTest: false,
  blending: CustomBlending,
  blendEquation: AddEquation,
  blendSrc: OneFactor,
  blendDst: OneFactor,
};

/**
 * The shaders' colours in the active theme: Gary's own numbers exactly in his theme, else the
 * theme's (the sparks and rings in its light accent, the dust in its link colour).
 */
function shaderColours(source: string): string {
  const own = isDefaultLook();
  const of = (name: string, exact: string) =>
    own ? exact : token(name).map((c) => (c / 255).toFixed(3)).join(", ");
  return source
    .replace("/*SPARK*/", of("o-text", "1.0, 0.78, 0.46"))
    .replace("/*MARK*/", of("o2", "1.0, 0.72, 0.38"))
    .replace("/*DUST*/", of("o-line", "0.95, 0.62, 0.34"));
}
const rgbColour = (name: string) => {
  const [r, g, b] = token(name);
  return new Color(r / 255, g / 255, b / 255);
};

// --- textures ------------------------------------------------------------------------------------

function radial(stops: [number, string][], size = 256): CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  for (const [at, colour] of stops) gradient.addColorStop(at, colour);
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  return texture;
}

function backdrop(): CanvasTexture {
  const w = 512;
  const h = 512;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = hexOf(token("night"));
  ctx.fillRect(0, 0, w, h);
  const gradient = ctx.createRadialGradient(w * 0.5, h * 0.46, 0, w * 0.5, h * 0.5, w * 0.62);
  gradient.addColorStop(0, hexOf(token("haze1")));
  gradient.addColorStop(0.45, hexOf(token("haze2")));
  gradient.addColorStop(1, hexOf(token("night")));
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, w, h);
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  return texture;
}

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

interface Flight {
  fromPos: Vector3;
  fromTarget: Vector3;
  toPos: Vector3;
  toTarget: Vector3;
  started: number;
  duration: number;
}

interface Spark {
  a: number;
  b: number;
  t: number;
  speed: number;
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
  private amplitude = 0;
  private readonly offset = [0, 0, 0];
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
  private lines: LineSegments;
  private lineMaterial: ShaderMaterial;
  private lit: LineSegments;
  private litMaterial: ShaderMaterial;
  private sparkPoints: Points;
  private sparkMaterial: ShaderMaterial;
  private marks: Points;
  private markMaterial: ShaderMaterial;
  private dust: Points;
  private dustMaterial: ShaderMaterial;
  private haze: Sprite[] = [];
  private textures: CanvasTexture[] = [];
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

    const back = backdrop();
    this.textures.push(back);
    this.scene.background = back;
    this.scene.add(this.cloud);

    // the haze: big soft warm light behind and inside the cloud
    const hazeTexture = radial([
      [0, "rgba(255,255,255,1)"],
      [0.35, "rgba(255,255,255,0.45)"],
      [1, "rgba(255,255,255,0)"],
    ]);
    this.textures.push(hazeTexture);
    for (const [colour, opacity, scale, offset] of [
      [hexOf(token("haze0")), 0.42, 4.6, [0, -0.1, -0.4]],
      [hexOf(token("o-ember")), 0.17, 2.9, [-0.25, 0.12, -0.1]],
      [hexOf(token("o-nebula")), 0.045, 1.6, [0.1, 0.05, 0.1]],
    ] as [string, number, number, [number, number, number]][]) {
      const sprite = new Sprite(
        new SpriteMaterial({
          map: hazeTexture,
          color: new Color(colour),
          opacity,
          transparent: true,
          depthWrite: false,
          depthTest: false,
          blending: AdditiveBlending,
        }),
      );
      sprite.scale.setScalar(scale);
      sprite.position.set(...offset);
      sprite.renderOrder = -2;
      sprite.userData.base = opacity;
      this.haze.push(sprite);
      this.cloud.add(sprite);
    }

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
      uniforms: { uTime: { value: 0 }, uMotion: { value: 1 }, uPixel: { value: 1 }, uDrift: { value: 0.01 } },
      ...ADD,
    });
    this.dust = new Points(dustGeometry, this.dustMaterial);
    this.dust.renderOrder = -1;
    this.dust.frustumCulled = false;
    this.cloud.add(this.dust);

    this.lineMaterial = new ShaderMaterial({
      vertexShader: LINE_VERTEX,
      fragmentShader: LINE_FRAGMENT,
      uniforms: {
        uColor: { value: rgbColour("o-line") },
        uTint: { value: 0.92 },
        uDim: { value: 1 },
        uFogNear: { value: 1 },
        uFogFar: { value: 4 },
        uNear: { value: 0.5 },
        uTime: { value: 0 },
        uMotion: { value: 1 },
        uFlow: { value: 0 },
        uDrift: { value: 0 },
        uLineGain: { value: 1 },
      },
      ...ADD,
    });
    this.lines = new LineSegments(new BufferGeometry(), this.lineMaterial);
    this.lines.frustumCulled = false;
    this.cloud.add(this.lines);

    this.litMaterial = new ShaderMaterial({
      vertexShader: LINE_VERTEX,
      fragmentShader: LINE_FRAGMENT,
      uniforms: {
        uColor: { value: rgbColour("o2") },
        uTint: { value: 0 },
        uDim: { value: 1 },
        uFogNear: { value: 1 },
        uFogFar: { value: 4 },
        uNear: { value: 0.5 },
        uTime: { value: 0 },
        uMotion: { value: 1 },
        uFlow: { value: 1 },
        uDrift: { value: 0 },
        uLineGain: { value: 1 },
      },
      ...ADD,
    });
    this.lit = new LineSegments(new BufferGeometry(), this.litMaterial);
    this.lit.frustumCulled = false;
    this.cloud.add(this.lit);

    this.nodeMaterial = new ShaderMaterial({
      vertexShader: NODE_VERTEX,
      fragmentShader: NODE_FRAGMENT,
      uniforms: {
        uTime: { value: 0 },
        uMotion: { value: 1 },
        uScale: { value: 1 },
        uFogNear: { value: 1 },
        uFogFar: { value: 4 },
        uNear: { value: 0.5 },
        uFade: { value: 1 },
        uFocus: { value: 0 },
        // a crowded cloud adds up to more light: each memory gives a little less
        uGain: { value: 1 },
        // how far memories float (driftAmplitude in graph3d)
        uDrift: { value: 0 },
        // the small pictures: the least a memory is drawn, in pixels, and the soft dot
        uMinPx: { value: 0 },
        uSoft: { value: 0 },
      },
      ...ADD,
    });
    this.nodes = new Points(new BufferGeometry(), this.nodeMaterial);
    this.nodes.frustumCulled = false;
    this.cloud.add(this.nodes);

    this.sparkMaterial = new ShaderMaterial({
      vertexShader: SPARK_VERTEX,
      fragmentShader: shaderColours(SPARK_FRAGMENT),
      uniforms: { uScale: { value: 1 }, uSize: { value: 0.03 } },
      ...ADD,
    });
    this.sparkPoints = new Points(new BufferGeometry(), this.sparkMaterial);
    this.sparkPoints.frustumCulled = false;
    this.cloud.add(this.sparkPoints);

    this.markMaterial = new ShaderMaterial({
      vertexShader: MARK_VERTEX,
      fragmentShader: shaderColours(MARK_FRAGMENT),
      uniforms: { uScale: { value: 1 }, uTime: { value: 0 }, uMotion: { value: 1 }, uDrift: { value: 0 } },
      ...ADD,
    });
    const markGeometry = new BufferGeometry();
    markGeometry.setAttribute("position", new BufferAttribute(new Float32Array(6), 3));
    markGeometry.setAttribute("aSize", new BufferAttribute(new Float32Array(2), 1));
    markGeometry.setAttribute("aKind", new BufferAttribute(new Float32Array([0, 1]), 1));
    markGeometry.setAttribute("aSeed", new BufferAttribute(new Float32Array(2), 1));
    this.marks = new Points(markGeometry, this.markMaterial);
    this.marks.frustumCulled = false;
    this.cloud.add(this.marks);

    this.controls = new OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.075;
    this.controls.rotateSpeed = 0.55;
    this.controls.zoomSpeed = 1.6;
    this.controls.panSpeed = 0.7;
    this.controls.screenSpacePanning = true;
    this.controls.minDistance = 0.08;
    this.controls.maxDistance = 9;
    this.controls.autoRotateSpeed = this.preview ? 0.55 : 0.85;
    this.controls.enabled = !this.preview;
    this.controls.addEventListener("start", () => {
      // a hand on the picture: stop turning by itself and cancel any flight
      this.hold();
      this.flight = null;
      this.wake();
    });
    this.controls.addEventListener("change", () => this.wake());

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
    this.project();
    const slack = 6;
    if (this.matched) {
      // while searching, a match near the pointer wins over a dimmed memory under it
      const states = this.states;
      const found = pick3d(this.projected, x, y, slack * 2.5, (i) => states[i] !== MATCH);
      if (found >= 0) return found;
    }
    return pick3d(this.projected, x, y, slack);
  }

  /** Every memory's place on the canvas: x, y (CSS pixels), depth -1..1, core radius in pixels.
   * With `only`, just those memories are worked out now (the chat's dots follow a few memories
   * of a whole bank every frame); the rest keep what they had. */
  project(only?: readonly number[]): Float32Array {
    const count = this.positions.length / 3;
    if (this.projected.length !== count * 4) this.projected = new Float32Array(count * 4);
    this.camera.updateMatrixWorld();
    this.cloud.updateMatrixWorld();
    const v = new Vector3();
    const world = this.cloud.matrixWorld;
    const view = this.camera.matrixWorldInverse;
    const scale = this.height / (2 * Math.tan((FOV * Math.PI) / 360));
    const total = only ? only.length : count;
    for (let k = 0; k < total; k++) {
      const i = only ? only[k] : k;
      if (i < 0 || i >= count) continue;
      this.at(i, v);
      v.applyMatrix4(world).applyMatrix4(view);
      const dist = -v.z;
      const state = this.states[i];
      if (dist <= 0.02 || state === 3) {
        this.projected[i * 4 + 3] = 0;
        continue;
      }
      v.applyMatrix4(this.camera.projectionMatrix);
      const grow = state === MATCH ? 1.5 : state === DIMMED ? 0.62 : 1;
      this.projected[i * 4] = ((v.x + 1) / 2) * this.width;
      this.projected[i * 4 + 1] = ((1 - v.y) / 2) * this.height;
      this.projected[i * 4 + 2] = v.z;
      // the hot core is about a fifth of the sprite; pointing near it counts
      this.projected[i * 4 + 3] = Math.max(3, ((this.sizes[i] * grow * 0.2) * scale) / dist);
    }
    return this.projected;
  }

  /** Where memory `i` is now in the cloud: its place plus how far it has floated (the same
   * sums the shaders run, so picking, rings, sparks and the chat's dots stay on it). */
  private at(i: number, out: Vector3): Vector3 {
    const p = this.positions;
    const off = this.offset;
    off[0] = off[1] = off[2] = 0;
    drift(this.seeds[i] ?? 0, this.time, this.motion ? this.amplitude : 0, off);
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
    this.amplitude = driftAmplitude(positions);
    for (const material of [this.nodeMaterial, this.lineMaterial, this.litMaterial, this.markMaterial, this.dustMaterial]) {
      material.uniforms.uDrift.value = this.amplitude;
    }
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
    geometry.setAttribute("aKin", new BufferAttribute(new Float32Array(count), 1));
    this.nodes.geometry.dispose();
    this.nodes.geometry = geometry;

    // the links: each memory's strongest few, brighter for stronger links
    const edges = scene.graph.edges;
    this.drawn = strongest(count, edges, linksPerMemory3d(count));
    if (this.preview) {
      // a small picture: a share of them, each giving the light of those left out (see previewLines)
      const lines = previewLines(this.drawn, edges, positions);
      this.drawn = lines.drawn;
      this.lineBoost = lines.boost;
      this.previewLook();
    }
    let top = 0;
    for (const index of this.drawn) top = Math.max(top, strength(edges[index]));
    const linePos = new Float32Array(this.drawn.length * 6);
    const lineAlpha = new Float32Array(this.drawn.length * 2);
    const lineT = new Float32Array(this.drawn.length * 2);
    const lineEnd = new Float32Array(this.drawn.length * 6);
    const lineSeed = new Float32Array(this.drawn.length * 2);
    const density = Math.max(scene.density, 0.4);
    this.drawn.forEach((index, k) => {
      const [a, b] = edges[index];
      linePos.set(positions.subarray(a * 3, a * 3 + 3), k * 6);
      linePos.set(positions.subarray(b * 3, b * 3 + 3), k * 6 + 3);
      lineEnd.set(look.colour.subarray(a * 3, a * 3 + 3), k * 6);
      lineEnd.set(look.colour.subarray(b * 3, b * 3 + 3), k * 6 + 3);
      lineSeed[k * 2] = look.seed[a];
      lineSeed[k * 2 + 1] = look.seed[b];
      const alpha = (0.04 + 0.11 * (strength(edges[index]) / (top || 1))) * (0.55 + 0.45 * density);
      lineAlpha[k * 2] = lineAlpha[k * 2 + 1] = alpha;
      lineT[k * 2 + 1] = 1;
    });
    const lineGeometry = new BufferGeometry();
    lineGeometry.setAttribute("position", new BufferAttribute(linePos, 3));
    lineGeometry.setAttribute("aAlpha", new BufferAttribute(lineAlpha, 1));
    lineGeometry.setAttribute("aT", new BufferAttribute(lineT, 1));
    lineGeometry.setAttribute("aEnd", new BufferAttribute(lineEnd, 3));
    lineGeometry.setAttribute("aSeed", new BufferAttribute(lineSeed, 1));
    lineGeometry.userData.base = lineAlpha.slice();
    this.lines.geometry.dispose();
    this.lines.geometry = lineGeometry;
    this.pickLink = linkPicker(edges, this.drawn);

    this.nodeMaterial.uniforms.uGain.value = 0.55 + 0.45 * scene.density;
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

  setMatched(matched: Set<number> | null) {
    this.matched = matched;
    this.refreshStates();
    this.lineMaterial.uniforms.uDim.value = (matched ? 0.35 : 1) * (this.selected >= 0 ? 0.55 : 1);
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
    // the selected memory's links light up, strongest first, at most 80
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
    this.nodeMaterial.uniforms.uFocus.value = this.selected >= 0 ? 1 : 0;
    this.lineMaterial.uniforms.uDim.value = (this.matched ? 0.35 : 1) * (this.selected >= 0 ? 0.55 : 1);
    const pos = new Float32Array(mine.length * 6);
    const alpha = new Float32Array(mine.length * 2);
    const t = new Float32Array(mine.length * 2);
    const seed = new Float32Array(mine.length * 2);
    mine.forEach(({ other, weight }, k) => {
      seed[k * 2] = this.seeds[this.selected] ?? 0;
      seed[k * 2 + 1] = this.seeds[other] ?? 0;
      pos.set(this.positions.subarray(this.selected * 3, this.selected * 3 + 3), k * 6);
      pos.set(this.positions.subarray(other * 3, other * 3 + 3), k * 6 + 3);
      alpha[k * 2] = 0.3;
      alpha[k * 2 + 1] = 0.08 + 0.14 * Math.min(weight, 1);
      t[k * 2 + 1] = 1;
    });
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new BufferAttribute(pos, 3));
    geometry.setAttribute("aAlpha", new BufferAttribute(alpha, 1));
    geometry.setAttribute("aT", new BufferAttribute(t, 1));
    geometry.setAttribute("aEnd", new BufferAttribute(new Float32Array(mine.length * 6), 3));
    geometry.setAttribute("aSeed", new BufferAttribute(seed, 1));
    this.lit.geometry.dispose();
    this.lit.geometry = geometry;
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

  private homeDistance() {
    return fitDistance(1.08, this.width / Math.max(this.height, 1));
  }

  /** Back to the whole cloud, turning slowly again. */
  home(animate = true) {
    const pos = HOME_DIRECTION.clone().multiplyScalar(this.homeDistance());
    const target = new Vector3();
    this.controls.autoRotate = this.motion;
    if (animate) this.fly(pos, target, 900);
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
    const from = this.flight ? this.flight.toPos : this.camera.position;
    const offset = from.clone().sub(target);
    const distance = Math.min(Math.max(offset.length() / factor, this.controls.minDistance), this.controls.maxDistance);
    offset.setLength(distance);
    this.hold();
    this.fly(target.clone().add(offset), target.clone(), 380);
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

  /** Fly to a memory: look at it from where the camera is, coming closer if far away. */
  focus(index: number) {
    if (!this.data || index < 0 || index * 3 >= this.positions.length) return;
    this.cloud.updateMatrixWorld();
    // where it has floated to now; it keeps floating a little in the middle of the view
    const point = this.at(index, new Vector3()).applyMatrix4(this.cloud.matrixWorld);
    const offset = this.camera.position.clone().sub(this.controls.target);
    const near = focusDistance(this.data.graph.nodes.length);
    offset.setLength(Math.min(offset.length(), near));
    this.hold();
    this.fly(point.clone().add(offset), point, 1000);
  }

  private fly(toPos: Vector3, toTarget: Vector3, duration: number) {
    this.flight = {
      fromPos: this.camera.position.clone(),
      fromTarget: this.controls.target.clone(),
      toPos,
      toTarget,
      started: performance.now(),
      duration: this.motion ? duration : Math.min(duration, 1),
    };
    this.wake();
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
    const ratio = this.renderer.getPixelRatio();
    const scale = (height * ratio) / (2 * Math.tan((FOV * Math.PI) / 360));
    this.nodeMaterial.uniforms.uScale.value = scale;
    this.sparkMaterial.uniforms.uScale.value = scale;
    this.markMaterial.uniforms.uScale.value = scale;
    this.dustMaterial.uniforms.uPixel.value = ratio;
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
    this.lineMaterial.uniforms.uLineGain.value = previewLineGain(this.height, this.lineBoost);
  }

  /** Start the loop if it may run: on screen, page visible. */
  wake() {
    this.quietSince = performance.now();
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

    if (this.flight) {
      const f = this.flight;
      const t = (now - f.started) / Math.max(f.duration, 1);
      const k = easeInOut(t);
      this.camera.position.lerpVectors(f.fromPos, f.toPos, k);
      this.controls.target.lerpVectors(f.fromTarget, f.toTarget, k);
      if (t >= 1) this.flight = null;
    }
    // damping by time, not by frame, so a slow machine doesn't glide on for seconds
    this.controls.dampingFactor = 1 - Math.pow(1 - 0.075, Math.max(dt, 1 / 240) * 60);
    this.controls.update(dt);

    if (this.intro !== null) {
      const t = Math.min((now - this.intro) / 1600, 1);
      const k = 1 - Math.pow(1 - t, 3);
      this.cloud.scale.setScalar(0.3 + 0.7 * k);
      this.nodeMaterial.uniforms.uFade.value = Math.min(1, t * 1.6);
      if (t >= 1) this.intro = null;
    }

    // fog: the far side of the cloud fades into the dark
    const centre = new Vector3().setFromMatrixPosition(this.cloud.matrixWorld);
    const distance = this.camera.position.distanceTo(centre);
    for (const material of [this.nodeMaterial, this.lineMaterial, this.litMaterial]) {
      material.uniforms.uFogNear.value = Math.max(distance - 0.55, 0.05);
      material.uniforms.uFogFar.value = distance + 1.25;
      // the near fade follows the zoom: close to a memory, only what is right at the lens goes
      material.uniforms.uNear.value = Math.min(0.6, Math.max(0.12, this.camera.position.distanceTo(this.controls.target) * 0.45));
    }
    for (const material of [this.nodeMaterial, this.lineMaterial, this.litMaterial, this.markMaterial, this.dustMaterial]) {
      material.uniforms.uTime.value = this.time;
    }
    // the haze is seen from outside; inside the cloud it would wash the picture out. It never
    // breathes: nothing in the cloud gets brighter or dimmer by itself
    const outside = Math.min(Math.max((distance - 0.7) / 1.3, 0), 1);
    for (const sprite of this.haze) {
      const base = sprite.userData.base as number;
      sprite.material.opacity = base * (0.25 + 0.75 * outside * outside);
    }

    this.stepSparks(dt);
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
    const busy = this.motion || this.flight !== null || this.intro !== null;
    if (busy) this.quietSince = now;
    if (busy || now - this.quietSince < 700) this.frame = requestAnimationFrame(this.tick);
    else this.running = false;
  };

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
    if (this.fps.value < 30 && ratio > 0.75) next = Math.max(0.75, ratio * 0.75);
    else if (this.fps.value > 55 && ratio < best) next = Math.min(best, ratio / 0.8);
    if (Math.abs(next - ratio) < 0.01) return;
    this.renderer.setPixelRatio(next);
    this.width = 0; // make resize() apply the new ratio
    this.resize();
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
    for (const object of [this.nodes, this.lines, this.lit, this.sparkPoints, this.marks, this.dust]) {
      object.geometry.dispose();
    }
    for (const material of [
      this.nodeMaterial,
      this.lineMaterial,
      this.litMaterial,
      this.sparkMaterial,
      this.markMaterial,
      this.dustMaterial,
    ]) {
      material.dispose();
    }
    for (const sprite of this.haze) sprite.material.dispose();
    for (const texture of this.textures) texture.dispose();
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

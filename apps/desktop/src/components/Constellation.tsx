/**
 * The memory constellation on a canvas, in the look of the terminal's picture
 * (gary/cli/memdraw.py): warm haze behind the cloud, thin warm links that grow brighter where
 * many cross, and dots that grow bigger and brighter with their links, each with a glow. A dot's
 * hue says the memory's type and it loses colour as the memory gets older (graph.ts
 * memoryColour).
 * Wheel zooms at the pointer, dragging pans, hovering shows a tooltip, a click opens a memory.
 * Zoomed in, the memories get their words beside them (memory3d/labels.ts, as in the 3D view).
 * On a touch screen one finger pans, two fingers pinch to zoom, and a tap opens a memory.
 */

import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef } from "react";
import type { Memory } from "../lib/api";
import { useThemeStamp } from "../lib/hooks";
import { colour as token, luminance } from "../lib/theme";
import {
  between,
  closest,
  dotRadius,
  freshness,
  memoryColour,
  focus as focusCamera,
  linkCount,
  linksPerMemory,
  mix,
  pan,
  strongest,
  toScreen,
  typeColour,
  zoomAt,
  type Camera,
  type Constellation as Scene,
  type Point,
  type RGB,
} from "../lib/graph";
import { savedAt } from "../lib/graph3d";
import type { Line } from "../lib/memoryLabels";
import { LabelLayer, type Candidate } from "./memory3d/labels";
import { kindLabel, memoryDate, oneLine } from "../lib/memory";

export interface ConstellationHandle {
  zoomBy(factor: number): void;
  reset(): void;
  /** Glide to a memory and zoom in on it. */
  focus(index: number): void;
}

const HOME: Camera = { x: 0, y: 0, zoom: 1 };

function rgba([r, g, b]: RGB, alpha: number): string {
  return `rgba(${r},${g},${b},${alpha})`;
}

/** A soft round glow of one colour, drawn once and stamped wherever a dot needs it. */
function glowSprite(colour: RGB): HTMLCanvasElement {
  const size = 64;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  gradient.addColorStop(0, rgba(colour, 0.55));
  gradient.addColorStop(0.35, rgba(colour, 0.22));
  gradient.addColorStop(1, rgba(colour, 0));
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
  return canvas;
}

export const Constellation = forwardRef<
  ConstellationHandle,
  {
    scene: Scene;
    selected: number;
    matched: Set<number> | null;
    hidden: Set<number>;
    /** When this changes (other filters, a reload), the view goes back to the whole cloud. */
    resetKey?: string;
    /** How much of the picture's lower edge something covers, in pixels: a memory it glides to
     * lands in the middle of the rest. */
    covered?: number;
    /** Words beside the memories when there is room (the Memory page; not the small cards). */
    words?: boolean;
    onSelect: (index: number) => void;
  }
>(function Constellation({ scene, selected, matched, hidden, resetKey, covered = 0, words = false, onSelect }, ref) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const state = useRef({
    camera: { ...HOME },
    target: { ...HOME },
    from: null as { camera: Camera; started: number; duration: number } | null,
    width: 0,
    height: 0,
    hover: -1,
    frame: 0,
    drag: null as { x: number; y: number; moved: boolean; camera: Camera } | null,
    /** Fingers (or pens, or the mouse) on the canvas now, by pointer id. */
    pointers: new Map<number, Point>(),
    pinch: null as { distance: number; middle: Point; camera: Camera } | null,
    screen: [] as Point[],
  });
  const props = useRef({ scene, selected, matched, hidden, covered, onSelect });
  props.current = { scene, selected, matched, hidden, covered, onSelect };
  const labels = useRef<LabelLayer | null>(null);
  const labelled = useRef<{ at: number; timer: number }>({ at: 0, timer: 0 });

  // a glow per colour, drawn once; colours are rounded so a bank needs a few dozen at most
  const sprites = useRef(new Map<string, HTMLCanvasElement>());
  // each memory's colour (type and age), worked out once per scene
  const colours = useRef<{ scene: Scene | null; list: RGB[] }>({ scene: null, list: [] });
  const picked = useRef<{ key: string; lines: [number, number][] } | null>(null);

  const draw = useCallback(() => {
    const element = canvas.current;
    const s = state.current;
    const { scene, selected, matched, hidden } = props.current;
    if (!element) return;
    const ctx = element.getContext("2d");
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    const { width: w, height: h, camera } = s;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.globalCompositeOperation = "source-over";
    ctx.clearRect(0, 0, w, h);

    const count = scene.graph.nodes.length;
    const points = scene.points.map((p) => toScreen(camera, p, w, h));
    s.screen = points;

    // the haze: warm blurred light behind the cloud, following it as it moves
    const middle = toScreen(camera, [0, 0], w, h);
    const radiusX = Math.min(Math.max(toScreen(camera, [1, 0], w, h)[0] - middle[0], 120), w * 1.4);
    const radiusY = Math.min(Math.max(toScreen(camera, [0, 1], w, h)[1] - middle[1], 100), h * 1.4);
    for (const [scale, offset, colour, alpha] of [
      [1.3, [0, 0.05], token("haze-flat"), 0.62],
      [0.75, [-0.12, -0.08], token("o-ember"), 0.34],
      [0.36, [-0.1, -0.12], token("o-nebula"), 0.13],
    ] as [number, Point, RGB, number][]) {
      ctx.save();
      ctx.translate(middle[0] + offset[0] * radiusX, middle[1] + offset[1] * radiusY);
      ctx.scale(radiusX * scale, radiusY * scale);
      const gradient = ctx.createRadialGradient(0, 0, 0, 0, 0, 1);
      gradient.addColorStop(0, rgba(colour, alpha));
      gradient.addColorStop(0.55, rgba(colour, alpha * 0.45));
      gradient.addColorStop(1, rgba(colour, 0));
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.arc(0, 0, 1, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    // the links: added as light, so they grow brighter where many cross
    const per = linksPerMemory(count, camera.zoom);
    const key = `${count}:${scene.graph.edges.length}:${per}`;
    if (picked.current?.key !== key || picked.current === null) {
      const edges = scene.graph.edges;
      picked.current = {
        key,
        lines: strongest(count, edges, per).map((i) => [edges[i][0], edges[i][1]]),
      };
    }
    const searching = matched !== null;
    let alpha = (16 + 22 * scene.density) / 255;
    if (searching) alpha *= 0.55;
    // light that adds up on a dark ground; on a light one that would turn everything white
    const light = luminance(token("bg")) > 0.4;
    ctx.globalCompositeOperation = light ? "source-over" : "lighter";
    const lit = selected >= 0 ? (scene.neighbours[selected] ?? []) : [];
    const kin = new Set(selected >= 0 ? [selected, ...lit.map(({ other }) => other)] : []);
    // with a memory open the rest steps back
    if (kin.size) alpha *= 0.5;
    ctx.lineWidth = camera.zoom >= 2 ? 1.25 : 1;
    ctx.strokeStyle = light ? rgba(token("mut"), Math.min(1, alpha * 2.2)) : rgba(token("o-line"), alpha);
    ctx.beginPath();
    for (const [a, b] of picked.current.lines) {
      if (hidden.has(a) || hidden.has(b)) continue;
      ctx.moveTo(points[a][0], points[a][1]);
      ctx.lineTo(points[b][0], points[b][1]);
    }
    ctx.stroke();

    // the selected memory's links light up
    if (lit.length && !hidden.has(selected)) {
      ctx.strokeStyle = rgba(token(light ? "o" : "o2"), 0.55);
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      for (const { other } of lit) {
        if (hidden.has(other)) continue;
        ctx.moveTo(points[selected][0], points[selected][1]);
        ctx.lineTo(points[other][0], points[other][1]);
      }
      ctx.stroke();
    }

    // the glow, then the dots, least linked first so the bright ones lie on top
    if (colours.current.scene !== scene) {
      const now = Date.now();
      colours.current = {
        scene,
        list: scene.graph.nodes.map((node) =>
          memoryColour(node.fact_type, freshness(savedAt(node), now)),
        ),
      };
    }
    const colourOf = colours.current.list;
    const glowOf = (colour: RGB) => {
      const key = colour.map((c) => Math.round(c / 12) * 12).join(",");
      let sprite = sprites.current.get(key);
      if (!sprite) {
        sprite = glowSprite(key.split(",").map(Number) as RGB);
        sprites.current.set(key, sprite);
      }
      return sprite;
    };
    const order = Array.from({ length: count }, (_, i) => i).sort(
      (a, b) => scene.counts[a] - scene.counts[b] || a - b,
    );
    const visible = (p: Point, r: number) => p[0] > -r && p[1] > -r && p[0] < w + r && p[1] < h + r;
    for (const i of order) {
      if (hidden.has(i) || (searching && !matched.has(i))) continue;
      const share = scene.share[i];
      const r = dotRadius(share, scene.density, camera.zoom) * (searching ? 3.4 : 2.9);
      if (!visible(points[i], r)) continue;
      const strength = (0.45 + 0.55 * share) * (0.65 + 0.35 * scene.density);
      ctx.globalAlpha = Math.min(strength * (searching ? 1.25 : 1), 1) * (kin.size && !kin.has(i) ? 0.3 : 1) * (light ? 0.5 : 1);
      const sprite = glowOf(colourOf[i]);
      ctx.drawImage(sprite, points[i][0] - r, points[i][1] - r, r * 2, r * 2);
    }
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
    for (const i of order) {
      if (hidden.has(i)) continue;
      const share = scene.share[i];
      let r = dotRadius(share, scene.density, camera.zoom);
      let colour = colourOf[i];
      if (searching) {
        if (matched.has(i)) {
          r *= 1.3;
          colour = mix(colour, token("o2"), 0.6);
        } else {
          colour = mix(token("bg"), colour, 0.4);
          r *= 0.8;
        }
      }
      // what the open memory is linked to shows its type in full, however old it is
      if (kin.has(i)) colour = mix(colour, typeColour(scene.graph.nodes[i].fact_type), 0.55);
      if (i === s.hover && i !== selected) r *= 1.35;
      if (!visible(points[i], r + 2)) continue;
      const back = kin.size > 0 && !kin.has(i);
      ctx.globalAlpha = back ? 0.35 : 1;
      // a hair of the ground round it: links stop short of it and dots that touch stay apart
      if (r >= 3 && !back) {
        ctx.fillStyle = rgba(token("bg"), 0.9);
        ctx.beginPath();
        ctx.arc(points[i][0], points[i][1], r + 1.25, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.fillStyle = rgba(colour, 1);
      ctx.beginPath();
      ctx.arc(points[i][0], points[i][1], r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;

    // rings: the selected memory, and a faint one on the hovered
    for (const [i, ringAlpha, gap] of [
      [selected, 0.95, 7],
      [s.hover, 0.4, 5],
    ] as [number, number, number][]) {
      if (i < 0 || i >= count || hidden.has(i) || (i === s.hover && i === selected)) continue;
      const r = dotRadius(scene.share[i], scene.density, camera.zoom) + gap;
      ctx.strokeStyle = rgba(token("o2"), ringAlpha);
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(points[i][0], points[i][1], r, 0, Math.PI * 2);
      ctx.stroke();
    }

    writeLabels(points, kin);

    // the tooltip follows its dot
    const tipElement = tip.current;
    if (tipElement) {
      const i = s.hover;
      if (i >= 0 && i < count && i !== selected && !hidden.has(i) && !s.drag?.moved) {
        const [x, y] = points[i];
        const tw = tipElement.offsetWidth || 290;
        const th = tipElement.offsetHeight || 110;
        const gap = dotRadius(scene.share[i], scene.density, camera.zoom) + 12;
        let left = x + gap;
        let top = y - th / 2;
        if (left + tw > w - 8) left = x - gap - tw;
        if (left < 8) {
          // no room on either side: above the dot, or below it near the top
          left = x - tw / 2;
          top = y - gap - th >= 8 ? y - gap - th : y + gap;
        }
        left = Math.min(Math.max(left, 8), Math.max(w - tw - 8, 8));
        top = Math.min(Math.max(top, 8), Math.max(h - th - 8, 8));
        tipElement.style.opacity = "1";
        tipElement.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
      } else {
        tipElement.style.opacity = "0";
      }
    }
  }, []);

  /** The words beside the memories: chosen a few times a second while the picture moves, following
   * their dots in between. */
  const writeLabels = (points: Point[], kin: Set<number>) => {
    const layer = labels.current;
    const s = state.current;
    const { scene, selected, matched, hidden, covered } = props.current;
    if (!layer) return;
    const { width: w, height: h, camera } = s;
    const radius = (i: number) =>
      dotRadius(scene.share[i], scene.density, camera.zoom) * (matched?.has(i) ? 1.3 : 1) + (i === selected ? 8 : 0);
    layer.follow((i) => (i < points.length && !hidden.has(i) ? { x: points[i][0], y: points[i][1], r: radius(i) } : null));
    const now = performance.now();
    window.clearTimeout(labelled.current.timer);
    if (now - labelled.current.at < 160) {
      // moving: the last choice stands until the picture has been still for a moment
      labelled.current.timer = window.setTimeout(() => schedule(), 170);
      return;
    }
    labelled.current.at = now;
    const view = { left: 8, top: 8, right: w - 8, bottom: h - covered - 8 };
    const dots: Candidate[] = [];
    for (let i = 0; i < points.length; i++) {
      const [x, y] = points[i];
      if (hidden.has(i) || x < view.left || y < view.top || x > view.right || y > view.bottom) continue;
      dots.push({
        index: i,
        x,
        y,
        r: radius(i),
        visible: 1,
        main: i === selected,
        score: scene.share[i] + (i === selected ? 1000 : 0) + (kin.has(i) ? 30 : 0) + (matched?.has(i) ? 12 : 0),
      });
    }
    // only when what is in view has thinned out enough to read
    const roomy = dots.length <= 160;
    const wanted = dots.filter((d) => (kin.size ? kin.has(d.index) : matched ? matched.has(d.index) : roomy));
    const lines: Line[] =
      selected >= 0 && points[selected]
        ? [...kin].filter((i) => i !== selected && points[i]).map((i) => [...points[selected], ...points[i]] as Line)
        : [];
    layer.choose(wanted, scene.graph.nodes, { view, taken: controlsOver(box.current), dots, lines });
  };

  const schedule = useCallback(() => {
    const s = state.current;
    if (s.frame) return;
    s.frame = requestAnimationFrame((now) => {
      s.frame = 0;
      if (s.from) {
        const t = (now - s.from.started) / s.from.duration;
        s.camera = between(s.from.camera, s.target, t);
        if (t >= 1) s.from = null;
      }
      draw();
      if (s.from) schedule();
    });
  }, [draw]);

  const glide = useCallback(
    (target: Camera, duration = 320) => {
      const s = state.current;
      s.target = target;
      s.from = { camera: { ...s.camera }, started: performance.now(), duration };
      schedule();
    },
    [schedule],
  );

  useImperativeHandle(
    ref,
    () => ({
      zoomBy(factor: number) {
        const s = state.current;
        glide(
          zoomAt(
            s.from ? s.target : s.camera,
            factor,
            [s.width / 2, s.height / 2],
            s.width,
            s.height,
          ),
        );
      },
      reset() {
        glide({ ...HOME }, 420);
      },
      focus(index: number) {
        const s = state.current;
        const point = props.current.scene.points[index];
        if (!point) return;
        // zoom in on a big cloud, but not so far that a small one leaves the screen
        const count = props.current.scene.graph.nodes.length;
        const zoom = Math.min(Math.max(Math.sqrt(count) / 7, 1), 2.6);
        const to = focusCamera(point, Math.max(s.camera.zoom, zoom));
        glide(pan(to, 0, -props.current.covered / 2, s.width, s.height), 520);
      },
    }),
    [glide],
  );

  // other filters: show the whole cloud again
  useEffect(() => {
    const s = state.current;
    s.camera = { ...HOME };
    s.target = { ...HOME };
    s.from = null;
    s.hover = -1;
    schedule();
  }, [resetKey, schedule]);

  // redraw on anything that changes the picture, the theme's colours too
  const stamp = useThemeStamp();
  useEffect(() => {
    picked.current = null;
    labelled.current.at = 0;
    schedule();
  }, [scene, selected, matched, hidden, covered, schedule]);
  // other memories: the words of the old ones go
  useEffect(() => labels.current?.clear(), [scene]);
  useEffect(() => {
    colours.current = { scene: null, list: [] };
    sprites.current.clear();
    labels.current?.colours("bg");
    schedule();
  }, [stamp, schedule]);

  // the canvas follows the size of its box
  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const layer = words ? new LabelLayer(element, "bg", (i) => colours.current.list[i]) : null;
    const waiting = labelled.current;
    labels.current = layer;
    const fit = () => {
      const s = state.current;
      const dpr = window.devicePixelRatio || 1;
      s.width = element.clientWidth;
      s.height = element.clientHeight;
      if (canvas.current) {
        canvas.current.width = Math.round(s.width * dpr);
        canvas.current.height = Math.round(s.height * dpr);
      }
      draw();
    };
    fit();
    // For the end-to-end tests: where each memory is on the screen, and how linked it is.
    Object.assign(element, {
      garyPoints: () =>
        state.current.screen.map(([x, y], i) => ({ x, y, links: props.current.scene.counts[i] })),
    });
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => {
      observer.disconnect();
      window.clearTimeout(waiting.timer);
      layer?.dispose();
      labels.current = null;
    };
  }, [draw, words]);

  useEffect(() => () => cancelAnimationFrame(state.current.frame), []);

  const at = (event: { clientX: number; clientY: number }): Point => {
    const rect = canvas.current!.getBoundingClientRect();
    return [event.clientX - rect.left, event.clientY - rect.top];
  };

  const hit = (point: Point): number => {
    const s = state.current;
    const { scene, hidden, matched } = props.current;
    // the words beside a memory open it too
    const read = labels.current?.hit(...point) ?? -1;
    if (read >= 0 && !hidden.has(read)) return read;
    const within = Math.max(10, dotRadius(1, scene.density, s.camera.zoom) + 6);
    const index = closest(s.screen, point, within);
    if (index < 0 || hidden.has(index)) return -1;
    if (matched && !matched.has(index)) {
      // while searching, a match nearby wins over a dimmed memory under the pointer
      const near = s.screen.map((p, i) =>
        matched.has(i) && !hidden.has(i) ? p : [-1e9, -1e9],
      ) as Point[];
      const found = closest(near, point, within * 1.6);
      return found >= 0 ? found : index;
    }
    return index;
  };

  const setHover = (index: number) => {
    const s = state.current;
    if (s.hover === index) return;
    s.hover = index;
    const node = index >= 0 ? props.current.scene.graph.nodes[index] : null;
    if (tip.current && node) fillTip(tip.current, node);
    if (canvas.current) canvas.current.style.cursor = index >= 0 ? "pointer" : "grab";
    schedule();
  };

  return (
    <div
      className="constellation"
      ref={box}
      data-testid="constellation"
      tabIndex={0}
      aria-label="Memory constellation. Arrows pan, plus and minus zoom, zero resets."
      onKeyDown={(event) => {
        const s = state.current;
        const step = 60;
        const moves: Record<string, Point> = {
          ArrowLeft: [step, 0],
          ArrowRight: [-step, 0],
          ArrowUp: [0, step],
          ArrowDown: [0, -step],
        };
        if (moves[event.key]) {
          event.preventDefault();
          const [dx, dy] = moves[event.key];
          glide(pan(s.from ? s.target : s.camera, dx, dy, s.width, s.height), 180);
        } else if (event.key === "+" || event.key === "=") {
          glide(zoomAt(s.camera, 1.4, [s.width / 2, s.height / 2], s.width, s.height));
        } else if (event.key === "-") {
          glide(zoomAt(s.camera, 1 / 1.4, [s.width / 2, s.height / 2], s.width, s.height));
        } else if (event.key === "0") {
          glide({ ...HOME }, 420);
        } else if (event.key === "Escape") {
          props.current.onSelect(-1);
        }
      }}
    >
      <canvas
        ref={canvas}
        style={{ cursor: "grab" }}
        onWheel={(event) => {
          const s = state.current;
          const factor = Math.exp(-Math.max(Math.min(event.deltaY, 120), -120) * 0.0022);
          const base = s.from ? s.target : s.camera;
          glide(zoomAt(base, factor, at(event), s.width, s.height), 140);
        }}
        onPointerDown={(event) => {
          const s = state.current;
          (event.target as HTMLElement).setPointerCapture(event.pointerId);
          s.pointers.set(event.pointerId, at(event));
          if (s.pointers.size === 2) {
            // a second finger: stop panning and pinch instead; lifting won't open a memory
            const [a, b] = [...s.pointers.values()];
            s.pinch = { distance: gap(a, b), middle: midpoint(a, b), camera: { ...s.camera } };
            s.from = null;
            s.drag = null;
            return;
          }
          if (s.pointers.size > 2) return;
          s.drag = { x: event.clientX, y: event.clientY, moved: false, camera: { ...s.camera } };
        }}
        onPointerMove={(event) => {
          const s = state.current;
          if (s.pointers.has(event.pointerId)) s.pointers.set(event.pointerId, at(event));
          if (s.pinch && s.pointers.size >= 2) {
            const [a, b] = [...s.pointers.values()];
            const middle = midpoint(a, b);
            const zoomed = zoomAt(
              s.pinch.camera,
              gap(a, b) / Math.max(s.pinch.distance, 1),
              s.pinch.middle,
              s.width,
              s.height,
            );
            s.camera = s.target = pan(
              zoomed,
              middle[0] - s.pinch.middle[0],
              middle[1] - s.pinch.middle[1],
              s.width,
              s.height,
            );
            schedule();
            return;
          }
          if (s.drag) {
            const dx = event.clientX - s.drag.x;
            const dy = event.clientY - s.drag.y;
            if (!s.drag.moved && Math.hypot(dx, dy) < 4) return;
            s.drag.moved = true;
            s.from = null;
            s.camera = s.target = pan(s.drag.camera, dx, dy, s.width, s.height);
            if (canvas.current) canvas.current.style.cursor = "grabbing";
            schedule();
            return;
          }
          if (event.pointerType !== "touch") setHover(hit(at(event)));
        }}
        onPointerUp={(event) => {
          const s = state.current;
          s.pointers.delete(event.pointerId);
          if (s.pinch) {
            if (s.pointers.size < 2) s.pinch = null;
            // the finger left on the glass pans on from where it is, without opening anything
            const [rest] = [...s.pointers.values()];
            const rect = canvas.current!.getBoundingClientRect();
            s.drag = rest
              ? { x: rect.left + rest[0], y: rect.top + rest[1], moved: true, camera: { ...s.camera } }
              : null;
            return;
          }
          const drag = s.drag;
          s.drag = null;
          if (drag && !drag.moved) props.current.onSelect(hit(at(event)));
          setHover(event.pointerType === "touch" ? -1 : hit(at(event)));
        }}
        onPointerCancel={(event) => {
          const s = state.current;
          s.pointers.delete(event.pointerId);
          if (s.pointers.size < 2) s.pinch = null;
          s.drag = null;
        }}
        onPointerLeave={(event) => {
          if (!state.current.drag && event.pointerType !== "touch") setHover(-1);
        }}
        onDoubleClick={(event) => {
          const s = state.current;
          glide(zoomAt(s.camera, 2, at(event), s.width, s.height), 300);
        }}
      />
      <div className="mtip" ref={tip} data-testid="memory-tooltip" />
    </div>
  );
});

function gap(a: Point, b: Point): number {
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}

function midpoint(a: Point, b: Point): Point {
  return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
}

/** Where the page's controls lie over the picture, in its own coordinates: words keep clear. */
export function controlsOver(element: HTMLElement | null) {
  if (!element) return [];
  const box = element.getBoundingClientRect();
  return [...(element.parentElement?.querySelectorAll(".mlegend, .mkey, .mzoom, .mflat, .mhint") ?? [])].map((over) => {
    const r = over.getBoundingClientRect();
    return { left: r.left - box.left, top: r.top - box.top, right: r.right - box.left, bottom: r.bottom - box.top };
  });
}

/** The tooltip's content, written straight into its element: it changes on every hover. */
export function fillTip(element: HTMLDivElement, node: Memory) {
  element.replaceChildren();
  const head = document.createElement("div");
  head.className = "mtip-h";
  const kind = document.createElement("i");
  kind.className = `chip ${node.fact_type ?? "world"}`;
  kind.textContent = kindLabel(node.fact_type);
  const when = document.createElement("span");
  when.textContent = memoryDate(node);
  head.append(kind, when);
  const text = document.createElement("p");
  const line = oneLine(node.text);
  text.textContent = line.length > 180 ? `${line.slice(0, 178)}…` : line;
  const foot = document.createElement("div");
  foot.className = "mtip-f";
  const links = linkCount(node);
  foot.textContent = `${links} ${links === 1 ? "link" : "links"} · click to open`;
  element.append(head, text, foot);
}

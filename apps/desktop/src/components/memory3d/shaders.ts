/**
 * What the 3D memory view is drawn with (stage.ts): the shaders, how they blend, and the theme's
 * colours in them. Sizes are CSS pixels until `uPixel` makes them the canvas's.
 */

import { AddEquation, Color, CustomBlending, OneFactor, OneMinusSrcAlphaFactor } from "three";
import { CORE_GLSL, DRIFT_GLSL } from "../../lib/graph3d";
import { colour as token, inkOn, isDefaultLook, mixRgb } from "../../lib/theme";

/** Shared by the two ways a memory is drawn: where it is, how large, how bright. */
export const NODE_COMMON = /* glsl */ `
attribute float aSize;
attribute vec3 aColor;
attribute float aBright;
attribute float aSeed;
attribute float aRecent;
attribute float aState;
attribute float aKin;
attribute float aCrowd;
uniform float uFocus;
uniform float uOut;
uniform float uMany;
uniform float uTime;
uniform float uMotion;
uniform float uScale;
uniform float uPixel;
uniform float uFogNear;
uniform float uFogFar;
uniform float uFogFloor;
uniform float uFade;
uniform float uNear;
${DRIFT_GLSL}
${CORE_GLSL}
// the newest memories stay a little lighter, in their own hue (their type)
vec3 lifted() {
  vec3 lift = min(aColor * 1.3 + vec3(0.14), vec3(1.0));
  return mix(aColor, lift, clamp(aRecent * 0.35, 0.0, 1.0));
}
// a search dims what does not match, but never the open memory and what it is linked to
bool dimmed() { return aState > 1.5 && aState < 2.5 && aKin * uFocus < 0.5; }
float grown() {
  return aState > 2.5 ? 0.0 : dimmed() ? 0.62 : aState > 0.5 && aState < 1.5 ? 1.5 : 1.0;
}
// how much of it depth leaves: the open memory's own neighbours are never lost in the dark
float depthLeft(float dist) {
  float fog = 1.0 - smoothstep(uFogNear, uFogFar, dist);
  return max(mix(uFogFloor, 1.0, fog), 0.92 * aKin * uFocus);
}
// memories that come very close to the camera fade away instead of filling the screen
float lensLeft(float dist) { return smoothstep(uNear * 0.3, uNear, dist); }
// how far its size has left perspective behind. A whole bank from afar is light; its discs come as
// the camera goes in
float sized(float r) { return solidness(r) * (1.0 - uMany * smoothstep(0.15, 0.95, uOut)); }
// how much of a disc it is: large enough, and not so far back that it would be a dark spot (there
// it is a faint light again)
float discness(float r, float dist) {
  return sized(r) * smoothstep(0.1, 0.4, depthLeft(dist)) * smoothstep(0.35, 0.9, lensLeft(dist));
}
`;

export const NODE_VERTEX = /* glsl */ `
${NODE_COMMON}
uniform float uMinPx;
uniform float uGain;
varying float vGlow;
uniform float uGlow;
varying vec3 vColor;
varying float vAlpha;
varying float vHot;
varying float vPx;
varying float vCore;
varying float vSolid;
void main() {
  // each memory floats a little around its place; its size and brightness never change
  vec4 mv = modelViewMatrix * vec4(position + drift(aSeed), 1.0);
  float dist = -mv.z;
  float alpha = aBright * 0.86 + 0.2 * aRecent;
  vec3 col = lifted();
  if (aState > 2.5) alpha = 0.0;
  else if (dimmed()) {
    alpha *= 0.16;
    col = mix(col, vec3(0.42, 0.25, 0.14), 0.6);
  } else if (aState > 0.5 && aState < 1.5) {
    alpha = max(alpha, 1.0);
    col = mix(col, vec3(1.0, 0.76, 0.42), 0.35);
  }
  alpha *= depthLeft(dist) * lensLeft(dist) * uFade * uGain;
  // with a memory open, it and its neighbours stay bright and the rest steps back
  alpha *= mix(1.0, 0.4 + 0.6 * aKin, uFocus);
  // raw: the size perspective gives it (CSS pixels). The dot grows slower from a few pixels on
  // (coreRadius), and its glow shrinks to a thin one round the disc it becomes
  float raw = aSize * grown() * uScale / max(dist, 0.03);
  float core = coreRadius(raw);
  float solid = uMinPx > 0.0 ? 0.0 : discness(core, dist);
  // also on its way out past the lens, where it would else swell into a blur as large as perspective
  // makes it
  float px = mix(raw, core * 6.4, uMinPx > 0.0 ? 0.0 : sized(core)) * uPixel;
  alpha *= mix(1.0, 0.7, solid);
  alpha *= mix(1.0, aCrowd, uOut);
  // a small picture (uMinPx 0 on the Memory page): a memory under uMinPx pixels is drawn that
  // big with the same light spread over it, as a scaled-down Memory page would show it
  if (px < uMinPx) {
    alpha *= px * px / (uMinPx * uMinPx);
    px = uMinPx;
  }
  vPx = px;
  vGlow = mix(uGlow, 1.0, solid);
  vCore = core * uPixel * 2.0 / max(px, 0.001);
  vSolid = solid;
  // one that gives no light (right at the lens, or lost in the dark) is not drawn: inside a whole
  // bank those were hundreds of the largest squares on the screen, all of them empty
  bool drawn = aState < 2.5 && (alpha > 0.004 || uMinPx > 0.0);
  gl_PointSize = drawn ? clamp(px, 0.0, 220.0) : 0.0;
  vColor = col;
  vAlpha = alpha;
  vHot = clamp((aBright - 0.4) / 0.6 + aRecent * 0.3, 0.0, 1.0);
  gl_Position = projectionMatrix * mv;
}`;

export const NODE_FRAGMENT = /* glsl */ `
uniform float uSoft;
varying float vGlow;
varying vec3 vColor;
varying float vAlpha;
varying float vHot;
varying float vPx;
varying float vCore;
varying float vSolid;
void main() {
  vec2 c = gl_PointCoord * 2.0 - 1.0;
  float d = length(c);
  if (d > 1.0) discard;
  // a small hot core, a tight inner glow and a wide soft one that fades to nothing at the edge
  float edge = clamp(2.0 / vPx, 0.03, 0.12);
  float core = (1.0 - smoothstep(vCore - edge, vCore + edge, d)) * (1.0 - vSolid);
  float inner = exp(-d * d * 34.0) * (1.0 - vSolid);
  float outer = exp(-d * d * 6.5) * (1.0 - d * d);
  // the core whitens a little on the most linked, but keeps the type's hue
  vec3 hot = mix(vColor, vec3(1.0, 0.93, 0.8), 0.06 + 0.28 * vHot);
  vec3 col = hot * core + vColor * (inner * 0.55 + outer * 0.32) * vGlow;
  // a few pixels wide, the core falls between pixels and the dot sparkles as it floats: in a
  // small picture (uSoft 1) it is a soft dot with about the same light instead
  float soft = uSoft * (1.0 - smoothstep(2.5, 6.0, vPx));
  col = mix(col, mix(vColor, hot, 0.5) * (1.0 - d * d) * 0.16, soft);
  gl_FragColor = vec4(col * vAlpha, 1.0);
}`;

/** A memory with a size: a crisp disc in its own colour, lighter towards the top, with a hair of
 * dark round it so links stop short of it and discs that overlap stay apart. */
export const DISC_VERTEX = /* glsl */ `
${NODE_COMMON}
varying vec3 vColor;
varying float vAlpha;
varying float vR;
varying float vHalf;
varying float vLeft;
void main() {
  vec4 mv = modelViewMatrix * vec4(position + drift(aSeed), 1.0);
  float dist = -mv.z;
  float r = coreRadius(aSize * grown() * uScale / max(dist, 0.03));
  float a = discness(r, dist) * uFade;
  // depth and the open memory take its colour towards the dark; it stays opaque, or the links
  // behind it would show through
  float left = depthLeft(dist) * mix(1.0, 0.34 + 0.66 * aKin, uFocus);
  if (dimmed()) left *= 0.4;
  vLeft = left * mix(0.72 + 0.28 * aBright, 1.0, aKin * uFocus);
  vColor = aState > 0.5 && aState < 1.5 ? mix(lifted(), vec3(1.0, 0.76, 0.42), 0.2) : lifted();
  vAlpha = a;
  vR = r * uPixel;
  vHalf = vR + 2.0 * uPixel;
  gl_PointSize = a > 0.01 && aState < 2.5 ? vHalf * 2.0 : 0.0;
  gl_Position = a > 0.01 && aState < 2.5 ? projectionMatrix * mv : vec4(2.0, 2.0, 2.0, 1.0);
  // the open memory and its neighbours lie over the dimmed ones, and their links in between
  // (LINE_VERTEX): a dimmed disc on a lit link looked like a stop on the way
  if (aKin * uFocus > 0.5) gl_Position.z = (0.004 * gl_Position.z / gl_Position.w - 0.99) * gl_Position.w;
}`;

export const DISC_FRAGMENT = /* glsl */ `
uniform vec3 uGround;
uniform float uPixel;
varying vec3 vColor;
varying float vAlpha;
varying float vR;
varying float vHalf;
varying float vLeft;
void main() {
  vec2 c = (gl_PointCoord * 2.0 - 1.0) * vHalf;
  float d = length(c);
  float disc = 1.0 - smoothstep(vR - 0.6, vR + 0.6, d);
  float rim = 1.0 - smoothstep(vR + 0.2 * uPixel, vR + 1.1 * uPixel, d);
  float a = rim * vAlpha;
  if (a < 0.02) discard;
  float up = 0.5 - 0.5 * c.y / vR;
  vec3 body = vColor * mix(0.8, 1.08, up);
  vec3 col = mix(uGround, min(body, vec3(1.0)), disc * vLeft);
  gl_FragColor = vec4(col * a, a);
}`;

/**
 * A link: a quad as long as the link and a few pixels wide, with soft edges. Both ends float with
 * their memories (the same seeds), so a link never comes loose. A long one is faint in the middle:
 * where it comes from and goes to matters, and dozens crossing the picture were a tangle.
 */
export const LINE_VERTEX = /* glsl */ `
attribute vec2 corner;
attribute vec3 aFrom;
attribute vec3 aTo;
attribute vec2 aSeeds;
attribute vec3 aFromColor;
attribute vec3 aToColor;
attribute vec2 aAlpha;
attribute float aCrowd;
uniform float uOut;
uniform float uFogNear;
uniform float uFogFar;
uniform float uFogFloor;
uniform float uNear;
uniform float uTime;
uniform float uMotion;
uniform float uLineGain;
uniform float uWidth;
uniform float uPixel;
uniform float uKeep;
uniform float uFront;
uniform vec2 uView;
varying float vAlpha;
varying float vT;
varying float vSide;
varying float vHalf;
varying float vLong;
varying vec3 vEnd;
${DRIFT_GLSL}
void main() {
  vec4 a = modelViewMatrix * vec4(aFrom + drift(aSeeds.x), 1.0);
  vec4 b = modelViewMatrix * vec4(aTo + drift(aSeeds.y), 1.0);
  // an end behind the camera is cut where the link passes it, or the quad would turn inside out
  float cut = -0.02;
  float ta = 0.0;
  float tb = 1.0;
  if (a.z > cut && b.z > cut) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  if (a.z > cut) ta = (cut - a.z) / (b.z - a.z);
  if (b.z > cut) tb = (cut - a.z) / (b.z - a.z);
  vec4 va = mix(a, b, ta);
  vec4 vb = mix(a, b, tb);
  vec4 ca = projectionMatrix * va;
  vec4 cb = projectionMatrix * vb;
  vec2 along = (cb.xy / cb.w - ca.xy / ca.w) * uView * 0.5;
  float len = length(along);
  vec2 dir = len > 0.001 ? along / len : vec2(1.0, 0.0);
  vec4 at = corner.x < 0.5 ? ca : cb;
  float dist = corner.x < 0.5 ? -va.z : -vb.z;
  vT = corner.x < 0.5 ? ta : tb;
  vHalf = uWidth * uPixel * 0.5;
  float reach = vHalf + 0.75;
  vSide = corner.y * reach;
  at.xy += vec2(-dir.y, dir.x) * vSide / (uView * 0.5) * at.w;
  float fog = 1.0 - smoothstep(uFogNear, uFogFar, dist);
  // a link fades with the memory at its end when that is right at the camera, as the memory does
  float near = smoothstep(uNear * 0.3, uNear, dist);
  // links add up to white in the middle of a big topic too, seen from afar
  float strength = (corner.x < 0.5 ? aAlpha.x : aAlpha.y) * mix(1.0, aCrowd, uOut);
  vAlpha = strength * uLineGain * max(mix(uFogFloor * 0.15, 1.0, fog * fog), uKeep) * near;
  vLong = smoothstep(140.0, 620.0, len / uPixel);
  vEnd = corner.x < 0.5 ? aFromColor : aToColor;
  if (uFront > 0.5) at.z = -0.98 * at.w;
  gl_Position = at;
  // too faint to see from end to end: no pixels for it
  float ends = max(aAlpha.x, aAlpha.y) * uLineGain;
  float nearest = 1.0 - smoothstep(uFogNear, uFogFar, min(-va.z, -vb.z));
  if (ends * max(mix(uFogFloor * 0.15, 1.0, nearest * nearest), uKeep) < 0.004) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
}`;

export const LINE_FRAGMENT = /* glsl */ `
uniform vec3 uColor;
uniform float uTint;
uniform float uDim;
uniform float uTime;
uniform float uMotion;
uniform float uFlow;
uniform float uHollow;
uniform float uPixel;
uniform vec2 uView;
varying float vAlpha;
varying float vT;
varying float vSide;
varying float vHalf;
varying float vLong;
varying vec3 vEnd;
void main() {
  // under a pixel wide it is a pixel with less light, never a broken line
  float wide = max(vHalf, 0.5);
  float line = clamp(wide + 0.5 - abs(vSide), 0.0, 1.0) * min(1.0, vHalf * 2.0);
  // on the selected memory's links, a band of light runs outwards
  float band = pow(1.0 - fract(vT - uTime * 0.42), 7.0);
  float middle = 4.0 * vT * (1.0 - vT);
  // one that leaves the picture fades out at the edge instead of being cut there
  vec2 rim = min(gl_FragCoord.xy, uView - gl_FragCoord.xy) / uPixel;
  line *= smoothstep(-8.0, 56.0, min(rim.x, rim.y));
  float a = vAlpha * uDim * line * (1.0 - uHollow * vLong * middle) * (1.0 + uFlow * uMotion * 1.4 * band);
  // a plain link takes the colours of the memories at its ends; a lit one leaves the open memory
  // in orange and arrives in its neighbour's colour
  gl_FragColor = vec4(mix(uColor, vEnd, uTint * mix(1.0, vT, uFlow)) * a, 1.0);
}`;

export const SPARK_VERTEX = /* glsl */ `
attribute float aLife;
uniform float uScale;
uniform float uPixel;
uniform float uSize;
varying float vAlpha;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vAlpha = aLife;
  // a spark stays a spark: close in it would be a ball of light larger than the memories
  gl_PointSize = aLife > 0.0 ? clamp(uSize * uScale / max(-mv.z, 0.03), 1.5, 13.0) * uPixel : 0.0;
  gl_Position = projectionMatrix * mv;
}`;

export const SPARK_FRAGMENT = /* glsl */ `
varying float vAlpha;
void main() {
  float d = length(gl_PointCoord * 2.0 - 1.0);
  if (d > 1.0) discard;
  float a = (exp(-d * d * 10.0) + (1.0 - smoothstep(0.1, 0.22, d))) * vAlpha;
  gl_FragColor = vec4(vec3(/*SPARK*/) * a, 1.0);
}`;

export const MARK_VERTEX = /* glsl */ `
attribute float aSize;
attribute float aKind;
attribute float aSeed;
uniform float uScale;
uniform float uPixel;
uniform float uTime;
uniform float uMotion;
varying float vKind;
varying float vHalf;
varying float vRing;
${DRIFT_GLSL}
${CORE_GLSL}
void main() {
  // the ring floats with the memory it marks, a few pixels outside its dot at any zoom
  vec4 mv = modelViewMatrix * vec4(position + drift(aSeed), 1.0);
  vKind = aKind;
  float r = coreRadius(aSize * uScale / max(-mv.z, 0.03));
  vRing = (max(r, 2.0) + (aKind < 0.5 ? 5.5 : 4.0)) * uPixel;
  vHalf = vRing + 16.0 * uPixel;
  gl_PointSize = aSize > 0.0 ? vHalf * 2.0 : 0.0;
  gl_Position = projectionMatrix * mv;
}`;

export const MARK_FRAGMENT = /* glsl */ `
uniform float uTime;
uniform float uMotion;
uniform float uPixel;
varying float vKind;
varying float vHalf;
varying float vRing;
float stroke(float d, float r, float wide) {
  return clamp(wide * 0.5 + 0.5 - abs(d - r), 0.0, 1.0);
}
void main() {
  float d = length(gl_PointCoord * 2.0 - 1.0) * vHalf;
  float a;
  if (vKind < 0.5) {
    // selected: a steady ring and a slow, thin ripple going out from it
    float t = fract(uTime * 0.4);
    a = stroke(d, vRing, 1.75 * uPixel) + stroke(d, vRing + 14.0 * uPixel * t, 1.0 * uPixel) * (1.0 - t) * 0.4 * uMotion;
  } else {
    a = stroke(d, vRing, 1.25 * uPixel) * 0.6;
  }
  if (a <= 0.0) discard;
  gl_FragColor = vec4(vec3(/*MARK*/) * a, a);
}`;

export const DUST_VERTEX = /* glsl */ `
attribute float aSeed;
uniform float uTime;
uniform float uMotion;
uniform float uPixel;
uniform float uOut;
varying float vAlpha;
${DRIFT_GLSL}
void main() {
  // dust floats too, a little further than the memories, and keeps its brightness
  vec4 mv = modelViewMatrix * vec4(position + 3.0 * drift(aSeed), 1.0);
  // seen from inside the cloud it would pass for memories, so it goes away
  vAlpha = (0.1 + 0.14 * aSeed) * uOut;
  gl_PointSize = (1.1 + 1.4 * aSeed) * uPixel;
  gl_Position = projectionMatrix * mv;
}`;

export const DUST_FRAGMENT = /* glsl */ `
varying float vAlpha;
void main() {
  float d = length(gl_PointCoord * 2.0 - 1.0);
  if (d > 1.0) discard;
  float a = (1.0 - d * d) * vAlpha;
  gl_FragColor = vec4(vec3(/*DUST*/) * a, 1.0);
}`;

export const ADD = {
  transparent: true,
  depthWrite: false,
  depthTest: false,
  blending: CustomBlending,
  blendEquation: AddEquation,
  blendSrc: OneFactor,
  blendDst: OneFactor,
};
/** Drawn over what is there, with depth: the discs. */
export const OVER = {
  transparent: true,
  depthWrite: true,
  depthTest: true,
  blending: CustomBlending,
  blendEquation: AddEquation,
  blendSrc: OneFactor,
  blendDst: OneMinusSrcAlphaFactor,
};

/**
 * The ground: the night the cloud floats in, with warm light where the cloud is. One quad, worked
 * out per pixel with a grain finer than one step of the screen's colours: stretched textures and
 * big transparent sprites showed as rings and blotches of brown.
 */
export const GROUND_VERTEX = /* glsl */ `
void main() { gl_Position = vec4(position.xy, 0.0, 1.0); }`;
export const GROUND_FRAGMENT = /* glsl */ `
uniform vec3 uNight;
uniform vec3 uHaze;
uniform vec3 uEmber;
uniform vec2 uMiddle;
uniform float uUnit;
uniform float uWarm;
float grain(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * 0.1031);
  q += dot(q, q.yzx + 33.33);
  return fract((q.x + q.y) * q.z);
}
void main() {
  vec2 p = (gl_FragCoord.xy - uMiddle) / uUnit;
  float d2 = dot(p, p);
  vec3 col = mix(uNight, uHaze, uWarm * (0.24 * exp(-d2 * 0.6) + 0.12 * exp(-d2 * 0.14)));
  vec2 q = p - vec2(-0.22, 0.12);
  col += uEmber * uWarm * 0.05 * exp(-dot(q, q) * 1.6);
  col += (grain(gl_FragCoord.xy) + grain(gl_FragCoord.xy + 71.7) - 1.0) / 255.0;
  gl_FragColor = vec4(col, 1.0);
}`;

/**
 * The shaders' colours in the active theme: Gary's own numbers exactly in his theme, else the
 * theme's (the sparks and rings in its light accent, the dust in its link colour).
 */
export function shaderColours(source: string): string {
  const own = isDefaultLook();
  const glsl = (c: readonly number[]) => c.map((v) => (v / 255).toFixed(3)).join(", ");
  const of = (name: string, exact: string) => (own ? exact : glsl(token(name)));
  return source
    .replace("/*SPARK*/", own ? "1.0, 0.78, 0.46" : glsl(mixRgb(token("o"), inkOn("night"), 0.45)))
    .replace("/*MARK*/", own ? "1.0, 0.886, 0.761" : glsl(mixRgb(token("o"), inkOn("night"), 0.7)))
    .replace("/*DUST*/", of("o-line", "0.95, 0.62, 0.34"));
}
export const rgbColour = (name: string) => {
  const [r, g, b] = token(name);
  return new Color(r / 255, g / 255, b / 255);
};

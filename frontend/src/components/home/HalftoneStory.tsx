"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import * as THREE from "three";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ArrowDown } from "lucide-react";
import { useLocale } from "@/hooks/useLocale";
import {
  buildMultiPoseHalftoneGrid,
  computeGridColumns,
  loadAllPoseImages,
  POSE_URLS,
  type MultiPoseHalftoneData,
  type PoseName,
} from "./halftoneSampler";

gsap.registerPlugin(ScrollTrigger);
ScrollTrigger.config({ ignoreMobileResize: true });

export interface HalftoneStoryProps {
  onHeroRevealChange?: (
    revealed: boolean,
    isStaticFallback: boolean,
    isPinkBackdrop?: boolean,
  ) => void;
}

const TEAR_COUNT = 30;
const FIST_BURST_COUNT = 72;

const STORY_CAPTIONS = [
  { start: 0.0, end: 0.25, text: "home.story.s1" },
  { start: 0.25, end: 0.5, text: "home.story.s2" },
  { start: 0.5, end: 0.75, text: "home.story.s3" },
  {
    start: 0.75,
    end: 1.0,
    text: "home.story.s4",
  },
] as const;

function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

function smoothstep(edge0: number, edge1: number, x: number): number {
  const t = clamp01((x - edge0) / (edge1 - edge0));
  return t * t * (3 - 2 * t);
}

/**
 * Computes sequential morph transitions across the 4 poses (Hurt -> Alone -> Rising -> Strong)
 * followed by a direct smooth hand-off into the existing hero section.
 */
function computeChapterState(progress: number) {
  const p = clamp01(progress);
  const t12 = smoothstep(0.16, 0.34, p);
  const t23 = smoothstep(0.44, 0.62, p);
  const t34 = smoothstep(0.72, 0.86, p);
  const handOff = smoothstep(0.91, 0.985, p);

  const w1 = 1 - t12;
  const w2 = t12 * (1 - t23);
  const w3 = t23 * (1 - t34);
  const w4 = t34 * (1 - handOff);

  return { t12, t23, t34, handOff, w1, w2, w3, w4 };
}

/* ==========================================================================
   MAIN HALFTONE GRID SHADERS (4 poses on the same strict 160-column grid)
   ========================================================================== */
const GRID_VERTEX_SHADER = /* glsl */ `
  attribute vec4 aPoseSize;
  attribute vec4 aPoseOpacity;
  attribute vec4 aPoseDensity;
  attribute vec2 aHurtMask;
  attribute float aNormY;
  attribute vec3 aRandom;

  uniform float uTime;
  uniform float uPixelRatio;
  uniform float uCellPx;
  uniform float uTrans12;
  uniform float uTrans23;
  uniform float uTrans34;
  uniform float uHandOff;
  uniform float uW1;
  uniform float uW2;
  uniform float uW3;
  uniform float uW4;
  uniform vec2 uHurtTorso;

  varying float vOpacity;
  varying float vPointPx;

  // Soft bottom-to-top sweep
  float staggerTransition(float tRaw, float normY) {
    float delay = clamp(normY * 0.38, 0.0, 0.38);
    float u = clamp((tRaw - delay) / 0.62, 0.0, 1.0);
    return u * u * (3.0 - 2.0 * u);
  }

  void main() {
    float t12 = staggerTransition(uTrans12, aNormY);
    float t23 = staggerTransition(uTrans23, aNormY);
    float t34 = staggerTransition(uTrans34, aNormY);

    // Every dot stays in its own grid cell; only size, opacity, and density ease smoothly
    float sz = mix(aPoseSize.x, aPoseSize.y, t12);
    sz = mix(sz, aPoseSize.z, t23);
    sz = mix(sz, aPoseSize.w, t34);

    float op = mix(aPoseOpacity.x, aPoseOpacity.y, t12);
    op = mix(op, aPoseOpacity.z, t23);
    op = mix(op, aPoseOpacity.w, t34);

    float den = mix(aPoseDensity.x, aPoseDensity.y, t12);
    den = mix(den, aPoseDensity.z, t23);
    den = mix(den, aPoseDensity.w, t34);

    float activeBody = smoothstep(0.08, 0.36, den);
    float phase = aRandom.y * 6.2831853;

    vec3 pos = position;

    // Gentle idle float inside each cell: tight in Hurt, slowed to 30% in Alone, lighter in Rising
    float motionRate = mix(1.0, 0.30, uW2) * mix(1.0, 1.6, uW3);
    float floatAmp = mix(0.08, 0.03, uW1) * mix(1.0, 0.30, uW2) * mix(1.0, 1.5, uW3);
    pos.x += sin(uTime * 0.85 * motionRate + phase) * uCellPx * floatAmp * activeBody;
    pos.y += cos(uTime * 0.72 * motionRate + phase * 1.13) * uCellPx * floatAmp * activeBody;

    // Pose-to-pose mid-transition: shrink to 70% with tiny shimmer (<= 28% cell)
    float midTransition = max(
      sin(t12 * 3.14159265),
      max(sin(t23 * 3.14159265), sin(t34 * 3.14159265))
    );
    if (midTransition > 0.001) {
      sz *= mix(1.0, 0.70, midTransition);
      pos.x += sin(uTime * 7.0 + phase) * uCellPx * 0.28 * midTransition;
      pos.y += cos(uTime * 6.3 + phase * 1.17) * uCellPx * 0.28 * midTransition;
    }

    // Chapter 1 ("Hurt"): 1.5s inward sobbing pulse on shoulders/upper body + small trembling in hands/head only
    if (uW1 > 0.001) {
      float sobPhase = fract(uTime / 1.5);
      float sobBreath =
        smoothstep(0.0, 0.28, sobPhase) * (1.0 - smoothstep(0.28, 0.88, sobPhase));
      float upperMask = aHurtMask.x * smoothstep(0.10, 0.35, aPoseDensity.x);
      pos.xy = mix(pos.xy, uHurtTorso, 0.025 * sobBreath * upperMask * uW1);

      float hhMask = aHurtMask.y * smoothstep(0.10, 0.35, aPoseDensity.x);
      float tFast = uTime * 26.0 + phase * 7.0;
      pos.x += sin(tFast) * uCellPx * 0.09 * hhMask * uW1;
      pos.y += cos(tFast * 1.27 + aRandom.x * 9.0) * uCellPx * 0.08 * hhMask * uW1;
    }

    // Chapter 2 ("Alone"): quiet, no pulsing, no trembling; a few outer fringe dots fade gently
    if (uW2 > 0.001 && aRandom.z > 0.90 && aPoseDensity.y > 0.08 && aPoseDensity.y < 0.36) {
      float fadeCycle = 0.5 - 0.5 * cos(uTime * 0.28 + phase);
      op *= (1.0 - 0.75 * fadeCycle * uW2);
    }

    // Chapter 3 ("Rising"): gentle upward shimmer inside the cell
    if (uW3 > 0.001) {
      float lift = 0.5 + 0.5 * sin(uTime * 3.0 + phase + aNormY * 3.2);
      pos.y += lift * uCellPx * 0.22 * uW3 * activeBody;
    }

    // Chapter 4 ("Strong"): full #EC5677 opacity with a subtle pulse (capped at 80% cell size)
    if (uW4 > 0.001) {
      float radialPhase = length(position.xy) * 0.014;
      float pulse = 1.0 - 0.07 * (0.5 + 0.5 * sin(uTime * 2.5 - radialPhase)) * uW4 * activeBody;
      sz *= pulse;
      op = mix(op, 1.0, uW4 * activeBody);
    }

    // Smooth fade out into the existing Hero section
    op *= (1.0 - uHandOff);
    sz = min(sz, uCellPx * 0.80);

    vOpacity = op;
    vPointPx = sz * uPixelRatio;

    gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
    gl_PointSize = vPointPx;
  }
`;

const GRID_FRAGMENT_SHADER = /* glsl */ `
  uniform vec3 uMainColor;

  varying float vOpacity;
  varying float vPointPx;

  void main() {
    vec2 uv = gl_PointCoord - vec2(0.5);
    float dist = length(uv);
    if (dist > 0.5) discard;

    float feather = clamp(0.85 / max(vPointPx, 2.0), 0.02, 0.16);
    float circle = 1.0 - smoothstep(0.5 - feather, 0.5, dist);

    gl_FragColor = vec4(uMainColor, vOpacity * circle);
  }
`;

const LINE_VERTEX_SHADER = /* glsl */ `
  void main() {
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const LINE_FRAGMENT_SHADER = /* glsl */ `
  uniform vec3 uMainColor;
  uniform float uOpacity;

  void main() {
    gl_FragColor = vec4(uMainColor, uOpacity);
  }
`;

const PARTICLE_VERTEX_SHADER = /* glsl */ `
  attribute float aSize;
  attribute float aOpacity;

  uniform float uPixelRatio;

  varying float vOpacity;
  varying float vPointPx;

  void main() {
    vOpacity = aOpacity;
    vPointPx = aSize * uPixelRatio;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    gl_PointSize = vPointPx;
  }
`;

const PARTICLE_FRAGMENT_SHADER = /* glsl */ `
  uniform vec3 uMainColor;

  varying float vOpacity;
  varying float vPointPx;

  void main() {
    vec2 uv = gl_PointCoord - vec2(0.5);
    float dist = length(uv);
    if (dist > 0.5) discard;

    float feather = clamp(0.85 / max(vPointPx, 2.0), 0.02, 0.16);
    float circle = 1.0 - smoothstep(0.5 - feather, 0.5, dist);

    gl_FragColor = vec4(uMainColor, vOpacity * circle);
  }
`;

function subscribeReducedMotion(onChange: () => void): () => void {
  const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
}

function getReducedMotionSnapshot(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function getServerReducedMotionSnapshot(): boolean {
  return false;
}

export function HalftoneStory({ onHeroRevealChange }: HalftoneStoryProps) {
  const { t } = useLocale();
  const sectionRef = useRef<HTMLElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const pinkBackdropRef = useRef<HTMLDivElement | null>(null);
  const scrollHintRef = useRef<HTMLDivElement | null>(null);

  const progressRef = useRef(0);
  const burstTriggerTimeRef = useRef(-10);
  const prevW4Ref = useRef(0);
  const hasScrolledRef = useRef(false);
  const heroRevealedRef = useRef(false);
  const pinkNavRef = useRef(false);

  const prefersReducedMotion = useSyncExternalStore(
    subscribeReducedMotion,
    getReducedMotionSnapshot,
    getServerReducedMotionSnapshot,
  );
  const [webglFailed, setWebglFailed] = useState(false);
  const staticMode = prefersReducedMotion || webglFailed;

  useEffect(() => {
    if (staticMode) {
      onHeroRevealChange?.(true, true, false);
    } else {
      onHeroRevealChange?.(
        heroRevealedRef.current,
        false,
        pinkNavRef.current,
      );
    }
  }, [onHeroRevealChange, staticMode]);

  const handleSkipStory = useCallback(() => {
    const sectionEl = sectionRef.current;
    if (!sectionEl) return;
    const sectionBottom =
      sectionEl.getBoundingClientRect().bottom + window.scrollY;
    const targetTop = staticMode
      ? sectionBottom
      : Math.max(0, sectionBottom - window.innerHeight);
    window.scrollTo({
      top: targetTop,
      behavior: staticMode ? "auto" : "smooth",
    });
  }, [staticMode]);

  useEffect(() => {
    if (staticMode) return;
    const sectionEl = sectionRef.current;
    const container = containerRef.current;
    if (!sectionEl || !container) return;

    let disposed = false;
    let rafId = 0;
    let isOffScreen = false;
    let renderer: THREE.WebGLRenderer | null = null;
    let gridGeometry: THREE.BufferGeometry | null = null;
    let gridMaterial: THREE.ShaderMaterial | null = null;
    let tearGeometry: THREE.BufferGeometry | null = null;
    let tearMaterial: THREE.ShaderMaterial | null = null;
    let burstGeometry: THREE.BufferGeometry | null = null;
    let burstMaterial: THREE.ShaderMaterial | null = null;
    let lineGeometry: THREE.BufferGeometry | null = null;
    let lineMaterial: THREE.ShaderMaterial | null = null;
    let lineMesh: THREE.LineSegments | null = null;
    let resizeObserver: ResizeObserver | null = null;
    let intersectionObserver: IntersectionObserver | null = null;
    let scrollTriggerInstance: ScrollTrigger | null = null;

    let loadedImages: Record<PoseName, HTMLImageElement> | null = null;
    let sampledData: MultiPoseHalftoneData | null = null;
    let lastWidth = 0;
    let lastHeight = 0;
    let resizeTimer: number | null = null;

    const tearSeeds = Array.from({ length: TEAR_COUNT }, (_, i) => ({
      phase: i / TEAR_COUNT + ((i * 37) % 10) * 0.017,
      offsetX: (((i * 53) % 100) / 100 - 0.5) * 1.8,
      speed: 0.24 + ((i * 29) % 10) * 0.015,
      sizeMul: 0.72 + ((i * 19) % 10) * 0.045,
      swayFreq: 1.5 + ((i * 13) % 7) * 0.3,
    }));

    const burstSeeds = Array.from({ length: FIST_BURST_COUNT }, (_, i) => {
      const baseAngle = (i / FIST_BURST_COUNT) * Math.PI * 2;
      const jitter = (((i * 41) % 100) / 100 - 0.5) * 0.22;
      return {
        angle: baseAngle + jitter,
        speed: 0.55 + (((i * 23) % 100) / 100) * 0.75,
        delay: (((i * 17) % 100) / 100) * 0.2,
        sizeMul: 0.45 + (((i * 31) % 100) / 100) * 0.65,
      };
    });

    const getSize = () => {
      const rect = container.getBoundingClientRect();
      return {
        width: Math.max(1, Math.round(rect.width || window.innerWidth)),
        height: Math.max(1, Math.round(rect.height || window.innerHeight)),
      };
    };

    const syncDomHud = (p: number) => {
      const { handOff } = computeChapterState(p);

      if (pinkBackdropRef.current) {
        pinkBackdropRef.current.style.opacity = handOff.toFixed(3);
      }

      if (!hasScrolledRef.current && p > 0.012) {
        hasScrolledRef.current = true;
        if (scrollHintRef.current) {
          scrollHintRef.current.style.opacity = "0";
          scrollHintRef.current.style.pointerEvents = "none";
        }
      }

      const nextPinkNav = handOff > 0.45;
      const nextHeroRevealed = p >= 0.975;
      if (
        nextPinkNav !== pinkNavRef.current ||
        nextHeroRevealed !== heroRevealedRef.current
      ) {
        pinkNavRef.current = nextPinkNav;
        heroRevealedRef.current = nextHeroRevealed;
        onHeroRevealChange?.(nextHeroRevealed, false, nextPinkNav);
      }
    };

    try {
      const { width, height } = getSize();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);

      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
      renderer.setPixelRatio(dpr);
      renderer.setSize(width, height, true);
      renderer.setClearColor(0x000000, 0);

      const canvas = renderer.domElement;
      canvas.style.position = "absolute";
      canvas.style.inset = "0";
      canvas.style.width = "100%";
      canvas.style.height = "100%";
      canvas.style.display = "block";
      canvas.style.pointerEvents = "none";
      container.appendChild(canvas);

      const scene = new THREE.Scene();
      const camera = new THREE.OrthographicCamera(
        -width * 0.5,
        width * 0.5,
        height * 0.5,
        -height * 0.5,
        0.1,
        10,
      );
      camera.position.z = 2;

      // 1) Main 160-column halftone grid
      gridGeometry = new THREE.BufferGeometry();
      gridMaterial = new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        depthTest: false,
        uniforms: {
          uTime: { value: 0 },
          uPixelRatio: { value: dpr },
          uCellPx: { value: width / computeGridColumns(width, height) },
          uTrans12: { value: 0 },
          uTrans23: { value: 0 },
          uTrans34: { value: 0 },
          uHandOff: { value: 0 },
          uW1: { value: 1 },
          uW2: { value: 0 },
          uW3: { value: 0 },
          uW4: { value: 0 },
          uHurtTorso: { value: new THREE.Vector2(0, 0) },
          // Exact sRGB #EC5677 (236, 86, 119)
          uMainColor: { value: new THREE.Vector3(236 / 255, 86 / 255, 119 / 255) },
        },
        vertexShader: GRID_VERTEX_SHADER,
        fragmentShader: GRID_FRAGMENT_SHADER,
      });
      const gridPoints = new THREE.Points(gridGeometry, gridMaterial);
      gridPoints.frustumCulled = false;
      scene.add(gridPoints);

      // 2) Chapter 3 thin #EC5677 lines connecting nearby dots
      lineGeometry = new THREE.BufferGeometry();
      lineMaterial = new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        depthTest: false,
        uniforms: {
          uMainColor: { value: new THREE.Vector3(236 / 255, 86 / 255, 119 / 255) },
          uOpacity: { value: 0 },
        },
        vertexShader: LINE_VERTEX_SHADER,
        fragmentShader: LINE_FRAGMENT_SHADER,
      });
      lineMesh = new THREE.LineSegments(lineGeometry, lineMaterial);
      lineMesh.frustumCulled = false;
      scene.add(lineMesh);

      // 3) Chapter 2 ~30 falling tear dots
      const tearPos = new Float32Array(TEAR_COUNT * 3);
      const tearSize = new Float32Array(TEAR_COUNT);
      const tearOp = new Float32Array(TEAR_COUNT);
      tearGeometry = new THREE.BufferGeometry();
      tearGeometry.setAttribute("position", new THREE.BufferAttribute(tearPos, 3));
      tearGeometry.setAttribute("aSize", new THREE.BufferAttribute(tearSize, 1));
      tearGeometry.setAttribute("aOpacity", new THREE.BufferAttribute(tearOp, 1));
      tearMaterial = new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        depthTest: false,
        uniforms: {
          uPixelRatio: { value: dpr },
          uMainColor: { value: new THREE.Vector3(236 / 255, 86 / 255, 119 / 255) },
        },
        vertexShader: PARTICLE_VERTEX_SHADER,
        fragmentShader: PARTICLE_FRAGMENT_SHADER,
      });
      const tearPoints = new THREE.Points(tearGeometry, tearMaterial);
      tearPoints.frustumCulled = false;
      scene.add(tearPoints);

      // 4) Chapter 4 raised-fist burst dots
      const burstPos = new Float32Array(FIST_BURST_COUNT * 3);
      const burstSize = new Float32Array(FIST_BURST_COUNT);
      const burstOp = new Float32Array(FIST_BURST_COUNT);
      burstGeometry = new THREE.BufferGeometry();
      burstGeometry.setAttribute("position", new THREE.BufferAttribute(burstPos, 3));
      burstGeometry.setAttribute("aSize", new THREE.BufferAttribute(burstSize, 1));
      burstGeometry.setAttribute("aOpacity", new THREE.BufferAttribute(burstOp, 1));
      burstMaterial = new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        depthTest: false,
        uniforms: {
          uPixelRatio: { value: dpr },
          uMainColor: { value: new THREE.Vector3(236 / 255, 86 / 255, 119 / 255) },
        },
        vertexShader: PARTICLE_VERTEX_SHADER,
        fragmentShader: PARTICLE_FRAGMENT_SHADER,
      });
      const burstPoints = new THREE.Points(burstGeometry, burstMaterial);
      burstPoints.frustumCulled = false;
      scene.add(burstPoints);

      const rebuildGrid = () => {
        if (
          disposed ||
          !loadedImages ||
          !renderer ||
          !gridGeometry ||
          !gridMaterial ||
          !lineGeometry ||
          !tearMaterial ||
          !burstMaterial
        ) {
          return;
        }
        const { width: w, height: h } = getSize();
        lastWidth = w;
        lastHeight = h;
        const nextDpr = Math.min(window.devicePixelRatio || 1, 2);

        camera.left = -w * 0.5;
        camera.right = w * 0.5;
        camera.top = h * 0.5;
        camera.bottom = -h * 0.5;
        camera.updateProjectionMatrix();

        renderer.setPixelRatio(nextDpr);
        renderer.setSize(w, h, true);
        gridMaterial.uniforms.uPixelRatio.value = nextDpr;
        tearMaterial.uniforms.uPixelRatio.value = nextDpr;
        burstMaterial.uniforms.uPixelRatio.value = nextDpr;

        const data = buildMultiPoseHalftoneGrid(loadedImages, w, h);
        sampledData = data;
        gridMaterial.uniforms.uCellPx.value = data.cellPx;
        gridMaterial.uniforms.uHurtTorso.value.set(
          data.hurtTorsoCenter.x,
          data.hurtTorsoCenter.y,
        );

        gridGeometry.setAttribute(
          "position",
          new THREE.BufferAttribute(data.positions, 3),
        );
        gridGeometry.setAttribute(
          "aPoseSize",
          new THREE.BufferAttribute(data.poseSizes, 4),
        );
        gridGeometry.setAttribute(
          "aPoseOpacity",
          new THREE.BufferAttribute(data.poseOpacities, 4),
        );
        gridGeometry.setAttribute(
          "aPoseDensity",
          new THREE.BufferAttribute(data.poseDensities, 4),
        );
        gridGeometry.setAttribute(
          "aHurtMask",
          new THREE.BufferAttribute(data.hurtMasks, 2),
        );
        gridGeometry.setAttribute(
          "aNormY",
          new THREE.BufferAttribute(data.normY, 1),
        );
        gridGeometry.setAttribute(
          "aRandom",
          new THREE.BufferAttribute(data.randomVec, 3),
        );
        gridGeometry.computeBoundingSphere();

        lineGeometry.setAttribute(
          "position",
          new THREE.BufferAttribute(data.risingLinePositions, 3),
        );
        lineGeometry.computeBoundingSphere();

        ScrollTrigger.refresh();
      };

      const startTime = performance.now();

      const renderFrame = () => {
        if (disposed || isOffScreen) return;
        const nowSec = (performance.now() - startTime) * 0.001;

        if (
          sampledData &&
          renderer &&
          gridMaterial &&
          lineMaterial &&
          tearGeometry &&
          burstGeometry
        ) {
          const {
            t12,
            t23,
            t34,
            handOff,
            w1,
            w2,
            w3,
            w4,
          } = computeChapterState(progressRef.current);

          gridMaterial.uniforms.uTime.value = nowSec;
          gridMaterial.uniforms.uTrans12.value = t12;
          gridMaterial.uniforms.uTrans23.value = t23;
          gridMaterial.uniforms.uTrans34.value = t34;
          gridMaterial.uniforms.uHandOff.value = handOff;
          gridMaterial.uniforms.uW1.value = w1;
          gridMaterial.uniforms.uW2.value = w2;
          gridMaterial.uniforms.uW3.value = w3;
          gridMaterial.uniforms.uW4.value = w4;

          // Chapter 3 thin #EC5677 connecting lines (smooth fade in & out)
          const lineFade = 0.28 * smoothstep(0.05, 0.35, w3);
          lineMaterial.uniforms.uOpacity.value = lineFade;
          if (lineMesh) {
            lineMesh.visible = lineFade > 0.002;
          }

          // Trigger fist burst smoothly as Chapter 4 begins fading in
          if (w4 > 0.02 && prevW4Ref.current <= 0.02) {
            burstTriggerTimeRef.current = nowSec;
          }
          prevW4Ref.current = w4;

          // Update Chapter 2 falling tears (smooth fade in & out)
          const cellPx = sampledData.cellPx;
          const figH = sampledData.figureHeightWorld;
          const faceX = sampledData.faceAnchor.x;
          const faceY = sampledData.faceAnchor.y;

          const tPosAttr = tearGeometry.getAttribute(
            "position",
          ) as THREE.BufferAttribute;
          const tSizeAttr = tearGeometry.getAttribute(
            "aSize",
          ) as THREE.BufferAttribute;
          const tOpAttr = tearGeometry.getAttribute(
            "aOpacity",
          ) as THREE.BufferAttribute;

          const tearEnv = smoothstep(0.04, 0.36, w2);
          if (tearEnv > 0.002) {
            const dropSpan = Math.max(
              cellPx * 4.5,
              faceY - sampledData.aloneGroundY,
            );
            for (let i = 0; i < TEAR_COUNT; i++) {
              const s = tearSeeds[i];
              const age = (nowSec * s.speed * 0.65 + s.phase) % 1;
              const fallCurve = age * (0.65 + 0.35 * age);
              const fallY = faceY - fallCurve * dropSpan;
              const swayX =
                faceX +
                s.offsetX * cellPx * 1.1 +
                Math.sin(nowSec * s.swayFreq * 0.6 + s.phase * 6.0) *
                  cellPx *
                  0.14;

              tPosAttr.setXYZ(i, swayX, fallY, 0);
              const fadeIn = Math.min(1, age * 5.0);
              const fadeOut = 1 - Math.pow(age, 1.8);
              tSizeAttr.setX(
                i,
                Math.max(1.5, cellPx * 0.32 * s.sizeMul * (1 - age * 0.45)),
              );
              tOpAttr.setX(i, 0.6 * fadeIn * fadeOut * tearEnv);
            }
          } else {
            for (let i = 0; i < TEAR_COUNT; i++) {
              tOpAttr.setX(i, 0);
            }
          }
          tPosAttr.needsUpdate = true;
          tSizeAttr.needsUpdate = true;
          tOpAttr.needsUpdate = true;

          // Update Chapter 4 fist outward burst (smooth fade in & out)
          const bPosAttr = burstGeometry.getAttribute(
            "position",
          ) as THREE.BufferAttribute;
          const bSizeAttr = burstGeometry.getAttribute(
            "aSize",
          ) as THREE.BufferAttribute;
          const bOpAttr = burstGeometry.getAttribute(
            "aOpacity",
          ) as THREE.BufferAttribute;

          const burstEnv = smoothstep(0.08, 0.45, w4);
          if (burstEnv > 0.002) {
            const elapsedSinceEntry = Math.max(
              0,
              nowSec - burstTriggerTimeRef.current,
            );
            const burstClock = (elapsedSinceEntry % 3.0) / 1.5;
            const maxRadius = figH * 0.26;
            const fistX = sampledData.fistAnchor.x;
            const fistY = sampledData.fistAnchor.y;

            for (let i = 0; i < FIST_BURST_COUNT; i++) {
              const s = burstSeeds[i];
              const localT = clamp01((burstClock - s.delay) / 0.85);
              const active = burstClock <= 1.0 && localT > 0 && localT < 1;
              if (!active) {
                bOpAttr.setX(i, 0);
                continue;
              }
              const eased = 1 - Math.pow(1 - localT, 3);
              const dist = eased * maxRadius * s.speed;
              const bx = fistX + Math.cos(s.angle) * dist;
              const by = fistY + Math.sin(s.angle) * dist;
              const fade = Math.sin(localT * Math.PI) * (1 - localT * 0.45);

              bPosAttr.setXYZ(i, bx, by, 0);
              bSizeAttr.setX(
                i,
                Math.max(2.0, cellPx * 0.54 * s.sizeMul * (1 - localT * 0.45)),
              );
              bOpAttr.setX(i, 0.88 * fade * burstEnv);
            }
          } else {
            for (let i = 0; i < FIST_BURST_COUNT; i++) {
              bOpAttr.setX(i, 0);
            }
          }
          bPosAttr.needsUpdate = true;
          bSizeAttr.needsUpdate = true;
          bOpAttr.needsUpdate = true;

          renderer.render(scene, camera);
        }

        rafId = window.requestAnimationFrame(renderFrame);
      };

      const startLoop = () => {
        if (disposed || isOffScreen || rafId !== 0 || !sampledData) return;
        rafId = window.requestAnimationFrame(renderFrame);
      };

      const stopLoop = () => {
        if (rafId !== 0) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
        }
      };

      scrollTriggerInstance = ScrollTrigger.create({
        trigger: sectionEl,
        start: "top top",
        end: "bottom bottom",
        scrub: 0.25,
        onUpdate: (self) => {
          const p = clamp01(self.progress);
          progressRef.current = p;
          syncDomHud(p);
        },
      });
      syncDomHud(progressRef.current);

      intersectionObserver = new IntersectionObserver(
        (entries) => {
          const visible = entries.some((entry) => entry.isIntersecting);
          isOffScreen = !visible;
          if (visible) {
            startLoop();
          } else {
            stopLoop();
          }
        },
        { threshold: 0 },
      );
      intersectionObserver.observe(sectionEl);

      loadAllPoseImages()
        .then((images) => {
          if (disposed) return;
          loadedImages = images;
          rebuildGrid();
          startLoop();
        })
        .catch((err) => {
          console.error("[HalftoneStory] Failed to load pose images:", err);
        });

      const handleResize = () => {
        if (disposed || !loadedImages) return;
        const { width: w, height: h } = getSize();
        // Ignore mobile browser toolbar collapse/expand height jitter during touch scroll
        if (sampledData && w === lastWidth && Math.abs(h - lastHeight) < 160) {
          return;
        }
        if (resizeTimer !== null) {
          window.clearTimeout(resizeTimer);
        }
        resizeTimer = window.setTimeout(() => {
          resizeTimer = null;
          rebuildGrid();
        }, 150);
      };

      resizeObserver = new ResizeObserver(handleResize);
      resizeObserver.observe(container);
      window.addEventListener("resize", handleResize, { passive: true });

      return () => {
        disposed = true;
        if (resizeTimer !== null) {
          window.clearTimeout(resizeTimer);
        }
        stopLoop();
        scrollTriggerInstance?.kill();
        intersectionObserver?.disconnect();
        resizeObserver?.disconnect();
        window.removeEventListener("resize", handleResize);
        gridGeometry?.dispose();
        gridMaterial?.dispose();
        tearGeometry?.dispose();
        tearMaterial?.dispose();
        burstGeometry?.dispose();
        burstMaterial?.dispose();
        lineGeometry?.dispose();
        lineMaterial?.dispose();
        renderer?.dispose();
        if (renderer?.domElement.parentNode) {
          renderer.domElement.parentNode.removeChild(renderer.domElement);
        }
      };
    } catch (err) {
      console.error("[HalftoneStory] WebGL unavailable, using static fallback:", err);
      queueMicrotask(() => {
        if (!disposed) setWebglFailed(true);
      });
      return () => {
        disposed = true;
      };
    }
  }, [onHeroRevealChange, staticMode]);

  if (staticMode) {
    return (
      <section
        ref={sectionRef}
        aria-label={t("home.story.label")}
        className="relative flex h-screen min-h-[600px] w-full flex-col items-center justify-center overflow-hidden bg-[linear-gradient(180deg,#FFFFFF_0%,#FFF3F6_100%)] px-6"
      >
        <img
          src={POSE_URLS.strong}
          alt={t("home.story.alt")}
          className="h-[70vh] max-h-[680px] w-auto object-contain mix-blend-multiply"
        />

        <button
          type="button"
          onClick={handleSkipStory}
          className="absolute bottom-5 left-4 cursor-pointer rounded-full border border-[#F4A3B8]/60 bg-white/85 px-4 py-2 text-xs font-bold text-[#EC5775] shadow-xs backdrop-blur-sm transition-colors hover:bg-[#FFF3F6] sm:left-8"
        >
          {t("home.story.skip")}
        </button>
      </section>
    );
  }

  return (
    <section
      ref={sectionRef}
      aria-label={t("home.story.label")}
      className="relative h-[380vh] w-full bg-[linear-gradient(180deg,#FFFFFF_0%,#FFF3F6_100%)] md:h-[600vh]"
    >
      {/* Screen-reader narrative so assistive technology can read all chapters */}
      <div className="sr-only">
        {STORY_CAPTIONS.map((item) => (
          <p key={item.text}>{t(item.text)}</p>
        ))}
      </div>

      {/* Sticky viewport stage keeping the canvas fixed while scrolling */}
      <div className="sticky top-0 h-[100dvh] w-full overflow-hidden bg-[linear-gradient(180deg,#FFFFFF_0%,#FFF3F6_100%)]">
        {/* Hero pink cross-fade backdrop for seamless hand-off */}
        <div
          ref={pinkBackdropRef}
          aria-hidden="true"
          style={{ opacity: 0 }}
          className="pointer-events-none absolute inset-0 bg-[#EC5677]"
        />

        {/* WebGL Halftone Canvas (uses lvh so mobile address bar collapse never stretches or shifts the figure) */}
        <div
          ref={containerRef}
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-0 h-[100lvh]"
        />

        {/* Scroll hint with bouncing arrow, fades out after first scroll */}
        <div
          ref={scrollHintRef}
          className="pointer-events-none absolute bottom-32 left-1/2 z-30 flex -translate-x-1/2 flex-col items-center gap-1 text-[#EC5775] transition-opacity duration-500 sm:bottom-28"
        >
          <span className="text-[11px] font-bold tracking-[0.18em] uppercase">
            {t("home.story.scroll")}
          </span>
          <ArrowDown className="h-4 w-4 animate-bounce" strokeWidth={2.4} />
        </div>

        {/* Skip story control */}
        <button
          type="button"
          onClick={handleSkipStory}
          className="pointer-events-auto absolute bottom-5 left-4 z-30 cursor-pointer rounded-full border border-[#F4A3B8]/60 bg-white/85 px-4 py-2 text-xs font-bold text-[#EC5775] shadow-xs backdrop-blur-sm transition-colors hover:bg-[#FFF3F6] sm:left-8"
        >
          {t("home.story.skip")}
        </button>
      </div>
    </section>
  );
}

/**
 * Multi-pose halftone dot-grid sampler for Zagol's 4-chapter hero story.
 *
 * Samples all 4 poses (`hurt.png`, `alone.png`, `rising.png`, `strong.png`)
 * centered at the exact same height (~70% viewport height) onto the SAME
 * strict square grid (at least 160 columns on mobile, scaling up on wide
 * viewports so dot spacing stays tight and detailed on desktop too).
 */

export type PoseName = "hurt" | "alone" | "rising" | "strong";

export const POSE_ORDER: PoseName[] = ["hurt", "alone", "rising", "strong"];

export const POSE_URLS: Record<PoseName, string> = {
  hurt: "/poses/hurt.png?v=3",
  alone: "/poses/alone.png?v=3",
  rising: "/poses/rising.png?v=3",
  strong: "/poses/strong.png?v=3",
};

export const GRID_COLUMNS = 160;
const MIN_CELL_PX = 2.3;
const MAX_CELL_PX = 2.6;
const TARGET_FIGURE_VERTICAL_DOTS = 200;
export const MAX_RISING_LINES = 400;

/**
 * Computes responsive grid column count so desktop viewports preserve the
 * same tight dot pitch (~2.3-2.6 CSS px per cell) as mobile (~2.4px at 160 cols).
 */
export function computeGridColumns(
  viewportWidth: number,
  viewportHeight: number,
  minColumns: number = GRID_COLUMNS,
): number {
  const width = Math.max(1, Math.round(viewportWidth));
  const height = Math.max(1, Math.round(viewportHeight));
  const targetCellPx = Math.min(
    MAX_CELL_PX,
    Math.max(MIN_CELL_PX, (height * 0.7) / TARGET_FIGURE_VERTICAL_DOTS),
  );
  return Math.max(minColumns, Math.round(width / targetCellPx));
}

export interface Point2D {
  x: number;
  y: number;
}

export interface MultiPoseHalftoneData {
  positions: Float32Array; // vec3 per cell (exact grid cell center)
  poseSizes: Float32Array; // vec4 (hurt, alone, rising, strong)
  poseOpacities: Float32Array; // vec4 (hurt, alone, rising, strong)
  poseDensities: Float32Array; // vec4 (hurt, alone, rising, strong)
  hurtMasks: Float32Array; // vec2 (x = upperBodySobMask, y = headHandsTrembleMask)
  normY: Float32Array; // 0.0 (bottom of figure) .. 1.0 (top of figure) for bottom-to-top sweep
  randomVec: Float32Array; // vec3 per cell deterministic phase/shimmer seed
  risingLinePositions: Float32Array; // LineSegments vertex positions (2 * 3 floats per line)
  risingLineCount: number;
  hurtTorsoCenter: Point2D;
  faceAnchor: Point2D;
  aloneGroundY: number;
  fistAnchor: Point2D;
  figureHeightWorld: number;
  count: number;
  cols: number;
  rows: number;
  cellPx: number;
}

function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

function smoothstep(edge0: number, edge1: number, x: number): number {
  const t = clamp01((x - edge0) / (edge1 - edge0));
  return t * t * (3 - 2 * t);
}

function createRng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load image: ${url}`));
    img.src = url;
  });
}

export async function loadAllPoseImages(): Promise<
  Record<PoseName, HTMLImageElement>
> {
  const [hurt, alone, rising, strong] = await Promise.all([
    loadImage(POSE_URLS.hurt),
    loadImage(POSE_URLS.alone),
    loadImage(POSE_URLS.rising),
    loadImage(POSE_URLS.strong),
  ]);
  return { hurt, alone, rising, strong };
}

function detectFigureBounds(
  img: HTMLImageElement,
): { sx: number; sy: number; sw: number; sh: number } {
  const w = img.naturalWidth || img.width;
  const h = img.naturalHeight || img.height;

  const probe = document.createElement("canvas");
  probe.width = w;
  probe.height = h;
  const ctx = probe.getContext("2d", { willReadFrequently: true });
  if (!ctx) return { sx: 0, sy: 0, sw: w, sh: h };

  ctx.fillStyle = "#FFFFFF";
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(img, 0, 0, w, h);

  const { data } = ctx.getImageData(0, 0, w, h);
  let minX = w;
  let minY = h;
  let maxX = -1;
  let maxY = -1;

  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const idx = (y * w + x) * 4;
      const lum =
        (0.299 * data[idx] + 0.587 * data[idx + 1] + 0.114 * data[idx + 2]) /
        255;
      if (lum < 0.94) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }

  if (maxX <= minX || maxY <= minY) {
    return { sx: 0, sy: 0, sw: w, sh: h };
  }

  const pad = Math.round(Math.max(w, h) * 0.015);
  const sx = Math.max(0, minX - pad);
  const sy = Math.max(0, minY - pad);
  const ex = Math.min(w, maxX + 1 + pad);
  const ey = Math.min(h, maxY + 1 + pad);
  return { sx, sy, sw: ex - sx, sh: ey - sy };
}

/**
 * Separable 5-tap Gaussian blur (~1.5px radius) so edges dissolve softly.
 */
function blurDensityBuffer(
  src: Float32Array,
  width: number,
  height: number,
): Float32Array {
  const k = [0.06136, 0.24477, 0.38774, 0.24477, 0.06136];
  const temp = new Float32Array(src.length);
  const dst = new Float32Array(src.length);

  for (let y = 0; y < height; y++) {
    const rowOffset = y * width;
    for (let x = 0; x < width; x++) {
      let sum = 0;
      for (let i = -2; i <= 2; i++) {
        const sx = Math.min(width - 1, Math.max(0, x + i));
        sum += src[rowOffset + sx] * k[i + 2];
      }
      temp[rowOffset + x] = sum;
    }
  }

  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      let sum = 0;
      for (let i = -2; i <= 2; i++) {
        const sy = Math.min(height - 1, Math.max(0, y + i));
        sum += temp[sy * width + x] * k[i + 2];
      }
      dst[y * width + x] = sum;
    }
  }

  return dst;
}

interface SinglePoseSample {
  sizes: Float32Array;
  opacities: Float32Array;
  densities: Float32Array;
  drawBox: { x: number; y: number; w: number; h: number };
}

/**
 * Samples a pose centered at ~70% viewport height onto the shared square grid.
 */
function sampleCenteredPoseOnGrid(
  img: HTMLImageElement,
  width: number,
  height: number,
  cols: number,
  rows: number,
  cellPx: number,
  maxOpacity: number,
): SinglePoseSample {
  const count = cols * rows;
  const offscreen = document.createElement("canvas");
  offscreen.width = width;
  offscreen.height = height;
  const ctx = offscreen.getContext("2d", { willReadFrequently: true });

  const rawDensity = new Float32Array(width * height);
  let drawBox = {
    x: width * 0.25,
    y: height * 0.15,
    w: width * 0.5,
    h: height * 0.7,
  };

  if (ctx) {
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(0, 0, width, height);

    const bounds = detectFigureBounds(img);
    const targetH = height * 0.7;
    const scale = Math.min(
      targetH / bounds.sh,
      (width * 0.9) / bounds.sw,
    );
    const drawW = bounds.sw * scale;
    const drawH = bounds.sh * scale;
    const drawX = (width - drawW) * 0.5;
    const drawY = (height - drawH) * 0.5;
    drawBox = { x: drawX, y: drawY, w: drawW, h: drawH };

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(
      img,
      bounds.sx,
      bounds.sy,
      bounds.sw,
      bounds.sh,
      drawX,
      drawY,
      drawW,
      drawH,
    );

    const { data } = ctx.getImageData(0, 0, width, height);
    for (let i = 0; i < width * height; i++) {
      const p = i * 4;
      const lum =
        (0.299 * data[p] + 0.587 * data[p + 1] + 0.114 * data[p + 2]) / 255;
      rawDensity[i] = 1 - lum;
    }
  }

  const blurred = blurDensityBuffer(rawDensity, width, height);

  const sizes = new Float32Array(count);
  const opacities = new Float32Array(count);
  const densities = new Float32Array(count);

  const minDotSize = Math.max(1.5, cellPx * 0.16);
  const maxDotSize = cellPx * 0.8;
  const sampleRadius = Math.max(1, Math.floor(cellPx * 0.3));
  const bgOpacity = 0.12;

  let idx = 0;
  for (let r = 0; r < rows; r++) {
    const screenY = (r + 0.5) * cellPx;
    const py = Math.min(height - 1, Math.max(0, Math.round(screenY)));

    for (let c = 0; c < cols; c++) {
      const screenX = (c + 0.5) * cellPx;
      const px = Math.min(width - 1, Math.max(0, Math.round(screenX)));

      let localSum = 0;
      let samples = 0;

      for (let dy = -sampleRadius; dy <= sampleRadius; dy += sampleRadius) {
        const sy = Math.min(height - 1, Math.max(0, py + dy));
        for (let dx = -sampleRadius; dx <= sampleRadius; dx += sampleRadius) {
          const sx = Math.min(width - 1, Math.max(0, px + dx));
          localSum += blurred[sy * width + sx];
          samples++;
        }
      }

      const avgRaw = localSum / samples;
      const normalized = clamp01((avgRaw - 0.035) / 0.84);
      const sCurve = normalized * normalized * (3 - 2 * normalized);
      const density = clamp01(sCurve * 0.7 + Math.pow(normalized, 0.88) * 0.3);

      sizes[idx] =
        minDotSize + (maxDotSize - minDotSize) * Math.pow(density, 0.82);
      opacities[idx] =
        bgOpacity +
        (maxOpacity - bgOpacity) * smoothstep(0.0, 0.25, density);
      densities[idx] = density;

      idx++;
    }
  }

  return { sizes, opacities, densities, drawBox };
}

/**
 * Computes Hurt anatomical masks:
 * - x: shoulders & upper body mask (for 1.5s inward sobbing pulse)
 * - y: hands & head area mask (for fast small trembling)
 */
function buildHurtMasks(
  hurt: SinglePoseSample,
  positions: Float32Array,
  cols: number,
  rows: number,
  width: number,
  height: number,
): { masks: Float32Array; torsoCenter: Point2D } {
  const masks = new Float32Array(cols * rows * 2);
  const { x, y, w, h } = hurt.drawBox;

  const hhCenterX = x + w * 0.44;
  const hhCenterY = y + h * 0.27;
  const hhRadiusX = Math.max(1, w * 0.22);
  const hhRadiusY = Math.max(1, h * 0.2);

  let tSumX = 0;
  let tSumY = 0;
  let tHits = 0;

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      const wx = positions[i * 3];
      const wy = positions[i * 3 + 1];
      const sy = height * 0.5 - wy;
      const sx = wx + width * 0.5;

      const relY = (sy - y) / Math.max(1, h);
      const upperBand =
        smoothstep(0.16, 0.28, relY) * (1 - smoothstep(0.48, 0.64, relY));

      const dx = (sx - hhCenterX) / hhRadiusX;
      const dy = (sy - hhCenterY) / hhRadiusY;
      const dist = Math.sqrt(dx * dx + dy * dy);
      const headHandsMask = 1 - smoothstep(0.55, 1.1, dist);

      const sobMask = clamp01(upperBand * (1 - headHandsMask * 0.35));

      masks[i * 2] = sobMask;
      masks[i * 2 + 1] = headHandsMask;

      if (sobMask > 0.35 && hurt.densities[i] > 0.22) {
        tSumX += wx;
        tSumY += wy;
        tHits++;
      }
    }
  }

  const torsoCenter: Point2D =
    tHits > 0
      ? { x: tSumX / tHits, y: tSumY / tHits }
      : { x: 0, y: height * 0.5 - (y + h * 0.38) };

  return { masks, torsoCenter };
}

function findAloneAnchors(
  alone: SinglePoseSample,
  positions: Float32Array,
  cols: number,
  rows: number,
  width: number,
  height: number,
): { faceAnchor: Point2D; aloneGroundY: number } {
  const { x, y, w, h } = alone.drawBox;
  const minScreenY = y + h * 0.2;
  const maxScreenY = y + h * 0.34;
  let sumX = 0;
  let sumY = 0;
  let hits = 0;
  let leftmostWorldX = Infinity;

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      if (alone.densities[i] < 0.28) continue;
      const wx = positions[i * 3];
      const wy = positions[i * 3 + 1];
      const sy = height * 0.5 - wy;
      if (sy >= minScreenY && sy <= maxScreenY) {
        if (wx < leftmostWorldX) leftmostWorldX = wx;
      }
    }
  }

  if (Number.isFinite(leftmostWorldX)) {
    const faceBandRight = leftmostWorldX + w * 0.14;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const i = r * cols + c;
        if (alone.densities[i] < 0.28) continue;
        const wx = positions[i * 3];
        const wy = positions[i * 3 + 1];
        const sy = height * 0.5 - wy;
        if (
          sy >= minScreenY &&
          sy <= maxScreenY &&
          wx >= leftmostWorldX &&
          wx <= faceBandRight
        ) {
          sumX += wx;
          sumY += wy;
          hits++;
        }
      }
    }
  }

  const faceAnchor: Point2D =
    hits > 0
      ? { x: sumX / hits, y: sumY / hits }
      : {
          x: x + w * 0.44 - width * 0.5,
          y: height * 0.5 - (y + h * 0.28),
        };

  const aloneGroundY = height * 0.5 - (y + h);

  return { faceAnchor, aloneGroundY };
}

function findStrongFistAnchor(
  strong: SinglePoseSample,
  positions: Float32Array,
  cols: number,
  rows: number,
  height: number,
): Point2D {
  const { y, h } = strong.drawBox;
  const maxScreenY = y + h * 0.11;
  let sumX = 0;
  let sumY = 0;
  let hits = 0;

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      if (strong.densities[i] < 0.32) continue;
      const wx = positions[i * 3];
      const wy = positions[i * 3 + 1];
      const sy = height * 0.5 - wy;
      if (sy <= maxScreenY) {
        sumX += wx;
        sumY += wy;
        hits++;
      }
    }
  }

  if (hits > 0) {
    return { x: sumX / hits, y: sumY / hits };
  }

  return {
    x: 0,
    y: height * 0.5 - (y + h * 0.06),
  };
}

function buildRisingConnectionLines(
  rising: SinglePoseSample,
  positions: Float32Array,
  cols: number,
  rows: number,
  cellPx: number,
): { linePositions: Float32Array; lineCount: number } {
  const activeIndices: number[] = [];
  for (let i = 0; i < cols * rows; i++) {
    if (rising.densities[i] > 0.25) {
      activeIndices.push(i);
    }
  }

  const rng = createRng(909);
  for (let i = activeIndices.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    const tmp = activeIndices[i];
    activeIndices[i] = activeIndices[j];
    activeIndices[j] = tmp;
  }

  const maxDistSq = Math.pow(cellPx * 3.4, 2);
  const minDistSq = Math.pow(cellPx * 1.15, 2);
  const cellNeighborRange = 3;

  const activeSet = new Uint8Array(cols * rows);
  for (const idx of activeIndices) activeSet[idx] = 1;

  const segments: number[] = [];
  let count = 0;

  for (let k = 0; k < activeIndices.length && count < MAX_RISING_LINES; k++) {
    const idxA = activeIndices[k];
    const rA = Math.floor(idxA / cols);
    const cA = idxA % cols;
    const ax = positions[idxA * 3];
    const ay = positions[idxA * 3 + 1];

    let bestIdx = -1;
    let bestDistSq = maxDistSq;

    for (let dr = -cellNeighborRange; dr <= cellNeighborRange; dr++) {
      const nr = rA + dr;
      if (nr < 0 || nr >= rows) continue;
      for (let dc = -cellNeighborRange; dc <= cellNeighborRange; dc++) {
        const nc = cA + dc;
        if (nc < 0 || nc >= cols || (dr === 0 && dc === 0)) continue;
        const idxB = nr * cols + nc;
        if (!activeSet[idxB] || idxB <= idxA) continue;
        const bx = positions[idxB * 3];
        const by = positions[idxB * 3 + 1];
        const dSq = (bx - ax) * (bx - ax) + (by - ay) * (by - ay);
        if (dSq >= minDistSq && dSq <= bestDistSq) {
          if (rng() > 0.35) {
            bestDistSq = dSq;
            bestIdx = idxB;
          }
        }
      }
    }

    if (bestIdx !== -1) {
      const bx = positions[bestIdx * 3];
      const by = positions[bestIdx * 3 + 1];
      segments.push(ax, ay, 0, bx, by, 0);
      count++;
    }
  }

  return {
    linePositions: new Float32Array(segments),
    lineCount: count,
  };
}

/**
 * Samples all 4 poses centered at identical height on the SAME strict square grid.
 */
export function buildMultiPoseHalftoneGrid(
  images: Record<PoseName, HTMLImageElement>,
  viewportWidth: number,
  viewportHeight: number,
  columns: number = computeGridColumns(viewportWidth, viewportHeight),
): MultiPoseHalftoneData {
  const width = Math.max(1, Math.round(viewportWidth));
  const height = Math.max(1, Math.round(viewportHeight));
  const cellPx = width / columns;
  const cols = columns;
  const rows = Math.max(1, Math.ceil(height / cellPx));
  const count = cols * rows;

  const positions = new Float32Array(count * 3);
  const normY = new Float32Array(count);
  const randomVec = new Float32Array(count * 3);
  const rng = createRng(1337);

  const topScreenY = height * 0.15;
  const bottomScreenY = height * 0.85;
  const figureHeightWorld = bottomScreenY - topScreenY;

  let idx = 0;
  for (let r = 0; r < rows; r++) {
    const screenY = (r + 0.5) * cellPx;
    const worldY = height * 0.5 - screenY;
    const vNorm = clamp01((bottomScreenY - screenY) / figureHeightWorld);

    for (let c = 0; c < cols; c++) {
      const screenX = (c + 0.5) * cellPx;
      const worldX = -width * 0.5 + screenX;

      positions[idx * 3] = worldX;
      positions[idx * 3 + 1] = worldY;
      positions[idx * 3 + 2] = 0;
      normY[idx] = vNorm;

      randomVec[idx * 3] = rng();
      randomVec[idx * 3 + 1] = rng();
      randomVec[idx * 3 + 2] = rng();
      idx++;
    }
  }

  const hurt = sampleCenteredPoseOnGrid(
    images.hurt,
    width,
    height,
    cols,
    rows,
    cellPx,
    0.85,
  );
  const alone = sampleCenteredPoseOnGrid(
    images.alone,
    width,
    height,
    cols,
    rows,
    cellPx,
    1.0,
  );
  const rising = sampleCenteredPoseOnGrid(
    images.rising,
    width,
    height,
    cols,
    rows,
    cellPx,
    0.86,
  );
  const strong = sampleCenteredPoseOnGrid(
    images.strong,
    width,
    height,
    cols,
    rows,
    cellPx,
    0.95,
  );

  const poseSizes = new Float32Array(count * 4);
  const poseOpacities = new Float32Array(count * 4);
  const poseDensities = new Float32Array(count * 4);

  for (let i = 0; i < count; i++) {
    const j = i * 4;
    poseSizes[j] = hurt.sizes[i];
    poseSizes[j + 1] = alone.sizes[i];
    poseSizes[j + 2] = rising.sizes[i];
    poseSizes[j + 3] = strong.sizes[i];

    poseOpacities[j] = hurt.opacities[i];
    poseOpacities[j + 1] = alone.opacities[i];
    poseOpacities[j + 2] = rising.opacities[i];
    poseOpacities[j + 3] = strong.opacities[i];

    poseDensities[j] = hurt.densities[i];
    poseDensities[j + 1] = alone.densities[i];
    poseDensities[j + 2] = rising.densities[i];
    poseDensities[j + 3] = strong.densities[i];
  }

  const { masks: hurtMasks, torsoCenter: hurtTorsoCenter } = buildHurtMasks(
    hurt,
    positions,
    cols,
    rows,
    width,
    height,
  );
  const { faceAnchor, aloneGroundY } = findAloneAnchors(
    alone,
    positions,
    cols,
    rows,
    width,
    height,
  );
  const fistAnchor = findStrongFistAnchor(
    strong,
    positions,
    cols,
    rows,
    height,
  );
  const { linePositions, lineCount } = buildRisingConnectionLines(
    rising,
    positions,
    cols,
    rows,
    cellPx,
  );

  return {
    positions,
    poseSizes,
    poseOpacities,
    poseDensities,
    hurtMasks,
    normY,
    randomVec,
    risingLinePositions: linePositions,
    risingLineCount: lineCount,
    hurtTorsoCenter,
    faceAnchor,
    aloneGroundY,
    fistAnchor,
    figureHeightWorld,
    count,
    cols,
    rows,
    cellPx,
  };
}

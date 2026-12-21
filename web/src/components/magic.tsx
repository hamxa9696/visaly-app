/** Components taken from Magic UI (magicui.design, MIT licence), adapted to Visaly's colours:
 *  Globe (on cobe), BorderBeam, Ripple and NumberTicker. They run on the Motion library. */
import createGlobe, { type COBEOptions } from "cobe";
import { motion, useInView, useMotionValue, useReducedMotion, useSpring, type MotionStyle } from "motion/react";
import { memo, useEffect, useRef, useState, type CSSProperties } from "react";

const cn = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

/** Where each destination sits on the globe (latitude, longitude of the main hiring city). */
export const PLACES: Record<string, [number, number]> = {
  CA: [43.65, -79.38], GB: [51.51, -0.13], IE: [53.35, -6.26], NL: [52.37, 4.9], FR: [48.86, 2.35], IT: [45.46, 9.19],
  DE: [52.52, 13.4], SE: [59.33, 18.07], AU: [-33.87, 151.21], US: [40.71, -74.0], PK: [31.52, 74.36],
};

const MOVEMENT_DAMPING = 1400;

/** Whether this browser can draw WebGL at all (off with old graphics drivers, Remote Desktop, or
 *  graphics acceleration turned off in the browser's settings). */
function canDrawWebGL() {
  try {
    const probe = document.createElement("canvas");
    const gl = probe.getContext("webgl") ?? probe.getContext("experimental-webgl");
    (gl as WebGLRenderingContext | null)?.getExtension("WEBGL_lose_context")?.loseContext();
    return !!gl;
  } catch { return false; }
}

/** The same globe as a still picture, for a browser that cannot draw WebGL: a dotted sphere at
 *  the same tilt with the destination markers, so the hero never shows an empty space. */
function StillGlobe({ markers, phi, theta = 0.42 }: { markers: { location: [number, number]; size: number }[]; phi: number; theta?: number }) {
  const R = 46;
  // orthographic projection, turned like cobe's globe: phi round the pole, theta towards the viewer
  const at = (lat: number, lon: number) => {
    const la = (lat * Math.PI) / 180, lo = (lon * Math.PI) / 180 + phi - Math.PI / 2;
    const x = Math.cos(la) * Math.cos(lo), y = Math.sin(la), z = Math.cos(la) * Math.sin(lo);
    const y2 = y * Math.cos(theta) - z * Math.sin(theta), z2 = y * Math.sin(theta) + z * Math.cos(theta);
    return { x: 50 + R * x, y: 50 - R * y2, front: z2 > 0, depth: z2 };
  };
  const dots: { x: number; y: number; o: number }[] = [];
  for (let lat = -80; lat <= 80; lat += 10) {
    const step = 10 / Math.max(Math.cos((lat * Math.PI) / 180), 0.2);
    for (let lon = -180; lon < 180; lon += step) {
      const p = at(lat, lon);
      if (p.front) dots.push({ x: p.x, y: p.y, o: 0.18 + 0.5 * p.depth });
    }
  }
  return (
    <svg viewBox="0 0 100 100" className="size-full" role="img" aria-label="A globe of your destination countries">
      <defs>
        <radialGradient id="still-globe" cx="42%" cy="38%" r="62%">
          <stop offset="0" stopColor="#1f6b6d" /><stop offset=".7" stopColor="#0d3b45" /><stop offset="1" stopColor="#082a33" />
        </radialGradient>
        <radialGradient id="still-glow" cx="50%" cy="50%" r="50%">
          <stop offset=".86" stopColor="#4dbfad" stopOpacity="0" /><stop offset=".93" stopColor="#4dbfad" stopOpacity=".28" /><stop offset="1" stopColor="#4dbfad" stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle cx="50" cy="50" r="50" fill="url(#still-glow)" />
      <circle cx="50" cy="50" r={R} fill="url(#still-globe)" />
      {dots.map((d, i) => <circle key={i} cx={d.x} cy={d.y} r=".42" fill="#7fd6c8" opacity={d.o} />)}
      {markers.map((m, i) => {
        const p = at(m.location[0], m.location[1]);
        return p.front ? <circle key={`m${i}`} cx={p.x} cy={p.y} r={0.7 + m.size * 8} fill="#fcd34d" /> : null;
      })}
    </svg>
  );
}

/** A slowly turning globe with a marker on every destination country. Drag to turn it. */
export function Globe({ className, markers, start = 4.4 }: { className?: string; markers: { location: [number, number]; size: number }[]; start?: number }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const phiRef = useRef(start);
  const widthRef = useRef(0);
  const pointerInteracting = useRef<number | null>(null);
  const still = useReducedMotion();
  const r = useMotionValue(0);
  const rs = useSpring(r, { mass: 1, damping: 30, stiffness: 100 });
  const key = JSON.stringify(markers);
  const [flat, setFlat] = useState(() => !canDrawWebGL());

  const updatePointerInteraction = (value: number | null) => {
    pointerInteracting.current = value;
    if (canvasRef.current) canvasRef.current.style.cursor = value !== null ? "grabbing" : "grab";
  };
  const updateMovement = (clientX: number) => {
    if (pointerInteracting.current !== null) r.set(r.get() + (clientX - pointerInteracting.current) / MOVEMENT_DAMPING);
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || flat) return;
    const onResize = () => { widthRef.current = canvas.offsetWidth; };
    window.addEventListener("resize", onResize);
    onResize();
    const config: COBEOptions = {
      width: widthRef.current * 2, height: widthRef.current * 2, devicePixelRatio: 2,
      phi: start, theta: 0.42, dark: 1, diffuse: 1.6, mapSamples: 16000, mapBrightness: 5.5,
      baseColor: [0.16, 0.42, 0.44], markerColor: [0.99, 0.83, 0.3], glowColor: [0.3, 0.75, 0.68],
      markers,
      onRender: (state) => {
        if (!pointerInteracting.current && !still) phiRef.current += 0.0035;
        state.phi = phiRef.current + rs.get();
        state.width = widthRef.current * 2;
        state.height = widthRef.current * 2;
      },
    };
    let globe: { destroy: () => void } | null = null;
    const lost = () => setFlat(true);  // the graphics driver dropped WebGL: show the picture
    canvas.addEventListener("webglcontextlost", lost);
    try { globe = createGlobe(canvas, config); } catch {
      canvas.removeEventListener("webglcontextlost", lost);
      window.removeEventListener("resize", onResize);
      setFlat(true);
      return;
    }
    const shown = setTimeout(() => { canvas.style.opacity = "1"; }, 0);
    return () => {
      clearTimeout(shown); globe?.destroy();
      canvas.removeEventListener("webglcontextlost", lost); window.removeEventListener("resize", onResize);
    };
  }, [rs, key, still, flat]); // eslint-disable-line

  if (flat) return (
    <div className={cn("absolute inset-0 mx-auto aspect-square w-full max-w-[600px]", className)} aria-hidden>
      <StillGlobe markers={markers} phi={start} />
    </div>
  );

  return (
    <div className={cn("absolute inset-0 mx-auto aspect-square w-full max-w-[600px]", className)} aria-hidden>
      <canvas ref={canvasRef} className="size-full opacity-0 transition-opacity duration-700 [contain:layout_paint_size]"
        onPointerDown={(e) => { pointerInteracting.current = e.clientX; updatePointerInteraction(e.clientX); }}
        onPointerUp={() => updatePointerInteraction(null)} onPointerOut={() => updatePointerInteraction(null)}
        onMouseMove={(e) => updateMovement(e.clientX)} onTouchMove={(e) => e.touches[0] && updateMovement(e.touches[0].clientX)} />
    </div>
  );
}

/** A light that travels round the border of its (relative, rounded) parent. */
export function BorderBeam({ className, size = 90, delay = 0, duration = 6, colorFrom = "#5eead4", colorTo = "#60a5fa", reverse = false, borderWidth = 1.5 }: {
  className?: string; size?: number; delay?: number; duration?: number; colorFrom?: string; colorTo?: string; reverse?: boolean; borderWidth?: number;
}) {
  const still = useReducedMotion();
  if (still) return null;
  return (
    <div className="pointer-events-none absolute inset-0 rounded-[inherit] border-(length:--border-beam-width) border-transparent mask-[linear-gradient(transparent,transparent),linear-gradient(#000,#000)] mask-intersect [mask-clip:padding-box,border-box]"
      style={{ "--border-beam-width": `${borderWidth}px` } as CSSProperties}>
      <motion.div className={cn("absolute aspect-square bg-linear-to-l from-(--color-from) via-(--color-to) to-transparent", className)}
        style={{ width: size, offsetPath: `rect(0 auto auto 0 round ${size}px)`, "--color-from": colorFrom, "--color-to": colorTo } as MotionStyle}
        initial={{ offsetDistance: "0%" }} animate={{ offsetDistance: reverse ? ["100%", "0%"] : ["0%", "100%"] }}
        transition={{ repeat: Infinity, ease: "linear", duration, delay: -delay }} />
    </div>
  );
}

/** Rings that breathe out from the centre of their (relative) parent. */
export const Ripple = memo(function Ripple({ mainCircleSize = 120, mainCircleOpacity = 0.26, numCircles = 6, step = 70, className, color = "13 148 136" }: {
  mainCircleSize?: number; mainCircleOpacity?: number; numCircles?: number; step?: number; className?: string; color?: string;
}) {
  return (
    <div className={cn("pointer-events-none absolute inset-0 select-none overflow-hidden rounded-[inherit]", className)} aria-hidden>
      {Array.from({ length: numCircles }, (_, i) => {
        const size = mainCircleSize + i * step;
        return (
          <div key={i} className="animate-ripple absolute rounded-full motion-reduce:animate-none"
            style={{ "--i": i, width: size, height: size, opacity: Math.max(0.04, mainCircleOpacity - i * 0.04), animationDelay: `${i * 0.06}s`,
              border: `1px solid rgb(${color} / .55)`, background: `rgb(${color} / .10)`, top: "50%", left: "50%", transform: "translate(-50%, -50%) scale(1)" } as CSSProperties} />
        );
      })}
    </div>
  );
});

/** A number that rolls up to its value on a spring, and on to the next value when it changes. */
export function NumberTicker({ value, delay = 0, className }: { value: number; delay?: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const still = useReducedMotion();
  const motionValue = useMotionValue(still ? value : 0);
  const springValue = useSpring(motionValue, { damping: 34, stiffness: 120 });
  const isInView = useInView(ref, { once: true, margin: "0px" });
  useEffect(() => {
    if (!isInView) return;
    const timer = setTimeout(() => motionValue.set(value), delay * 1000);
    return () => clearTimeout(timer);
  }, [motionValue, isInView, delay, value]);
  useEffect(() => springValue.on("change", (latest) => {
    if (ref.current) ref.current.textContent = Intl.NumberFormat().format(Math.round(latest));
  }), [springValue]);
  return <span ref={ref} className={cn("inline-block tabular-nums", className)}>{still ? value.toLocaleString() : 0}</span>;
}

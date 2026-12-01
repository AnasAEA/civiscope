"use client";

import { animate, useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";

/**
 * Counts up to a real number once it scrolls into view. The server renders the final value, so readers
 * without JavaScript, screen readers and reduced-motion users always get the real number.
 */
export function Ticker({ value, className }: { value: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const seen = useInView(ref, { once: true, amount: 0.6 });
  const reduce = useReducedMotion();
  const [shown, setShown] = useState(value);

  useEffect(() => {
    if (!seen || reduce) return;
    const controls = animate(0, value, { duration: 1.4, ease: [0.19, 1, 0.22, 1], onUpdate: (v) => setShown(Math.round(v)) });
    return () => controls.stop();
  }, [seen, reduce, value]);

  return (
    <span ref={ref} className={className}>
      <span aria-hidden>{shown}</span>
      <span className="sr-only">{value}</span>
    </span>
  );
}

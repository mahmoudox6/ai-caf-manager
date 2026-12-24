"use client";

import { useEffect, useRef, type ComponentPropsWithoutRef } from "react";
import {
  useInView,
  useMotionValue,
  useReducedMotion,
  useSpring,
} from "motion/react";
import { formatNumber as formatLocalizedNumber } from "@/lib/format";

/**
 * Adapted from Magic UI's NumberTicker (MIT): https://github.com/magicuidesign/magicui
 */
interface NumberTickerProps extends ComponentPropsWithoutRef<"span"> {
  value: number;
  locale: string;
  startValue?: number;
  delay?: number;
  decimalPlaces?: number;
}

function formatNumber(value: number, locale: string, decimalPlaces: number) {
  return formatLocalizedNumber(
    Number(value.toFixed(decimalPlaces)),
    locale,
    {
      minimumFractionDigits: decimalPlaces,
      maximumFractionDigits: decimalPlaces,
    },
  );
}

export function NumberTicker({
  value,
  locale,
  startValue = 0,
  delay = 0,
  decimalPlaces = 0,
  className,
  ...props
}: NumberTickerProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const motionValue = useMotionValue(startValue);
  const springValue = useSpring(motionValue, { damping: 60, stiffness: 100 });
  const isInView = useInView(ref, { once: true });
  const prefersReducedMotion = useReducedMotion();
  const formattedValue = formatNumber(value, locale, decimalPlaces);

  useEffect(() => {
    if (prefersReducedMotion || !isInView) return;

    const timer = window.setTimeout(() => motionValue.set(value), delay * 1000);
    return () => window.clearTimeout(timer);
  }, [delay, isInView, motionValue, prefersReducedMotion, value]);

  useEffect(() => {
    if (prefersReducedMotion) return;

    if (ref.current) {
      ref.current.textContent = formatNumber(
        motionValue.get(),
        locale,
        decimalPlaces,
      );
    }
    return springValue.on("change", (latest) => {
      if (ref.current) {
        ref.current.textContent = formatNumber(latest, locale, decimalPlaces);
      }
    });
  }, [decimalPlaces, locale, motionValue, prefersReducedMotion, springValue]);

  return (
    <>
      <span
        ref={ref}
        aria-hidden="true"
        className={className}
        {...props}
      >
        {prefersReducedMotion
          ? formattedValue
          : formatNumber(startValue, locale, decimalPlaces)}
      </span>
      <span className="sr-only">{formattedValue}</span>
    </>
  );
}

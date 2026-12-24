"use client";

import { useRef } from "react";
import {
  motion,
  useInView,
  useReducedMotion,
  type HTMLMotionProps,
  type Variants,
} from "motion/react";

/**
 * Adapted from Magic UI's BlurFade (MIT): https://github.com/magicuidesign/magicui
 */
interface BlurFadeProps extends HTMLMotionProps<"div"> {
  delay?: number;
  duration?: number;
  offset?: number;
}

export function BlurFade({
  children,
  className,
  delay = 0,
  duration = 0.42,
  offset = 12,
  ...props
}: BlurFadeProps) {
  const ref = useRef<HTMLDivElement>(null);
  const isInView = useInView(ref, { once: true, margin: "-48px" });
  const prefersReducedMotion = useReducedMotion();
  const variants: Variants = {
    hidden: {
      y: offset,
      opacity: 0,
      filter: "blur(4px)",
    },
    visible: {
      y: 0,
      opacity: 1,
      filter: "blur(0px)",
    },
  };

  return (
    <motion.div
      ref={ref}
      initial={prefersReducedMotion ? false : "hidden"}
      animate={prefersReducedMotion || isInView ? "visible" : "hidden"}
      variants={variants}
      transition={{
        duration: prefersReducedMotion ? 0 : duration,
        delay: prefersReducedMotion ? 0 : delay,
        ease: "easeOut",
      }}
      className={className}
      {...props}
    >
      {children}
    </motion.div>
  );
}

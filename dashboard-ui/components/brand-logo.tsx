import { cn } from "@/lib/utils";

interface BrandLogoMarkProps {
  className?: string;
}

/**
 * Minimalist geometric brand mark combining a coffee cup, restaurant plate arc,
 * and a vibrant teal AI spark with connected nodes.
 */
export function BrandLogoMark({ className }: BrandLogoMarkProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 180 180"
      fill="none"
      aria-hidden="true"
      className={cn("size-10 shrink-0", className)}
    >
      {/* Warm cream badge background for consistent contrast in light & dark mode */}
      <rect width="180" height="180" rx="38" fill="#FAF6F0" />

      {/* AI Intelligence: connected nodes + 4-point spark */}
      <g>
        <line
          x1="62"
          y1="56"
          x2="88"
          y2="42"
          stroke="#0EA5A0"
          strokeWidth="3.5"
          strokeLinecap="round"
        />
        <line
          x1="88"
          y1="42"
          x2="120"
          y2="30"
          stroke="#0EA5A0"
          strokeWidth="3.5"
          strokeLinecap="round"
        />
        <circle cx="62" cy="56" r="5" fill="#0EA5A0" />
        <circle cx="120" cy="30" r="6" fill="#0EA5A0" />
        <path
          d="M 88 22
             C 89.4 34.5 95.5 40.6 108 42
             C 95.5 43.4 89.4 49.5 88 62
             C 86.6 49.5 80.5 43.4 68 42
             C 80.5 40.6 86.6 34.5 88 22 Z"
          fill="#0EA5A0"
        />
      </g>

      {/* Coffee cup & restaurant plate silhouette */}
      <g>
        <path
          d="M 42 78 H 134 V 110 A 46 40 0 0 1 42 110 Z"
          fill="#2B1911"
        />
        <path
          d="M 132 88 H 145 A 15 15 0 0 1 145 118 H 132"
          fill="none"
          stroke="#2B1911"
          strokeWidth="10"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M 30 158 Q 88 172 146 158"
          fill="none"
          stroke="#2B1911"
          strokeWidth="9.5"
          strokeLinecap="round"
        />
      </g>
    </svg>
  );
}

interface BrandLogoProps {
  className?: string;
  markClassName?: string;
  showWordmark?: boolean;
}

export function BrandLogo({
  className,
  markClassName,
  showWordmark = true,
}: BrandLogoProps) {
  return (
    <div className={cn("inline-flex items-center gap-3", className)}>
      <BrandLogoMark
        className={cn(
          "size-10 border border-[#2B1911]/10 rounded-xl dark:border-white/10",
          markClassName,
        )}
      />
      {showWordmark && (
        <span className="text-[17px] font-bold tracking-tight text-foreground">
          <span className="text-[#0EA5A0]">AI</span> Cafe Manager
        </span>
      )}
    </div>
  );
}

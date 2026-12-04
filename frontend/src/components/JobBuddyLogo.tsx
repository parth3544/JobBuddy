interface JobBuddyLogoProps {
  size?: "sm" | "md" | "lg";
  showText?: boolean;
  subtitle?: string;
}

const SIZE_CLASSES = {
  sm: "h-7 w-7",
  md: "h-8 w-8",
  lg: "h-9 w-9",
} as const;

export function JobBuddyLogo({
  size = "sm",
  showText = true,
  subtitle,
}: JobBuddyLogoProps) {
  return (
    <span className="inline-flex items-center gap-2.5 shrink-0">
      <svg
        viewBox="0 0 64 64"
        fill="none"
        aria-hidden="true"
        className={`${SIZE_CLASSES[size]} shrink-0`}
      >
        <defs>
          <linearGradient id="jb-logo-bg" x1="8" y1="6" x2="56" y2="58" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#1F6B4F" />
            <stop offset="100%" stopColor="#1F6B4F" />
          </linearGradient>
        </defs>
        <rect width="64" height="64" rx="14" fill="url(#jb-logo-bg)" />
        <path
          d="M24 22v-3a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4v3"
          stroke="#FFFFFF"
          strokeWidth="3.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <rect
          x="14"
          y="22"
          width="36"
          height="26"
          rx="6"
          fill="#FFFFFF"
          fillOpacity="0.16"
          stroke="#FFFFFF"
          strokeWidth="3.2"
        />
        <path
          d="M25 35.5l4.5 4.5 9.5-10"
          stroke="#E8A317"
          strokeWidth="3.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      {showText && (
        <span className="flex flex-col">
          <span className="font-display font-bold text-sm sm:text-base tracking-tight text-ink leading-tight">
            JobBuddy
          </span>
          {subtitle && (
            <span className="text-xs font-normal text-muted leading-tight">
              {subtitle}
            </span>
          )}
        </span>
      )}
    </span>
  );
}

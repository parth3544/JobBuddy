import { ButtonHTMLAttributes } from "react";

type Variant = "primary" | "secondary" | "danger" | "ghost";
type Size    = "sm" | "md";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  loadingText?: string;
}

const VARIANT_CLASSES: Record<Variant, string> = {
  primary:   "bg-fern text-white hover:bg-fern-hover disabled:opacity-50",
  secondary: "bg-surface border border-line-2 text-ink hover:bg-surface-2 disabled:opacity-50",
  danger:    "bg-rose-700 text-white hover:bg-rose-800 disabled:opacity-50",
  ghost:     "text-ink-2 hover:text-ink hover:bg-surface-2 disabled:opacity-50",
};

const SIZE_CLASSES: Record<Size, string> = {
  // md is 44px tall: a comfortable touch target on phones.
  sm: "h-9 px-3.5 text-sm rounded-control",
  md: "h-11 px-5 text-sm rounded-control",
};

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  loadingText,
  children,
  disabled,
  className = "",
  ...props
}: ButtonProps) {
  return (
    <button
      disabled={disabled || loading}
      className={`inline-flex items-center justify-center gap-2 font-semibold transition-colors ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...props}
    >
      {loading && loadingText ? loadingText : children}
    </button>
  );
}

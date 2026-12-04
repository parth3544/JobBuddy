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
  primary:   "bg-[#4F46E5] text-white hover:bg-[#4338CA] shadow-sm active:scale-[0.99] disabled:opacity-50",
  secondary: "bg-[#FFFDF9] border border-[#D4CBB3] text-[#1E1B2E] hover:bg-[#F2ECE1] active:scale-[0.99] disabled:opacity-50",
  danger:    "bg-rose-600 text-white hover:bg-rose-700 shadow-sm active:scale-[0.99] disabled:opacity-50",
  ghost:     "text-[#57536E] hover:text-[#1E1B2E] hover:bg-[#F2ECE1] disabled:opacity-50",
};

const SIZE_CLASSES: Record<Size, string> = {
  sm: "px-3.5 py-1.5 text-xs rounded-xl",
  md: "px-5 py-2.5 text-sm rounded-xl",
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
      className={`font-medium transition-colors ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...props}
    >
      {loading && loadingText ? loadingText : children}
    </button>
  );
}

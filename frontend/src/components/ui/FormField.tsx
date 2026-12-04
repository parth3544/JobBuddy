import { InputHTMLAttributes, TextareaHTMLAttributes } from "react";

interface BaseFieldProps {
  label: string;
  hint?: string;
  error?: string;
  required?: boolean;
}

interface InputFieldProps extends BaseFieldProps, InputHTMLAttributes<HTMLInputElement> {
  as?: "input";
}

interface TextareaFieldProps extends BaseFieldProps, TextareaHTMLAttributes<HTMLTextAreaElement> {
  as: "textarea";
  rows?: number;
}

type FormFieldProps = InputFieldProps | TextareaFieldProps;

const INPUT_CLS =
  "w-full bg-surface border border-line-2 rounded-control px-3.5 h-11 text-sm text-ink placeholder:text-muted transition-all focus:outline-none focus:border-fern";

export function FormField(props: FormFieldProps) {
  const { label, hint, error, required, as = "input", ...rest } = props;

  return (
    <div>
      <label className="block text-sm font-semibold text-ink mb-1.5">
        {label}
        {required && <span className="text-rose-500 ml-0.5">*</span>}
      </label>
      {as === "textarea" ? (
        <textarea
          className={INPUT_CLS.replace("h-11", "py-2.5") + " resize-y"}
          {...(rest as TextareaHTMLAttributes<HTMLTextAreaElement>)}
        />
      ) : (
        <input className={INPUT_CLS} {...(rest as InputHTMLAttributes<HTMLInputElement>)} />
      )}
      {hint && <p className="text-xs text-muted mt-1.5">{hint}</p>}
      {error && <p className="text-xs text-rose-600 mt-1.5 font-medium">{error}</p>}
    </div>
  );
}

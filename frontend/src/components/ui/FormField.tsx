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
  "w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] placeholder:text-[#7E7994] transition-all focus:outline-none focus:border-[#4F46E5]";

export function FormField(props: FormFieldProps) {
  const { label, hint, error, required, as = "input", ...rest } = props;

  return (
    <div>
      <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
        {label}
        {required && <span className="text-rose-500 ml-0.5">*</span>}
      </label>
      {as === "textarea" ? (
        <textarea
          className={INPUT_CLS + " resize-none"}
          {...(rest as TextareaHTMLAttributes<HTMLTextAreaElement>)}
        />
      ) : (
        <input className={INPUT_CLS} {...(rest as InputHTMLAttributes<HTMLInputElement>)} />
      )}
      {hint && <p className="text-xs text-[#7E7994] mt-1.5">{hint}</p>}
      {error && <p className="text-xs text-rose-600 mt-1.5 font-medium">{error}</p>}
    </div>
  );
}

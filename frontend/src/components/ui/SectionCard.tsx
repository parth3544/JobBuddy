interface SectionCardProps {
  title: string;
  description?: string;
  children: React.ReactNode;
  className?: string;
  action?: React.ReactNode;
}

export function SectionCard({ title, description, children, className = "", action }: SectionCardProps) {
  return (
    <section className={`bento-card rounded-2xl p-6 mb-6 ${className}`}>
      <div className={`flex items-start justify-between gap-4 ${description ? "mb-1" : "mb-4"}`}>
        <h2 className="font-display text-base font-semibold text-[#1E1B2E]">{title}</h2>
        {action}
      </div>
      {description && <p className="text-sm text-[#57536E] mb-4">{description}</p>}
      {children}
    </section>
  );
}

interface SectionCardProps {
  title: string;
  description?: string;
  children: React.ReactNode;
  className?: string;
  action?: React.ReactNode;
}

export function SectionCard({ title, description, children, className = "", action }: SectionCardProps) {
  return (
    <section className={`panel p-5 sm:p-6 mb-6 ${className}`}>
      <div className={`flex flex-wrap items-start justify-between gap-3 ${description ? "mb-1" : "mb-4"}`}>
        <h2 className="font-display text-lg font-semibold text-ink">{title}</h2>
        {action}
      </div>
      {description && <p className="text-sm text-muted mb-5 max-w-[70ch]">{description}</p>}
      {children}
    </section>
  );
}

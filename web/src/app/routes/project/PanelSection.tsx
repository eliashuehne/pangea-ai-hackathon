export function PanelSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="grid gap-3">
      <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">{title}</h3>
      {children}
    </section>
  );
}

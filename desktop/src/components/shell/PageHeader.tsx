export function PageHeader({ description }: { description: string }) {
  return <p className="mb-3 max-w-[72ch] text-sm text-muted-foreground sm:mb-4">{description}</p>
}

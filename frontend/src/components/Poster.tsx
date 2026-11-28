import { posterUrl } from "../lib/api";

export default function Poster({
  path, title, size = "w342", className = "",
}: { path: string | null; title: string; size?: "w185" | "w342" | "w500"; className?: string }) {
  const url = posterUrl(path, size);
  return (
    <div className={`relative aspect-[2/3] overflow-hidden rounded-sm bg-ink-3 ring-1 ring-line/80 ${className}`}>
      {url ? (
        <img src={url} alt={`Poster for ${title}`} loading="lazy" className="absolute inset-0 size-full object-cover" />
      ) : (
        <div className="absolute inset-0 p-3 flex items-end bg-gradient-to-b from-ink-3 to-ink-2">
          <span className="font-display text-sm leading-tight text-paper-2">{title}</span>
        </div>
      )}
    </div>
  );
}

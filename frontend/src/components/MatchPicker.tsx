import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, posterUrl, type Candidate, type FilmDetail } from "../lib/api";
import { Button, ErrorNote } from "./ui";

/** Choose the right TMDB record for a film: stored candidates, or a fresh search. */
export default function MatchPicker({ film, onDone }: { film: FilmDetail; onDone?: () => void }) {
  const qc = useQueryClient();
  const [q, setQ] = useState(film.letterboxd_title);
  const [submitted, setSubmitted] = useState<string | null>(null);
  const search = useQuery({
    queryKey: ["candidates", film.id, submitted],
    queryFn: () => api.searchCandidates(film.id, submitted!),
    enabled: submitted !== null,
  });
  const act = useMutation({
    mutationFn: (body: Parameters<typeof api.setMatch>[1]) => api.setMatch(film.id, body),
    onSuccess: () => {
      for (const key of ["film", "collection", "profile", "matching", "review"]) qc.invalidateQueries({ queryKey: [key] });
      onDone?.();
    },
  });
  const candidates: Candidate[] = submitted !== null ? search.data ?? [] : film.match_candidates;

  return (
    <div className="space-y-4">
      <form
        className="flex gap-2"
        onSubmit={(e) => { e.preventDefault(); if (q.trim()) setSubmitted(q.trim()); }}
      >
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label="Search TMDB"
          className="flex-1 bg-ink border border-line rounded-sm px-3 py-1.5 text-sm focus:border-brass outline-none"
        />
        <Button variant="ghost" type="submit">Search TMDB</Button>
      </form>
      {search.isFetching && <p className="text-xs text-paper-3">Searching…</p>}
      <ErrorNote error={search.error || act.error} />
      {candidates.length === 0 && !search.isFetching && <p className="text-sm text-paper-3">No candidates. Try another search.</p>}
      <ul className="divide-y divide-line">
        {candidates.slice(0, 8).map((c) => (
          <li key={c.external_id} className="flex gap-3 py-3 items-start">
            <div className="w-10 shrink-0 aspect-[2/3] bg-ink-3 rounded-sm overflow-hidden">
              {c.poster_path && <img src={posterUrl(c.poster_path, "w185")!} alt="" className="size-full object-cover" loading="lazy" />}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm text-paper">
                {c.title} <span className="text-paper-3 tabular">{c.year ?? ""}</span>
              </p>
              {c.original_title && c.original_title !== c.title && <p className="text-xs text-paper-3">{c.original_title}</p>}
              {c.overview && <p className="text-xs text-paper-3 line-clamp-2 mt-1">{c.overview}</p>}
            </div>
            <Button
              variant="ghost"
              className="shrink-0 !px-3 !py-1"
              disabled={act.isPending}
              onClick={() => act.mutate({ action: "match", tmdb_id: Number(c.external_id) })}
            >
              This one
            </Button>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-4 text-xs">
        <button className="text-paper-3 hover:text-paper" onClick={() => act.mutate({ action: "ignore" })}>
          None of these: skip this film
        </button>
        {(film.match_status === "matched" || film.match_status === "manual") && (
          <button className="text-paper-3 hover:text-paper" onClick={() => act.mutate({ action: "unmatch" })}>
            Unlink the current match
          </button>
        )}
      </div>
    </div>
  );
}

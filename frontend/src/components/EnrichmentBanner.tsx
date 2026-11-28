import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api } from "../lib/api";
import { usePlayer } from "../lib/player";

/** Shows metadata-fetching progress (TMDB details, then Wikidata facts) and refreshes pages when it ends. */
export default function EnrichmentBanner() {
  const { playerId } = usePlayer();
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["enrichment", playerId],
    queryFn: () => api.enrichmentStatus(playerId!),
    refetchInterval: (q) => (q.state.data?.running ? 2000 : 20_000),
  });
  const retry = useMutation({
    mutationFn: api.runEnrichment,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["enrichment"] }),
  });
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && data && !data.running) {
      for (const key of ["metadata", "people", "person"]) qc.invalidateQueries({ queryKey: [key] });
    }
    wasRunning.current = !!data?.running;
  }, [data, qc]);

  if (!data || data.matched_films === 0) return null;
  const pending = data.tmdb_pending;
  if (!data.running && pending === 0 && !data.last_error) return null;

  const done = data.matched_films - pending;
  const label = data.running
    ? data.stage === "wikidata"
      ? `Adding facts from Wikidata · ${data.processed.toLocaleString()} so far`
      : "Fetching cast, crew and details from TMDB"
    : data.last_error
      ? "Fetching film details stopped"
      : "Film details waiting to be fetched";

  return (
    <div className="border-b border-line/60 bg-ink-2">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 py-2 flex items-center gap-4 text-sm">
        <span className="text-paper-2 truncate">{label}</span>
        <div className="flex-1 min-w-12 h-1 bg-ink-3 rounded overflow-hidden" role="progressbar"
             aria-valuenow={done} aria-valuemax={data.matched_films} aria-label="Films with details">
          <div className="h-full bg-brass/70 transition-all" style={{ width: `${(done / data.matched_films) * 100}%` }} />
        </div>
        <span className="tabular text-paper-3 whitespace-nowrap">{done.toLocaleString()}/{data.matched_films.toLocaleString()}</span>
        {!data.running && (
          <button onClick={() => retry.mutate()} disabled={retry.isPending} className="text-brass hover:text-brass-2 whitespace-nowrap">
            {data.last_error ? "Retry" : "Fetch now"}
          </button>
        )}
      </div>
      {data.last_error && !data.running && (
        <p className="mx-auto max-w-6xl px-4 sm:px-6 pb-2 text-xs text-bad">{data.last_error}</p>
      )}
    </div>
  );
}

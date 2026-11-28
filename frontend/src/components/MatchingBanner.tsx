import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { api } from "../lib/api";
import { usePlayer } from "../lib/player";

/** Shows TMDB matching progress while it runs and refreshes data when it finishes. */
export default function MatchingBanner() {
  const { playerId } = usePlayer();
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["matching", playerId],
    queryFn: () => api.matchingStatus(playerId!),
    refetchInterval: (q) => (q.state.data?.running ? 1500 : 15_000),
  });
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && data && !data.running) {
      qc.invalidateQueries({ queryKey: ["collection"] });
      qc.invalidateQueries({ queryKey: ["profile"] });
      qc.invalidateQueries({ queryKey: ["film"] });
    }
    wasRunning.current = !!data?.running;
  }, [data, qc]);

  if (!data) return null;
  const c = data.counts;
  const total = Object.values(c).reduce((a, b) => a + (b ?? 0), 0);
  const pending = c.pending ?? 0;
  const review = (c.ambiguous ?? 0) + (c.unmatched ?? 0);

  if (data.running || pending > 0) {
    const done = total - pending;
    return (
      <div className="border-b border-line/60 bg-ink-2">
        <div className="mx-auto max-w-6xl px-4 sm:px-6 py-2 flex items-center gap-4 text-sm">
          <span className="text-paper-2 whitespace-nowrap">
            {data.running ? "Matching films with TMDB" : data.provider_configured ? "Films waiting to be matched" : "TMDB not configured"}
          </span>
          <div className="flex-1 h-1 bg-ink-3 rounded overflow-hidden" role="progressbar" aria-valuenow={done} aria-valuemax={total}>
            <div className="h-full bg-brass transition-all" style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
          </div>
          <span className="tabular text-paper-3">{done}/{total}</span>
        </div>
        {data.last_error && <p className="mx-auto max-w-6xl px-4 sm:px-6 pb-2 text-xs text-bad">{data.last_error}</p>}
      </div>
    );
  }
  if (review > 0) {
    return (
      <div className="border-b border-line/60 bg-ink-2">
        <div className="mx-auto max-w-6xl px-4 sm:px-6 py-2 text-sm text-paper-2">
          {review} film{review === 1 ? "" : "s"} couldn't be matched automatically.{" "}
          <Link to="/review" className="text-brass hover:text-brass-2">Review matches →</Link>
        </div>
      </div>
    );
  }
  return null;
}

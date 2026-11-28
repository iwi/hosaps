import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { usePlayer } from "../lib/player";
import { Button, ErrorNote } from "./ui";

const SIZES = [5, 25, 100];
const REASONS: Record<string, string> = {
  quote_not_in_source: "quote not in the plot", checker_unsure: "checker unsure", checker_disagrees: "checker disagreed",
  bad_options: "bad options", bad_answer: "bad answer", answer_in_question: "answer in question", not_checked: "not checked",
};

const usd = (n: number) => `$${n < 1 ? n.toFixed(3) : n.toFixed(2)}`;

/** Start and follow AI plot-question runs. Each run costs API credit, so it only starts on request. */
export default function AIQuestionsPanel() {
  const { playerId } = usePlayer();
  const qc = useQueryClient();
  const [size, setSize] = useState(5);
  const { data: s } = useQuery({
    queryKey: ["ai-status", playerId],
    queryFn: () => api.aiStatus(playerId!),
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  });
  const run = useMutation({
    mutationFn: () => api.runAI(playerId!, size),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-status"] }),
  });
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && s && !s.running) {
      for (const k of ["bank", "bank-stats"]) qc.invalidateQueries({ queryKey: [k] });
    }
    wasRunning.current = !!s?.running;
  }, [s, qc]);
  if (!s) return null;

  const r = s.current_run;
  const estimate = s.totals.avg_cost_per_film != null ? size * s.totals.avg_cost_per_film : null;
  const done = r ? r.films_done + r.no_plot : 0;
  return (
    <section className="border border-line rounded-sm p-5 bg-ink-2 mb-10">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-display text-xl font-light">Plot questions written by AI</h2>
        <span className="text-xs text-paper-3">{s.model} · from Wikipedia plot summaries</span>
      </div>
      <p className="text-sm text-paper-2 mt-2 max-w-2xl">
        Claude writes questions from each film's Wikipedia plot. Each answer must quote the passage that proves it; the quote is
        checked against the text, and a second, blind check must reach the same answer. Anything that fails is discarded.
      </p>
      <p className="text-xs text-paper-3 mt-3 tabular">
        So far: {s.totals.films} films · {s.totals.kept} questions kept of {s.totals.proposed} written · {usd(s.totals.cost_usd)}
        {s.totals.avg_cost_per_film != null && ` (${usd(s.totals.avg_cost_per_film)} per film)`}
        {s.films_waiting != null && ` · ${s.films_waiting.toLocaleString()} of your films not done yet`}
      </p>

      {s.running && r ? (
        <div className="mt-4 text-sm">
          <p className="text-paper-2">Writing questions… {done}/{r.films_requested} films · {r.kept} kept · {usd(r.cost_usd)}</p>
          <div className="h-1 bg-ink-3 rounded overflow-hidden mt-2">
            <div className="h-full bg-brass transition-all" style={{ width: `${r.films_requested ? (done / r.films_requested) * 100 : 0}%` }} />
          </div>
        </div>
      ) : (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <span className="text-sm text-paper-3">Films:</span>
          {SIZES.map((n) => (
            <button key={n} onClick={() => setSize(n)} aria-pressed={size === n}
                    className={`rounded-full border px-3 py-1 text-sm ${size === n ? "border-brass text-paper" : "border-line text-paper-2"}`}>
              {n}
            </button>
          ))}
          <Button onClick={() => run.mutate()} disabled={run.isPending || s.films_waiting === 0}>
            Write questions{estimate != null ? ` (about ${usd(estimate)})` : ""}
          </Button>
          {!s.key_configured && <span className="text-xs text-warn">Needs ANTHROPIC_API_KEY in .env</span>}
        </div>
      )}
      {r && !s.running && r.films_requested > 0 && (
        <p className="text-xs text-paper-3 mt-3">
          Last run: {r.films_done} films, {r.no_plot} without a Wikipedia plot, {r.kept} kept of {r.proposed}, {usd(r.cost_usd)}.
          {Object.keys(r.rejected).length > 0 &&
            ` Rejected: ${Object.entries(r.rejected).map(([k, v]) => `${v} ${REASONS[k] ?? k}`).join(", ")}.`}
        </p>
      )}
      <div className="mt-3"><ErrorNote error={run.error || s.last_error} /></div>
    </section>
  );
}

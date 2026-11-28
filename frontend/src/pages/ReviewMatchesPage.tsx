import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import MatchPicker from "../components/MatchPicker";
import { ErrorNote, Loading, PageTitle, StatusPill } from "../components/ui";
import { api } from "../lib/api";
import { usePlayer } from "../lib/player";

export default function ReviewMatchesPage() {
  const { playerId } = usePlayer();
  const [open, setOpen] = useState<number | null>(null);
  const list = useQuery({
    queryKey: ["review", playerId],
    queryFn: () => api.collection(playerId!, { filter: "needs_review", sort: "title", limit: 500 }),
  });
  const detail = useQuery({
    queryKey: ["film", open, playerId],
    queryFn: () => api.film(open!, playerId!),
    enabled: open !== null,
  });
  const items = list.data?.items.filter((f) => f.match_status !== "pending") ?? [];

  return (
    <div className="max-w-3xl rise">
      <PageTitle eyebrow="Film matching">Films that need your help</PageTitle>
      <p className="text-paper-2 text-sm mb-8 max-w-xl">
        Hosaps couldn't confidently match these titles to TMDB. Questions are only generated for matched films,
        so pick the right one, or mark films that aren't on TMDB.
      </p>
      {list.isLoading && <Loading />}
      <ErrorNote error={list.error} />
      {list.data && items.length === 0 && (
        <p className="text-paper-3">Nothing to review. <Link to="/films" className="text-brass">Back to your films →</Link></p>
      )}
      <ul className="divide-y divide-line border-y border-line">
        {items.map((f) => (
          <li key={f.id}>
            <button onClick={() => setOpen(open === f.id ? null : f.id)} className="w-full flex items-center gap-4 py-3 text-left hover:bg-ink-2 px-2">
              <span className="flex-1">
                {f.title} <span className="text-paper-3 tabular">{f.year ?? ""}</span>
              </span>
              <StatusPill status={f.match_status} />
            </button>
            {open === f.id && (
              <div className="px-2 pb-6">
                {detail.data && detail.data.id === f.id ? <MatchPicker film={detail.data} onDone={() => setOpen(null)} /> : <Loading />}
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

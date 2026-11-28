import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import Poster from "../components/Poster";
import { ErrorNote, Loading, PageTitle } from "../components/ui";
import { api } from "../lib/api";
import { plural, stars } from "../lib/format";
import { usePlayer } from "../lib/player";

const FILTERS = [
  ["", "All"], ["rated", "Rated"], ["unrated", "Unrated"], ["reviewed", "Reviewed"], ["liked", "Liked"],
  ["rewatched", "Rewatched"], ["shared", "Shared"], ["needs_review", "Unmatched"],
] as const;
const SORTS = [
  ["recent", "Recently watched"], ["title", "Title"], ["year", "Newest"], ["year_asc", "Oldest"],
  ["rating", "Your rating"], ["watches", "Most watched"],
] as const;
const PAGE = 60;

export default function CollectionPage() {
  const { playerId } = usePlayer();
  const [params, setParams] = useSearchParams();
  const filter = params.get("filter") ?? "";
  const sort = params.get("sort") ?? "recent";
  const decade = params.get("decade") ?? "";
  const [q, setQ] = useState(params.get("q") ?? "");
  const [debouncedQ, setDebouncedQ] = useState(q);
  const [limit, setLimit] = useState(PAGE);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 250);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => setLimit(PAGE), [filter, sort, decade, debouncedQ]);

  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };

  const { data, error, isLoading, isFetching } = useQuery({
    queryKey: ["collection", playerId, filter, sort, decade, debouncedQ, limit],
    queryFn: () => api.collection(playerId!, { filter, sort, decade, q: debouncedQ, limit }),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="rise">
      <PageTitle
        eyebrow="Collection"
        aside={data && <p className="text-sm text-paper-3 tabular">{plural(data.total, "film")}{decade && ` from the ${decade}s`}</p>}
      >
        Your films
      </PageTitle>

      <div className="flex flex-col sm:flex-row gap-3 mb-4">
        <input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search titles"
          aria-label="Search titles"
          className="flex-1 bg-ink-2 border border-line rounded-sm px-3 py-2 text-sm placeholder:text-paper-3 focus:border-brass outline-none"
        />
        <select
          value={sort}
          onChange={(e) => update("sort", e.target.value)}
          aria-label="Sort"
          className="bg-ink-2 border border-line rounded-sm px-3 py-2 text-sm text-paper"
        >
          {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-2 mb-8 text-sm">
        {FILTERS.map(([v, l]) => (
          <button
            key={v}
            onClick={() => update("filter", v)}
            className={`border-b pb-0.5 ${filter === v ? "border-brass text-paper" : "border-transparent text-paper-3 hover:text-paper-2"}`}
          >
            {l}
          </button>
        ))}
        {decade && (
          <button onClick={() => update("decade", "")} className="text-brass">
            {decade}s ✕
          </button>
        )}
      </div>

      {isLoading && <Loading />}
      <ErrorNote error={error} />
      {data && data.items.length === 0 && <p className="text-paper-3">No films match.</p>}
      {data && (
        <ul className={`grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 gap-x-3 gap-y-6 sm:gap-x-4 transition-opacity ${isFetching ? "opacity-70" : ""}`}>
          {data.items.map((f) => (
            <li key={f.id}>
              <Link to={`/films/${f.id}`} className="group block">
                <Poster path={f.poster_path} title={f.title} size="w185" className="group-hover:ring-brass/60 transition" />
                <p className="mt-2 text-sm leading-tight text-paper line-clamp-2 group-hover:text-brass-2">{f.title}</p>
                <p className="text-xs text-paper-3 flex gap-2 items-center mt-0.5">
                  <span className="tabular">{f.year ?? "—"}</span>
                  {f.rating != null && <span className="text-brass">{stars(f.rating)}</span>}
                  {f.liked && <span className="text-bad" aria-label="liked">♥</span>}
                  {f.is_reviewed && <span aria-label="reviewed" title="Reviewed">✎</span>}
                  {(f.match_status === "unmatched" || f.match_status === "ambiguous") && <span className="text-warn" title="Not matched">?</span>}
                </p>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {data && data.items.length < data.total && (
        <div className="text-center mt-10">
          <button onClick={() => setLimit((l) => l + PAGE)} className="text-sm text-brass hover:text-brass-2">
            Show more ({data.total - data.items.length} left)
          </button>
        </div>
      )}
    </div>
  );
}

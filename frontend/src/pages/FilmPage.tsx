import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import FilmMetadata from "../components/FilmMetadata";
import MatchPicker from "../components/MatchPicker";
import Poster from "../components/Poster";
import { ErrorNote, Loading, StatusPill } from "../components/ui";
import { api, posterUrl } from "../lib/api";
import { formatDate, stars } from "../lib/format";
import { usePlayer } from "../lib/player";

const SOURCE_LABEL: Record<string, string> = { letterboxd: "Letterboxd", tmdb: "TMDB", tmdb_tv: "TMDB", imdb: "IMDb", wikidata: "Wikidata" };

export default function FilmPage() {
  const { filmId } = useParams();
  const { playerId } = usePlayer();
  const [fixing, setFixing] = useState(false);
  const { data: f, error, isLoading } = useQuery({
    queryKey: ["film", Number(filmId), playerId],
    queryFn: () => api.film(Number(filmId), playerId ?? undefined),
  });
  if (isLoading) return <Loading />;
  if (error || !f) return <ErrorNote error={error} />;

  const matched = f.match_status === "matched" || f.match_status === "manual";
  const backdrop = posterUrl(f.backdrop_path, "w780");
  const mine = f.mine;
  const others = f.watched_by.filter((u) => u.id !== playerId);

  return (
    <article className="rise">
      {backdrop && (
        <div className="relative -mx-4 sm:-mx-6 -mt-8 mb-8 h-48 sm:h-72 overflow-hidden">
          <img src={backdrop} alt="" className="size-full object-cover opacity-40" />
          <div className="absolute inset-0 bg-gradient-to-t from-ink via-ink/60 to-transparent" />
        </div>
      )}
      <div className={`grid sm:grid-cols-[14rem_1fr] gap-8 ${backdrop ? "-mt-32 sm:-mt-44 relative" : ""}`}>
        <Poster path={f.poster_path} title={f.title} size="w500" className="w-40 sm:w-full shadow-2xl shadow-black/60" />
        <div className="min-w-0">
          <Link to="/films" className="text-xs text-paper-3 hover:text-paper">← Your films</Link>
          <h1 className="font-display text-4xl sm:text-5xl font-light leading-tight mt-2">
            {f.title} <span className="text-paper-3 tabular text-3xl">{f.year}</span>
          </h1>
          {f.original_title && f.original_title !== f.title && (
            <p className="font-display italic text-xl text-paper-2 mt-1">{f.original_title}</p>
          )}
          {f.media_type === "tv" && <p className="eyebrow mt-3">TV series on TMDB</p>}
          {f.overview && <p className="mt-6 text-paper-2 max-w-2xl leading-relaxed">{f.overview}</p>}

          {mine?.collection && (
            <section className="mt-8 flex flex-wrap gap-x-10 gap-y-4">
              <div>
                <p className="eyebrow">Your rating</p>
                <p className="text-brass text-xl mt-1">{stars(mine.collection.rating) || <span className="text-paper-3 text-sm">Not rated</span>}</p>
              </div>
              <div>
                <p className="eyebrow">Times logged</p>
                <p className="text-xl mt-1 tabular">{mine.diary.length || "—"}</p>
              </div>
              {mine.collection.liked && (
                <div>
                  <p className="eyebrow">Liked</p>
                  <p className="text-xl mt-1 text-bad">♥</p>
                </div>
              )}
              {others.length > 0 && (
                <div>
                  <p className="eyebrow">Also watched by</p>
                  <p className="mt-1 text-sm">{others.map((o) => o.display_name).join(", ")}</p>
                </div>
              )}
            </section>
          )}

          {mine && mine.diary.length > 0 && (
            <section className="mt-10">
              <h2 className="eyebrow mb-3">Your diary</h2>
              <ul className="divide-y divide-line border-y border-line max-w-xl">
                {mine.diary.map((d, i) => (
                  <li key={i} className="flex items-center gap-4 py-2 text-sm">
                    <span className="tabular text-paper-2 w-28">{formatDate(d.watched_on)}</span>
                    <span className="text-brass w-20">{stars(d.rating)}</span>
                    {d.rewatch && <span className="text-paper-3 text-xs">rewatch</span>}
                    {d.tags && d.tags.length > 0 && <span className="text-paper-3 text-xs truncate">{d.tags.join(", ")}</span>}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {mine && mine.reviews.length > 0 && (
            <section className="mt-10 max-w-2xl">
              <h2 className="eyebrow mb-3">Your review{mine.reviews.length > 1 ? "s" : ""}</h2>
              {mine.reviews.map((r, i) => (
                <blockquote key={i} className="border-l-2 border-brass/60 pl-4 mb-6">
                  <p className="whitespace-pre-line text-paper leading-relaxed font-display text-lg font-light">{r.review_text}</p>
                  <footer className="text-xs text-paper-3 mt-2">{formatDate(r.published_on)} {r.rating ? `· ${stars(r.rating)}` : ""}</footer>
                </blockquote>
              ))}
            </section>
          )}

          <FilmMetadata filmId={f.id} matched={matched} />

          <section className="mt-12 pt-6 border-t border-line text-sm">
            <div className="flex flex-wrap items-center gap-3">
              <StatusPill status={f.match_status} />
              {f.external_ids.map((e) =>
                e.url ? (
                  <a key={e.source + e.external_id} href={e.url} target="_blank" rel="noreferrer" className="text-paper-3 hover:text-paper underline-offset-2 hover:underline">
                    {SOURCE_LABEL[e.source] ?? e.source}
                  </a>
                ) : null,
              )}
              <button onClick={() => setFixing((v) => !v)} className="ml-auto text-xs text-paper-3 hover:text-brass">
                {fixing ? "Close" : matched ? "Wrong film?" : "Find the right film"}
              </button>
            </div>
            {!matched && f.match_note && <p className="text-xs text-paper-3 mt-2">{f.match_note}</p>}
            <p className="text-xs text-paper-3 mt-2">
              Imported as “{f.letterboxd_title}”{f.letterboxd_year ? ` (${f.letterboxd_year})` : ""}
              {f.match_confidence != null && matched ? ` · match confidence ${(f.match_confidence * 100).toFixed(0)}%` : ""}
            </p>
            {(fixing || (!matched && f.match_status !== "pending" && f.match_status !== "ignored")) && (
              <div className="mt-6 max-w-2xl border border-line rounded-sm p-4 bg-ink-2">
                <MatchPicker film={f} onDone={() => setFixing(false)} />
              </div>
            )}
          </section>
        </div>
      </div>
    </article>
  );
}

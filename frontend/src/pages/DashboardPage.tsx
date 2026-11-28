import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import Poster from "../components/Poster";
import TopPeople from "../components/TopPeople";
import { ErrorNote, Loading, Stat } from "../components/ui";
import { api } from "../lib/api";
import { formatDate, stars } from "../lib/format";
import { usePlayer } from "../lib/player";

export default function DashboardPage() {
  const { playerId } = usePlayer();
  const { data: p, error, isLoading } = useQuery({
    queryKey: ["profile", playerId],
    queryFn: () => api.profile(playerId!),
  });
  if (isLoading) return <Loading />;
  if (error || !p) return <ErrorNote error={error} />;

  if (p.stats.watched === 0) {
    return (
      <section className="max-w-2xl rise">
        <p className="eyebrow mb-3">Welcome, {p.display_name}</p>
        <h1 className="font-display text-4xl sm:text-5xl font-light leading-tight">
          How well do you <em className="text-brass">really</em> know the films you've watched?
        </h1>
        <p className="mt-6 text-paper-2 max-w-lg">
          Hosaps builds quizzes from your own viewing history. Start by importing your Letterboxd export.
        </p>
        <Link to="/import" className="inline-block mt-8 bg-brass text-ink px-5 py-2.5 rounded-sm font-medium hover:bg-brass-2">
          Import from Letterboxd
        </Link>
      </section>
    );
  }

  const maxDecade = Math.max(...p.by_decade.map((d) => d.films), 1);
  const s = p.stats;
  return (
    <div className="space-y-12 rise">
      <section>
        <p className="eyebrow mb-2">
          {p.letterboxd?.username ? `@${p.letterboxd.username} on Letterboxd` : "Your film life"}
        </p>
        <h1 className="font-display text-4xl font-light">{p.display_name}'s cinema</h1>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-6 mt-8">
          <Stat label="Films watched" value={s.watched.toLocaleString()} hint={`${s.diary_entries ?? 0} diary entries`} />
          <Stat label="Rated" value={s.rated.toLocaleString()} hint={s.average_rating ? `average ${Number(s.average_rating).toFixed(1)}★` : undefined} />
          <Stat label="Reviewed" value={s.reviewed} hint={`${s.rewatched} rewatched`} />
          <Stat label="Quiz-ready" value={s.matched.toLocaleString()} hint="films matched to TMDB" />
        </div>
      </section>

      {p.recent_diary.length > 0 && (
        <section>
          <div className="flex items-baseline justify-between mb-4">
            <h2 className="font-display text-2xl font-light">Recently watched</h2>
            <Link to="/films" className="text-sm text-brass hover:text-brass-2">All films →</Link>
          </div>
          <div className="grid grid-cols-3 sm:grid-cols-6 gap-3 sm:gap-4">
            {p.recent_diary.slice(0, 6).map((d, i) => (
              <Link key={`${d.film_id}-${i}`} to={`/films/${d.film_id}`} className="group">
                <Poster path={d.poster_path} title={d.title} size="w185" className="group-hover:ring-brass/60 transition" />
                <p className="mt-2 text-xs text-paper-3 tabular">{formatDate(d.watched_on)}</p>
                <p className="text-xs text-brass">{stars(d.rating)}{d.rewatch ? <span className="text-paper-3"> ↻</span> : null}</p>
              </Link>
            ))}
          </div>
        </section>
      )}

      <TopPeople />

      {p.by_decade.length > 0 && (
        <section className="max-w-2xl">
          <h2 className="font-display text-2xl font-light mb-4">Your decades</h2>
          <ul className="space-y-2">
            {p.by_decade.map((d) => (
              <li key={d.decade} className="grid grid-cols-[4rem_1fr_3rem] items-center gap-3 text-sm">
                <Link to={`/films?decade=${d.decade}`} className="text-paper-2 hover:text-paper tabular">{d.decade}s</Link>
                <div className="h-2 bg-ink-3 rounded-sm overflow-hidden">
                  <div className="h-full bg-brass/80" style={{ width: `${(d.films / maxDecade) * 100}%` }} />
                </div>
                <span className="text-paper-3 tabular text-right">{d.films}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="border border-line rounded-sm p-6 bg-ink-2 max-w-2xl">
        <p className="eyebrow mb-2">The quiz</p>
        <h2 className="font-display text-2xl font-light">How well do you know them?</h2>
        <p className="text-paper-2 text-sm mt-2">
          Questions about the cast, crew, awards, places and images of the films you've watched, tuned to how well you know each one.
        </p>
        <Link to="/play" className="inline-block mt-5 bg-brass text-ink px-5 py-2.5 rounded-sm font-medium hover:bg-brass-2">
          Start a quiz
        </Link>
      </section>
    </div>
  );
}

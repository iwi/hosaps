import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, NavLink, useParams } from "react-router";
import { Button, ErrorNote, Loading, PageTitle, Stat } from "../components/ui";
import { api, posterUrl, profileUrl, type HistoryItem, type PersonStat, type PlayerStats } from "../lib/api";
import { usePlayer } from "../lib/player";
import { Reveal, seconds } from "./GameResultsPage";
import { MODE_LABEL } from "../lib/rooms";

const pct = (n: number | null | undefined) => (n == null ? "–" : `${Math.round(n * 100)}%`);
const date = (s: string) => new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

/** Accuracy as a single-hue bar per row, with the value printed beside it. */
function AccuracyBars({ rows }: { rows: { key: string; label: string; answered: number; accuracy: number }[] }) {
  return (
    <ul className="space-y-2">
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-[8rem_1fr_3rem] sm:grid-cols-[10rem_1fr_3rem] items-center gap-3 text-sm"
            title={`${r.label}: ${pct(r.accuracy)} right over ${r.answered} answer${r.answered === 1 ? "" : "s"}`}>
          <span className="text-paper-2 truncate">{r.label} <span className="text-paper-3 text-xs tabular">{r.answered}</span></span>
          <span className="h-2 bg-ink-3 rounded-full overflow-hidden">
            <span className="block h-full bg-brass rounded-full" style={{ width: `${Math.max(2, r.accuracy * 100)}%` }} />
          </span>
          <span className="tabular text-right text-paper-2">{pct(r.accuracy)}</span>
        </li>
      ))}
    </ul>
  );
}

/** Score per game over time: one line, a point per game, details on hover. */
function ScoreLine({ games }: { games: PlayerStats["over_time"] }) {
  const [hover, setHover] = useState<number | null>(null);
  if (games.length < 2) return <p className="text-sm text-paper-3">Play a couple of games to see a trend.</p>;
  const W = 600, H = 160, P = 24;
  // Points from answers as a share of what was available: bonuses and steals are left out, so
  // the line stays between 0% and 100% (they're listed in the hover details instead).
  const share = games.map((g) => (g.max_points ? Math.min(1, Math.max(0, g.answer_points / g.max_points)) : 0));
  const max = 1;
  const x = (i: number) => P + (i * (W - 2 * P)) / (games.length - 1);
  const y = (v: number) => H - P - (v / max) * (H - 2 * P);
  const path = share.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const h = hover !== null ? games[hover] : null;
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img"
           aria-label="Points from answers as a share of those available, per game">
        {[0, 0.5, 1].map((t) => (
          <g key={t}>
            <line x1={P} x2={W - P} y1={y(t)} y2={y(t)} className="stroke-line" strokeWidth={1} />
            <text x={2} y={y(t) + 4} className="fill-paper-3 text-[10px]">{pct(t)}</text>
          </g>
        ))}
        <path d={path} fill="none" className="stroke-brass" strokeWidth={2} strokeLinejoin="round" />
        {share.map((v, i) => (
          <g key={games[i].id} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <circle cx={x(i)} cy={y(v)} r={12} fill="transparent" />
            <circle cx={x(i)} cy={y(v)} r={hover === i ? 5 : 4} className="fill-brass stroke-ink" strokeWidth={2} />
          </g>
        ))}
      </svg>
      <figcaption className="text-xs text-paper-3 h-4">
        {h ? `${date(h.finished_at)} · ${pct(h.answer_points / h.max_points)} of the points available · ${h.score.toLocaleString()} points with bonuses · ${pct(h.accuracy)} right`
           : "Points from your answers as a share of those available (bonuses not included). Hover a point for details."}
      </figcaption>
    </figure>
  );
}

function People({ title, people, accuracy }: { title: string; people: PersonStat[]; accuracy?: boolean }) {
  return (
    <section>
      <h2 className="eyebrow mb-3">{title}</h2>
      {people.length === 0 ? <p className="text-sm text-paper-3">Not enough answers yet.</p> : (
        <ul className="space-y-2">
          {people.map((p) => (
            <li key={p.id} className="flex items-center gap-3 text-sm">
              <span className="size-8 rounded-full overflow-hidden bg-ink-3 shrink-0">
                {p.profile_path && <img src={profileUrl(p.profile_path, "w45")!} alt="" className="size-full object-cover" />}
              </span>
              <Link to={`/people/${p.id}`} className="flex-1 truncate hover:text-brass">{p.name}</Link>
              <span className="tabular text-paper-3 text-xs">
                {p.correct}/{p.answered}{accuracy && p.accuracy != null ? ` · ${pct(p.accuracy)}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Overview() {
  const { playerId } = usePlayer();
  const { data: s, error } = useQuery({ queryKey: ["stats", playerId], queryFn: () => api.stats(playerId!) });
  if (error) return <ErrorNote error={error} />;
  if (!s) return <Loading />;
  if (s.answered === 0) {
    return <p className="text-paper-2">No answers yet. <Link to="/play" className="text-brass">Play a game →</Link></p>;
  }
  return (
    <div className="space-y-12">
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-6">
        <Stat label="Games" value={s.games.played} hint={s.games.best_score != null ? `best ${s.games.best_score.toLocaleString()} points` : "none finished yet"} />
        <Stat label="Answers" value={s.answered.toLocaleString()} hint={`${s.correct.toLocaleString()} right · ${s.films_asked_about} films`} />
        <Stat label="Accuracy" value={pct(s.accuracy)} hint="partly right counts partly" />
        <Stat label="Average time" value={seconds(s.avg_response_ms)} hint={s.median_response_ms != null ? `median ${seconds(s.median_response_ms)}` : "timed in games"} />
      </div>

      {(s.best_category || s.weakest_category) && (
        <p className="text-paper-2">
          {s.best_category && <>Strongest: <span className="text-paper">{s.best_category.label}</span> ({pct(s.best_category.accuracy)}). </>}
          {s.weakest_category && s.weakest_category.category !== s.best_category?.category && (
            <>Weakest: <span className="text-paper">{s.weakest_category.label}</span> ({pct(s.weakest_category.accuracy)}).</>
          )}
        </p>
      )}

      <section>
        <h2 className="eyebrow mb-3">Score over time</h2>
        <ScoreLine games={s.over_time} />
      </section>

      <div className="grid sm:grid-cols-2 gap-10">
        <section>
          <h2 className="eyebrow mb-3">Accuracy by category</h2>
          <AccuracyBars rows={s.by_category.map((c) => ({ key: c.category, label: c.label, answered: c.answered, accuracy: c.accuracy }))} />
        </section>
        <div className="space-y-10">
          <section>
            <h2 className="eyebrow mb-3">By difficulty</h2>
            <AccuracyBars rows={s.by_difficulty.map((d) => ({ key: d.difficulty, label: d.difficulty[0].toUpperCase() + d.difficulty.slice(1), answered: d.answered, accuracy: d.accuracy }))} />
          </section>
          <section>
            <h2 className="eyebrow mb-3">By decade of release</h2>
            <AccuracyBars rows={s.by_decade.map((d) => ({ key: String(d.decade), label: `${d.decade}s`, answered: d.answered, accuracy: d.accuracy }))} />
          </section>
        </div>
      </div>

      <div className="grid sm:grid-cols-3 gap-10">
        <People title="Actors you recognise" people={s.people.actors} />
        <People title="Directors you know best" people={s.people.directors} accuracy />
        <section>
          <h2 className="eyebrow mb-3">Films you miss most</h2>
          {s.missed_films.length === 0 ? <p className="text-sm text-paper-3">Nothing missed yet.</p> : (
            <ul className="space-y-2">
              {s.missed_films.map((f) => (
                <li key={f.id} className="flex items-center gap-3 text-sm">
                  <span className="w-6 aspect-[2/3] rounded-sm overflow-hidden bg-ink-3 shrink-0">
                    {f.poster_path && <img src={posterUrl(f.poster_path, "w185")!} alt="" className="size-full object-cover" />}
                  </span>
                  <Link to={`/films/${f.id}`} className="flex-1 truncate hover:text-brass">{f.title}{f.year ? ` (${f.year})` : ""}</Link>
                  <span className="tabular text-paper-3 text-xs">{f.wrong} of {f.answered} wrong</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

function Games() {
  const { playerId } = usePlayer();
  const { data, error } = useQuery({ queryKey: ["games", playerId], queryFn: () => api.games(playerId!, 200) });
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  if (data.length === 0) return <p className="text-paper-2">No finished games yet. <Link to="/play" className="text-brass">Play one →</Link></p>;
  const best = Math.max(...data.map((g) => g.score));
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="text-left text-xs text-paper-3 border-b border-line">
          <th className="py-2 font-normal">Date</th><th className="py-2 font-normal">Questions</th>
          <th className="py-2 font-normal hidden sm:table-cell">Settings</th>
          <th className="py-2 font-normal text-right">Right</th><th className="py-2 font-normal text-right">Points</th>
        </tr>
      </thead>
      <tbody>
        {data.map((g) => (
          <tr key={g.id} className="border-b border-line/60 hover:bg-ink-2">
            <td className="py-2"><Link to={`/games/${g.id}`} className="hover:text-brass">{date(g.finished_at ?? g.started_at)}</Link></td>
            <td className="py-2 tabular">{g.question_count}</td>
            <td className="py-2 text-paper-3 text-xs hidden sm:table-cell">
              {[g.mode !== "solo" ? MODE_LABEL[g.mode] : null, g.config.difficulty ?? "mixed", g.config.categories?.length ? `${g.config.categories.length} categor${g.config.categories.length > 1 ? "ies" : "y"}` : "all categories",
                g.config.films && Object.values(g.config.films).some((v) => (Array.isArray(v) ? v.length : v)) ? "chosen films" : null,
              ].filter(Boolean).join(" · ")}
            </td>
            <td className="py-2 tabular text-right">{g.correct}/{g.question_count}</td>
            <td className={`py-2 tabular text-right ${g.score === best ? "text-brass" : ""}`}>{g.score.toLocaleString()}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function HistoryRow({ item }: { item: HistoryItem }) {
  const { playerId } = usePlayer();
  const [open, setOpen] = useState(false);
  const detail = useQuery({
    queryKey: ["history-item", item.attempt_id], queryFn: () => api.historyItem(playerId!, item.attempt_id), enabled: open,
  });
  return (
    <li className="py-3">
      <button onClick={() => setOpen((v) => !v)} aria-expanded={open} className="w-full text-left flex gap-4 items-start group text-sm">
        <span className={`mt-0.5 w-4 ${item.is_correct ? "text-ok" : item.credit ? "text-warn" : "text-bad"}`}>
          {item.is_correct ? "✓" : item.credit ? "½" : "✗"}
        </span>
        <span className="flex-1 min-w-0">
          <span className="text-paper group-hover:text-brass">{item.prompt}</span>
          <span className="block text-xs text-paper-3 mt-0.5">
            {item.correct_text} · {item.category_label} · {item.difficulty} · {date(item.answered_at)}
            {item.game_id ? "" : " · practice"}
          </span>
        </span>
        <span className="tabular text-brass">{item.points}</span>
      </button>
      {open && (detail.data ? <Reveal q={{ ...detail.data, answered: true }} /> : <div className="mt-2"><Loading /></div>)}
    </li>
  );
}

function History() {
  const { playerId } = usePlayer();
  const config = useQuery({ queryKey: ["quiz-config"], queryFn: api.quizConfig });
  const [result, setResult] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(0);
  const { data, error } = useQuery({
    queryKey: ["history", playerId, result, category, page],
    queryFn: () => api.history(playerId!, { result, category, limit: 50, offset: page * 50 }),
  });
  return (
    <div>
      <div className="flex flex-wrap gap-3 mb-4">
        <select value={result} onChange={(e) => { setResult(e.target.value); setPage(0); }} aria-label="Result"
                className="bg-ink border border-line rounded-sm px-2 py-1.5 text-sm">
          <option value="">Right and wrong</option><option value="correct">Right</option><option value="wrong">Wrong</option>
        </select>
        <select value={category} onChange={(e) => { setCategory(e.target.value); setPage(0); }} aria-label="Category"
                className="bg-ink border border-line rounded-sm px-2 py-1.5 text-sm">
          <option value="">Any category</option>
          {config.data?.categories.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
      </div>
      <ErrorNote error={error} />
      {!data ? <Loading /> : (
        <>
          <p className="text-xs text-paper-3 mb-2">{data.total.toLocaleString()} answers · select one to see the answer and sources</p>
          <ul className="divide-y divide-line border-y border-line">
            {data.items.map((it) => <HistoryRow key={it.attempt_id} item={it} />)}
          </ul>
          <div className="flex justify-between mt-4 text-sm">
            <button disabled={page === 0} onClick={() => setPage(page - 1)} className="text-paper-3 hover:text-paper disabled:opacity-30">← Newer</button>
            <button disabled={(page + 1) * 50 >= data.total} onClick={() => setPage(page + 1)} className="text-paper-3 hover:text-paper disabled:opacity-30">Older →</button>
          </div>
        </>
      )}
    </div>
  );
}

const TABS = [
  { to: "/stats", label: "Overview", end: true },
  { to: "/stats/games", label: "Games" },
  { to: "/stats/history", label: "Question history" },
];

export default function StatsPage() {
  const { tab } = useParams();
  return (
    <div className="rise">
      <PageTitle eyebrow="Your record" aside={<Link to="/play"><Button>New game</Button></Link>}>Statistics</PageTitle>
      <nav className="flex gap-6 border-b border-line mb-8 text-sm">
        {TABS.map((t) => (
          <NavLink key={t.to} to={t.to} end={t.end}
                   className={({ isActive }) => `pb-2 -mb-px border-b-2 ${isActive ? "border-brass text-paper" : "border-transparent text-paper-3 hover:text-paper"}`}>
            {t.label}
          </NavLink>
        ))}
      </nav>
      {tab === "games" ? <Games /> : tab === "history" ? <History /> : <Overview />}
    </div>
  );
}

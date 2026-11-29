import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import QuestionCard from "../components/QuestionCard";
import { Button, ErrorNote, Loading, PageTitle } from "../components/ui";
import {
  api, type Difficulty, type FilmCard, type FilmFilter, type Game, type GameAnswerResult, type GameSetup,
} from "../lib/api";
import { usePlayer } from "../lib/player";

const COUNTS = [10, 20, 30];
const LEVELS: (Difficulty | "mixed")[] = ["mixed", "easy", "medium", "hard", "expert"];
const STARS = [0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5];
const stars = (n: number) => "★".repeat(Math.floor(n)) + (n % 1 ? "½" : "");

export function Chip({ on, children, onClick, disabled }: { on: boolean; children: React.ReactNode; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} aria-pressed={on}
            className={`rounded-full border px-3 py-1.5 text-sm transition-colors disabled:opacity-30 ${
              on ? "border-brass bg-brass/10 text-paper" : "border-line text-paper-2 hover:border-paper-3"}`}>
      {children}
    </button>
  );
}

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

// --- film filters ---------------------------------------------------------------------

function FilmPicker({ picked, onChange }: { picked: FilmCard[]; onChange: (films: FilmCard[]) => void }) {
  const { playerId } = usePlayer();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const { data } = useQuery({
    queryKey: ["film-pick", playerId, dq],
    queryFn: () => api.collection(playerId!, { q: dq, filter: "matched", limit: 8 }),
    enabled: dq.trim().length >= 2,
  });
  const ids = new Set(picked.map((f) => f.id));
  return (
    <div className="space-y-2">
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search your films to add them"
             aria-label="Search your films" className="w-full max-w-sm bg-ink border border-line rounded-sm px-3 py-1.5 text-sm focus:border-brass outline-none" />
      {dq.trim().length >= 2 && data && (
        <ul className="flex flex-wrap gap-2">
          {data.items.filter((f) => !ids.has(f.id)).map((f) => (
            <li key={f.id}>
              <button type="button" onClick={() => { onChange([...picked, f]); setQ(""); }}
                      className="rounded-full border border-dashed border-line px-3 py-1 text-xs text-paper-2 hover:border-brass">
                + {f.title}{f.year ? ` (${f.year})` : ""}
              </button>
            </li>
          ))}
          {data.items.length === 0 && <li className="text-xs text-paper-3">No matching films.</li>}
        </ul>
      )}
      {picked.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {picked.map((f) => (
            <li key={f.id}>
              <button type="button" onClick={() => onChange(picked.filter((x) => x.id !== f.id))}
                      className="rounded-full border border-brass bg-brass/10 px-3 py-1 text-xs text-paper" aria-label={`Remove ${f.title}`}>
                {f.title}{f.year ? ` (${f.year})` : ""} ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FilmFilters({ value, onChange, picked, onPick }: {
  value: FilmFilter; onChange: (f: FilmFilter) => void; picked: FilmCard[]; onPick: (f: FilmCard[]) => void;
}) {
  const { playerId } = usePlayer();
  const { data: opts } = useQuery({ queryKey: ["game-options", playerId], queryFn: () => api.gameOptions(playerId!) });
  const [allGenres, setAllGenres] = useState(false);
  if (!opts) return <Loading />;
  const genres = value.genres ?? [];
  const toggleGenre = (g: string) =>
    onChange({ ...value, genres: genres.includes(g) ? genres.filter((x) => x !== g) : [...genres, g] });
  const yearInput = (key: "year_from" | "year_to", label: string) => (
    <input type="number" inputMode="numeric" aria-label={label} placeholder={String(key === "year_from" ? opts.year_min ?? "" : opts.year_max ?? "")}
           min={opts.year_min ?? undefined} max={opts.year_max ?? undefined} value={value[key] ?? ""}
           onChange={(e) => onChange({ ...value, [key]: e.target.value ? Number(e.target.value) : null })}
           className="w-24 bg-ink border border-line rounded-sm px-2 py-1.5 text-sm tabular focus:border-brass outline-none" />
  );
  const ratingSelect = (key: "rating_min" | "rating_max", label: string) => (
    <select aria-label={label} value={value[key] ?? ""} className="bg-ink border border-line rounded-sm px-2 py-1.5 text-sm"
            onChange={(e) => onChange({ ...value, [key]: e.target.value ? Number(e.target.value) : null })}>
      <option value="">Any</option>
      {STARS.map((s) => <option key={s} value={s}>{stars(s)}</option>)}
    </select>
  );
  const shownGenres = allGenres ? opts.genres : opts.genres.slice(0, 10);
  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-paper-3 w-28">Released</span>
        {yearInput("year_from", "Released from")}<span className="text-paper-3">to</span>{yearInput("year_to", "Released until")}
      </div>
      <div className="flex flex-wrap items-start gap-3">
        <span className="text-paper-3 w-28 pt-1.5">Genres</span>
        <div className="flex-1 flex flex-wrap gap-2">
          {shownGenres.map((g) => (
            <Chip key={g.name} on={genres.includes(g.name)} onClick={() => toggleGenre(g.name)}>
              {g.name} <span className="text-paper-3 tabular text-xs">{g.films}</span>
            </Chip>
          ))}
          {opts.genres.length > 10 && (
            <button type="button" onClick={() => setAllGenres((v) => !v)} className="text-xs text-paper-3 hover:text-brass">
              {allGenres ? "Fewer" : `All ${opts.genres.length}`}
            </button>
          )}
        </div>
      </div>
      {opts.rated_films > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-paper-3 w-28">Your rating</span>
          {ratingSelect("rating_min", "Lowest rating")}<span className="text-paper-3">to</span>{ratingSelect("rating_max", "Highest rating")}
          <label className="flex items-center gap-2 text-paper-2 ml-2">
            <input type="checkbox" checked={!!value.liked_only} onChange={(e) => onChange({ ...value, liked_only: e.target.checked })}
                   className="accent-brass" />
            Liked only
          </label>
        </div>
      )}
      <div className="flex flex-wrap items-start gap-3">
        <span className="text-paper-3 w-28 pt-1.5">Only these films</span>
        <div className="flex-1"><FilmPicker picked={picked} onChange={onPick} /></div>
      </div>
    </div>
  );
}

// --- setup ----------------------------------------------------------------------------

function ResumeBanner({ game }: { game: Game }) {
  const { playerId } = usePlayer();
  const qc = useQueryClient();
  const abandon = useMutation({
    mutationFn: () => api.abandonGame(game.id, playerId!),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["active-game"] }),
  });
  return (
    <div className="mb-10 border border-brass/40 bg-brass/5 rounded-sm p-4 flex flex-wrap items-center gap-4">
      <p className="text-sm text-paper-2 flex-1 min-w-48">
        You have a game in progress: question {game.position + 1} of {game.questions.length},{" "}
        <span className="tabular text-brass">{game.score.toLocaleString()}</span> points so far.
      </p>
      <Link to={`/play/${game.id}`}><Button>Resume</Button></Link>
      <Button variant="ghost" onClick={() => abandon.mutate()} disabled={abandon.isPending}>Abandon</Button>
    </div>
  );
}

function Setup() {
  const { playerId } = usePlayer();
  const navigate = useNavigate();
  const config = useQuery({ queryKey: ["quiz-config"], queryFn: api.quizConfig });
  const stats = useQuery({ queryKey: ["bank-stats", playerId], queryFn: () => api.bankStats(playerId!) });
  const active = useQuery({ queryKey: ["active-game", playerId], queryFn: () => api.activeGame(playerId!) });
  const [cats, setCats] = useState<Set<string>>(new Set());
  const [level, setLevel] = useState<Difficulty | "mixed">("mixed");
  const [perCategory, setPerCategory] = useState<Record<string, Difficulty>>({});
  const [advanced, setAdvanced] = useState(false);
  const [count, setCount] = useState(10);
  const [custom, setCustom] = useState(false);
  const [bonuses, setBonuses] = useState(true);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [films, setFilms] = useState<FilmFilter>({});
  const [picked, setPicked] = useState<FilmCard[]>([]);

  const setup: GameSetup = {
    categories: cats.size ? [...cats] : undefined,
    difficulty: level === "mixed" ? null : level,
    category_difficulty: advanced ? perCategory : undefined,
    films: filtersOpen ? { ...films, film_ids: picked.map((f) => f.id) } : {},
  };
  const debouncedSetup = useDebounced(setup, 350);
  const preview = useQuery({
    queryKey: ["game-preview", playerId, JSON.stringify(debouncedSetup)],
    queryFn: () => api.previewGame(playerId!, debouncedSetup),
    placeholderData: (prev) => prev,
  });
  const start = useMutation({
    mutationFn: () => api.startGame(playerId!, { ...setup, count, bonuses }),
    onSuccess: (game) => navigate(`/play/${game.id}`),
  });

  if (config.isLoading || stats.isLoading) return <Loading />;
  const playable = stats.data?.playable_for_user;
  if (!playable || playable.total === 0) {
    return (
      <div className="max-w-xl">
        <PageTitle eyebrow="Play">No questions yet</PageTitle>
        <p className="text-paper-2">
          {stats.data?.generator.running
            ? "Hosaps is writing questions about your films right now. This takes about a minute."
            : "Questions are written from your films' details. Import your Letterboxd export and let matching and fetching finish first."}
        </p>
        {!stats.data?.generator.running && <Link to="/import" className="text-brass hover:text-brass-2 text-sm mt-4 inline-block">Import films →</Link>}
      </div>
    );
  }
  const counts = (id: string) => Object.values(playable.by_category[id] ?? {}).reduce((a, b) => a + b, 0);
  const toggle = (id: string) => setCats((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const shown = (config.data?.categories ?? []).filter((c) => counts(c.id) > 0);
  const scoring = config.data?.scoring;
  const p = preview.data;

  return (
    <div className="max-w-3xl rise">
      <PageTitle eyebrow={`${playable.total.toLocaleString()} questions about your films`}
                 aside={<Link to="/stats" className="text-sm text-paper-3 hover:text-brass">Your stats →</Link>}>
        New game
      </PageTitle>
      {active.data && <ResumeBanner game={active.data} />}

      <section className="space-y-3">
        <h2 className="eyebrow">Categories <span className="normal-case tracking-normal text-paper-3">· none selected means all</span></h2>
        <div className="flex flex-wrap gap-2">
          {shown.map((c) => (
            <Chip key={c.id} on={cats.has(c.id)} onClick={() => toggle(c.id)}>
              {c.label} <span className="text-paper-3 tabular text-xs">{counts(c.id).toLocaleString()}</span>
            </Chip>
          ))}
        </div>
      </section>

      <section className="space-y-3 mt-8">
        <h2 className="eyebrow">Difficulty</h2>
        <div className="flex flex-wrap gap-2">
          {LEVELS.map((l) => <Chip key={l} on={level === l} onClick={() => setLevel(l)}>{l[0].toUpperCase() + l.slice(1)}</Chip>)}
        </div>
        <p className="text-xs text-paper-3 max-w-xl">
          Difficulty adapts to you: questions about films you loved, rewatched or reviewed count as easier;
          films you last saw many years ago, harder.
        </p>
        <button type="button" onClick={() => setAdvanced((v) => !v)} className="text-xs text-paper-3 hover:text-brass">
          {advanced ? "Use one difficulty for everything" : "Set difficulty per category"}
        </button>
        {advanced && (
          <ul className="grid sm:grid-cols-2 gap-x-6 gap-y-2 text-sm">
            {(cats.size ? shown.filter((c) => cats.has(c.id)) : shown).map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3">
                <span className="text-paper-2">{c.label}</span>
                <select value={perCategory[c.id] ?? ""} aria-label={`Difficulty for ${c.label}`}
                        onChange={(e) => setPerCategory((prev) => {
                          const n = { ...prev };
                          if (e.target.value) n[c.id] = e.target.value as Difficulty; else delete n[c.id];
                          return n;
                        })}
                        className="bg-ink border border-line rounded-sm px-2 py-1 text-sm">
                  <option value="">{level === "mixed" ? "Mixed" : `Same (${level})`}</option>
                  {LEVELS.slice(1).map((l) => <option key={l} value={l}>{l}</option>)}
                </select>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="space-y-3 mt-8">
        <h2 className="eyebrow">Films</h2>
        <div className="flex flex-wrap gap-2">
          <Chip on={!filtersOpen} onClick={() => setFiltersOpen(false)}>All my films</Chip>
          <Chip on={filtersOpen} onClick={() => setFiltersOpen(true)}>Choose films</Chip>
        </div>
        {filtersOpen && <FilmFilters value={films} onChange={setFilms} picked={picked} onPick={setPicked} />}
      </section>

      <section className="space-y-3 mt-8">
        <h2 className="eyebrow">Questions</h2>
        <div className="flex flex-wrap items-center gap-2">
          {COUNTS.map((n) => <Chip key={n} on={!custom && count === n} onClick={() => { setCustom(false); setCount(n); }}>{n}</Chip>)}
          <Chip on={custom} onClick={() => setCustom(true)}>Custom</Chip>
          {custom && (
            <input type="number" min={1} max={50} value={count} aria-label="Number of questions"
                   onChange={(e) => setCount(Math.max(1, Math.min(50, Number(e.target.value) || 1)))}
                   className="w-20 bg-ink border border-line rounded-sm px-2 py-1.5 text-sm tabular focus:border-brass outline-none" />
          )}
        </div>
      </section>

      <section className="space-y-2 mt-8">
        <h2 className="eyebrow">Scoring</h2>
        <label className="flex items-center gap-2 text-sm text-paper-2">
          <input type="checkbox" checked={bonuses} onChange={(e) => setBonuses(e.target.checked)} className="accent-brass" />
          Bonuses for speed, streaks and answering without hints
        </label>
        {scoring && (
          <p className="text-xs text-paper-3 max-w-xl">
            Easy {scoring.base_points.easy}, medium {scoring.base_points.medium}, hard {scoring.base_points.hard},
            expert {scoring.base_points.expert} points. Each hint costs {scoring.hint_penalty * 100}%.
            {bonuses && ` Correct answers earn up to +${scoring.speed_bonus_max * 100}% for answering within ${scoring.speed_full_seconds} seconds
            (nothing after ${scoring.speed_zero_seconds}), +${scoring.streak_bonus_step * 100}% per correct answer in a row before it
            (up to +${scoring.streak_bonus_max * 100}%), and +${scoring.no_hint_bonus * 100}% without hints.`}
          </p>
        )}
      </section>

      <div className="mt-10">
        <ErrorNote error={start.error} />
        <div className="mt-3 flex flex-wrap items-center gap-4">
          <Button onClick={() => start.mutate()} disabled={start.isPending || p?.questions === 0}>
            {start.isPending ? "Choosing questions…" : "Start game"}
          </Button>
          {p && (
            <span className={`text-xs tabular ${p.questions === 0 ? "text-bad" : p.questions < count ? "text-warn" : "text-paper-3"}`}>
              {p.questions.toLocaleString()} question{p.questions === 1 ? "" : "s"} to choose from
              {p.films !== null && ` · ${p.films.toLocaleString()} film${p.films === 1 ? "" : "s"}`}
              {p.questions > 0 && p.questions < count && " · fewer than you asked for"}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

// --- a game in progress ---------------------------------------------------------------

function GameRun({ gameId }: { gameId: number }) {
  const { playerId } = usePlayer();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { data: game, error } = useQuery({ queryKey: ["game", gameId], queryFn: () => api.game(gameId), staleTime: Infinity });
  const [position, setPosition] = useState<number | null>(null);
  const [score, setScore] = useState(0);
  const [streak, setStreak] = useState(0);
  const [answered, setAnswered] = useState(0);
  useEffect(() => {
    if (game && position === null) {
      setPosition(game.position); setScore(game.score); setStreak(game.streak); setAnswered(game.position);
    }
  }, [game, position]);

  if (error) return <ErrorNote error={error} />;
  if (!game || position === null) return <Loading />;
  const total = game.questions.length;
  if (game.status !== "active" || position >= total) {
    return (
      <div className="max-w-xl">
        <p className="text-paper-2">This game is {game.status === "active" ? "over" : game.status}.</p>
        <div className="mt-4 flex gap-3">
          {game.status === "finished" && <Link to={`/games/${game.id}`}><Button>See results</Button></Link>}
          <Link to="/play"><Button variant="ghost">New game</Button></Link>
        </div>
      </div>
    );
  }
  const q = game.questions[position];
  const finish = () => {
    for (const k of ["active-game", "stats", "games", "game"]) qc.invalidateQueries({ queryKey: [k] });
    navigate(`/games/${game.id}`);
  };
  return (
    <div>
      <div className="mb-8 flex items-center gap-4 text-sm">
        <button onClick={() => { qc.invalidateQueries({ queryKey: ["active-game"] }); navigate("/play"); }}
                className="text-paper-3 hover:text-paper" title="Your progress is saved; resume it from Play">← Pause</button>
        <div className="flex-1 h-1 bg-ink-3 rounded overflow-hidden" role="progressbar" aria-valuenow={answered} aria-valuemax={total}>
          <div className="h-full bg-brass transition-all" style={{ width: `${(answered / total) * 100}%` }} />
        </div>
        {streak >= 2 && <span className="text-xs text-brass tabular">{streak} in a row</span>}
        <span className="tabular text-brass">{score.toLocaleString()}</span>
      </div>
      {position === 0 && answered === 0 && game.config.off_level > 0 && (
        <p className="mb-6 text-sm text-warn">
          {game.config.off_level === total ? "None" : `${game.config.off_level} of ${total}`} of these questions
          {game.config.off_level === total ? " are" : " aren't"} at the difficulty you chose; there weren't enough, so the nearest levels fill in.
        </p>
      )}
      <QuestionCard key={`${q.id}:${position}`} q={q} index={position} total={total} userId={playerId!}
                    isLast={position === total - 1}
                    submitAnswer={(response, hintsUsed, responseMs) => api.answerInGame(game.id, {
                      user_id: playerId!, position, response, hints_used: hintsUsed, response_ms: responseMs,
                    })}
                    onAnswered={(r) => {
                      const g = r as GameAnswerResult;
                      setScore((s) => s + g.total_points); setStreak(g.streak); setAnswered(position + 1);
                    }}
                    onNext={() => (position === total - 1 ? finish() : setPosition(position + 1))} />
    </div>
  );
}

export default function PlayPage() {
  const { gameId } = useParams();
  return gameId ? <GameRun key={gameId} gameId={Number(gameId)} /> : <Setup />;
}

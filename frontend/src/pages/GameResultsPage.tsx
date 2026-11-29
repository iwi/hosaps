import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { BreakdownLine } from "../components/QuestionCard";
import { Button, ErrorNote, Loading, PageTitle, Stat } from "../components/ui";
import { api, type GameSummary, type QuizResponse, type ReviewedQuestion, type RoomMode } from "../lib/api";
import { MODE_LABEL } from "../lib/rooms";
import { usePlayer } from "../lib/player";

const KIND = { base: "Answers", hint_penalty: "Hints", speed: "Speed bonus", streak: "Streak bonus", no_hint: "No-hint bonus", steal: "Steals", stolen: "Stolen from you" };
const pct = (n: number) => `${Math.round(n * 100)}%`;
export const seconds = (ms: number | null | undefined) => (ms == null ? "–" : `${(ms / 1000).toFixed(1)}s`);

/** The player's own answer, in words. */
export function responseText(q: ReviewedQuestion, r: QuizResponse | undefined): string | null {
  if (!r) return null;
  if ("option" in r) return q.payload.options?.find((o) => o.id === r.option)?.text ?? r.option;
  if ("text" in r) return r.text;
  if ("value" in r) return `${r.value}${q.payload.unit ? ` ${q.payload.unit}` : ""}`;
  if ("order" in r) return r.order.map((id) => q.payload.items?.find((i) => i.id === id)?.text ?? id).join(" → ");
  if ("pairs" in r) {
    return Object.entries(r.pairs).map(([l, rr]) =>
      `${q.payload.left?.find((x) => x.id === l)?.text} → ${q.payload.right?.find((x) => x.id === rr)?.text}`).join("; ");
  }
  return null;
}

export function Reveal({ q }: { q: ReviewedQuestion }) {
  const yours = responseText(q, q.response);
  return (
    <div className="mt-3 space-y-2 text-sm bg-ink-2 border border-line rounded-sm p-4">
      {yours && <p><span className="text-paper-3">Your answer:</span> <span className={q.correct ? "text-ok" : "text-paper"}>{yours}</span></p>}
      {!q.correct && <p><span className="text-paper-3">Answer:</span> {q.correct_text}</p>}
      <p className="text-paper-2">{q.explanation}</p>
      {q.extra_info && <p className="text-paper-3">{q.extra_info}</p>}
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-paper-3">
        {q.films?.map((f) => <Link key={f.id} to={`/films/${f.id}`} className="hover:text-brass">{f.title} ({f.year})</Link>)}
        {q.sources?.map((s, i) => s.url && (
          <a key={i} href={s.url} target="_blank" rel="noreferrer" className="hover:text-brass">Source: {s.description} ↗</a>
        ))}
      </div>
      {q.breakdown && Object.keys(q.breakdown).length > 1 && (
        <p className="text-xs text-paper-3"><BreakdownLine parts={q.breakdown} /> · {seconds(q.response_ms)}</p>
      )}
    </div>
  );
}

function QuestionRow({ q }: { q: ReviewedQuestion }) {
  const [open, setOpen] = useState(false);
  const mark = !q.answered ? "–" : q.correct ? "✓" : q.credit ? "½" : "✗";
  const tone = !q.answered ? "text-paper-3" : q.correct ? "text-ok" : q.credit ? "text-warn" : "text-bad";
  return (
    <li className="py-3">
      <button onClick={() => setOpen((v) => !v)} aria-expanded={open} className="w-full text-left flex gap-4 items-start group text-sm">
        <span className={`mt-0.5 w-4 ${tone}`} aria-label={q.correct ? "correct" : "wrong"}>{mark}</span>
        <span className="flex-1 min-w-0">
          <span className="text-paper group-hover:text-brass">{q.prompt}</span>
          <span className="block text-xs text-paper-3 mt-0.5">
            {q.answered ? q.correct_text : "not answered"} · {q.category_label} · {q.difficulty}
            {q.hints_used ? ` · ${q.hints_used} hint${q.hints_used > 1 ? "s" : ""}` : ""}
            {q.response_ms != null && ` · ${seconds(q.response_ms)}`}
          </span>
        </span>
        <span className={`tabular ${q.answered ? "text-brass" : "text-paper-3"}`}>{q.answered ? q.points ?? 0 : "–"}</span>
      </button>
      {open && q.answered && <Reveal q={q} />}
    </li>
  );
}

function Comparison({ s }: { s: GameSummary }) {
  const c = s.comparison;
  if (!c) return <p className="text-sm text-paper-3">Your first game of this kind. Play again to see how you compare.</p>;
  const score = s.game.score;
  const diff = (a: number, b: number) => (a >= b ? `+${(a - b).toLocaleString()}` : `−${(b - a).toLocaleString()}`);
  return (
    <ul className="text-sm text-paper-2 space-y-1">
      {c.personal_best
        ? <li className="text-brass">A personal best, beating {c.best_score.toLocaleString()}.</li>
        : <li>Your best is {c.best_score.toLocaleString()} ({diff(score, c.best_score)}).</li>}
      <li>Rank {c.rank} of {c.games + 1} games · average {c.average_score.toLocaleString()} ({diff(score, c.average_score)})</li>
      <li>Accuracy {pct(s.game.accuracy)} against your usual {pct(c.average_accuracy)}</li>
      {c.previous && <li>Last game: {c.previous.score.toLocaleString()} points, {pct(c.previous.accuracy)} right</li>}
      {c.same_length_best != null && !c.personal_best && (
        <li>Best {s.game.question_count}-question game: {c.same_length_best.toLocaleString()}</li>
      )}
    </ul>
  );
}

export default function GameResultsPage() {
  const { gameId } = useParams();
  const { playerId } = usePlayer();
  const navigate = useNavigate();
  const { data: s, error } = useQuery({ queryKey: ["game-summary", gameId], queryFn: () => api.gameSummary(Number(gameId)) });
  const again = useMutation({
    mutationFn: () => api.startGame(playerId!, {
      categories: s!.config.categories ?? undefined, difficulty: s!.config.difficulty,
      category_difficulty: s!.config.category_difficulty ?? undefined, films: s!.config.films,
      count: s!.config.count, bonuses: s!.config.bonuses,
    }),
    onSuccess: (g) => navigate(`/play/${g.id}`),
  });
  if (error) return <ErrorNote error={error} />;
  if (!s) return <Loading />;
  const g = s.game;
  const room = g.mode !== "solo";
  return (
    <div className="max-w-3xl rise">
      <PageTitle eyebrow={`${room ? `${MODE_LABEL[g.mode as RoomMode]} room · ` : ""}${g.status === "finished" ? "Game complete" : `Game ${g.status}`}`}>
        {g.score.toLocaleString()} points
      </PageTitle>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-6 mb-10">
        <Stat label="Correct" value={`${g.correct}/${g.question_count}`} hint={`${pct(g.accuracy)} accuracy`} />
        <Stat label="Base points" value={pct(g.max_points ? (s.by_kind.base ?? 0) / g.max_points : 0)} hint={`of ${g.max_points.toLocaleString()} available`} />
        <Stat label="Bonuses" value={`+${((s.by_kind.speed ?? 0) + (s.by_kind.streak ?? 0) + (s.by_kind.no_hint ?? 0) + (s.by_kind.steal ?? 0)).toLocaleString()}`} hint={s.config.bonuses ? "speed, streak, no hints" : "off for this game"} />
        <Stat label="Average time" value={seconds(g.avg_response_ms)} hint="per answer" />
      </div>

      <div className="grid sm:grid-cols-2 gap-10 mb-10">
        <section>
          <h2 className="eyebrow mb-3">Against your other games</h2>
          <Comparison s={s} />
        </section>
        <section>
          <h2 className="eyebrow mb-3">Where the points came from</h2>
          <table className="w-full text-sm">
            <tbody>
              {Object.entries(KIND).map(([k, label]) => s.by_kind[k as keyof typeof KIND] ? (
                <tr key={k} className="border-b border-line/60">
                  <td className="py-1 text-paper-2">{label}</td>
                  <td className="py-1 text-right tabular">{s.by_kind[k as keyof typeof KIND]!.toLocaleString()}</td>
                </tr>
              ) : null)}
              <tr><td className="py-1 text-paper">Total</td><td className="py-1 text-right tabular text-brass">{g.score.toLocaleString()}</td></tr>
            </tbody>
          </table>
          {s.categories.length > 1 && (
            <ul className="mt-4 text-xs text-paper-3 space-y-0.5">
              {s.categories.map((c) => <li key={c.category}>{c.label}: {c.correct}/{c.answered}</li>)}
            </ul>
          )}
        </section>
      </div>

      <h2 className="eyebrow mb-2">Questions <span className="normal-case tracking-normal text-paper-3">· select one to see the answer and sources</span></h2>
      <ol className="divide-y divide-line border-y border-line">
        {s.questions.map((q) => <QuestionRow key={q.position} q={q} />)}
      </ol>

      <ErrorNote error={again.error} />
      <div className="mt-8 flex flex-wrap gap-3">
        {room ? (
          <Link to="/rooms"><Button>New room</Button></Link>
        ) : (
          <Button onClick={() => again.mutate()} disabled={again.isPending}>Play again with these settings</Button>
        )}
        <Link to="/play"><Button variant="ghost">{room ? "Solo game" : "New game"}</Button></Link>
        <Link to="/stats"><Button variant="quiet">Your stats →</Button></Link>
      </div>
    </div>
  );
}

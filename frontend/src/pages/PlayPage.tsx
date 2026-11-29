import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import QuestionCard from "../components/QuestionCard";
import { Button, ErrorNote, Loading, PageTitle } from "../components/ui";
import { api, type AnswerResult, type Difficulty, type QuizQuestion } from "../lib/api";
import { usePlayer } from "../lib/player";

const COUNTS = [5, 10, 20];
const LEVELS: (Difficulty | "mixed")[] = ["mixed", "easy", "medium", "hard", "expert"];

function Chip({ on, children, onClick, disabled }: { on: boolean; children: React.ReactNode; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} aria-pressed={on}
            className={`rounded-full border px-3 py-1.5 text-sm transition-colors disabled:opacity-30 ${
              on ? "border-brass bg-brass/10 text-paper" : "border-line text-paper-2 hover:border-paper-3"}`}>
      {children}
    </button>
  );
}

function Setup({ onStart }: { onStart: (q: QuizQuestion[], maxPoints: number, offLevel: number) => void }) {
  const { playerId } = usePlayer();
  const config = useQuery({ queryKey: ["quiz-config"], queryFn: api.quizConfig });
  const stats = useQuery({ queryKey: ["bank-stats", playerId], queryFn: () => api.bankStats(playerId!) });
  const [cats, setCats] = useState<Set<string>>(new Set());
  const [level, setLevel] = useState<Difficulty | "mixed">("mixed");
  const [perCategory, setPerCategory] = useState<Record<string, Difficulty>>({});
  const [advanced, setAdvanced] = useState(false);
  const [count, setCount] = useState(10);
  const start = useMutation({
    mutationFn: () => api.newQuiz(playerId!, {
      count,
      categories: cats.size ? [...cats] : undefined,
      difficulty: level === "mixed" ? null : level,
      category_difficulty: advanced ? perCategory : undefined,
    }),
    onSuccess: (quiz) => onStart(quiz.questions, quiz.max_points, quiz.off_level),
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

  return (
    <div className="max-w-3xl rise">
      <PageTitle eyebrow={`${playable.total.toLocaleString()} questions about your films`}>New quiz</PageTitle>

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
          films you last saw many years ago, harder. Points: easy 100, medium 200, hard 300, expert 500. Each hint costs 25%.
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
                        onChange={(e) => setPerCategory((p) => {
                          const n = { ...p };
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
        <h2 className="eyebrow">Questions</h2>
        <div className="flex gap-2">
          {COUNTS.map((n) => <Chip key={n} on={count === n} onClick={() => setCount(n)}>{n}</Chip>)}
        </div>
      </section>

      <div className="mt-10">
        <ErrorNote error={start.error} />
        <Button onClick={() => start.mutate()} disabled={start.isPending} className="mt-3">
          {start.isPending ? "Choosing questions…" : "Start quiz"}
        </Button>
      </div>
    </div>
  );
}

function Results({ questions, results, maxPoints, onAgain }: {
  questions: QuizQuestion[]; results: AnswerResult[]; maxPoints: number; onAgain: () => void;
}) {
  const total = results.reduce((a, r) => a + r.points, 0);
  const right = results.filter((r) => r.correct).length;
  return (
    <div className="max-w-3xl rise">
      <PageTitle eyebrow="Quiz complete">{total.toLocaleString()} points</PageTitle>
      <p className="text-paper-2 -mt-4">
        {right} of {questions.length} correct · {maxPoints ? Math.round((total / maxPoints) * 100) : 0}% of the points available
      </p>
      <ol className="mt-8 divide-y divide-line border-y border-line">
        {questions.map((q, i) => {
          const r = results[i];
          return (
            <li key={q.id} className="py-3 flex gap-4 items-start text-sm">
              <span className={`mt-0.5 ${r?.correct ? "text-ok" : r?.credit ? "text-warn" : "text-bad"}`}>{r?.correct ? "✓" : r?.credit ? "½" : "✗"}</span>
              <div className="flex-1 min-w-0">
                <p className="text-paper">{q.prompt}</p>
                <p className="text-xs text-paper-3 mt-0.5">{r?.correct_text} · {q.category_label} · {r?.difficulty}{r?.hints_used ? ` · ${r.hints_used} hint${r.hints_used > 1 ? "s" : ""}` : ""}</p>
              </div>
              <span className="tabular text-brass">{r?.points ?? 0}</span>
            </li>
          );
        })}
      </ol>
      <p className="text-xs text-paper-3 mt-4">Saved games, streak and speed bonuses, and personal statistics arrive in the next update.</p>
      <Button className="mt-6" onClick={onAgain}>Play again</Button>
    </div>
  );
}

export default function PlayPage() {
  const { playerId } = usePlayer();
  const qc = useQueryClient();
  const [quiz, setQuiz] = useState<{ questions: QuizQuestion[]; maxPoints: number; offLevel: number } | null>(null);
  const [index, setIndex] = useState(0);
  const [results, setResults] = useState<AnswerResult[]>([]);
  const [done, setDone] = useState(false);

  const reset = () => {
    setQuiz(null); setIndex(0); setResults([]); setDone(false);
    qc.invalidateQueries({ queryKey: ["bank-stats"] });
  };

  if (!quiz) return <Setup onStart={(questions, maxPoints, offLevel) => setQuiz({ questions, maxPoints, offLevel })} />;
  if (quiz.questions.length === 0) {
    return (
      <div className="max-w-xl">
        <p className="text-paper-2">No questions match those choices. Try more categories or another difficulty.</p>
        <Button className="mt-4" onClick={reset}>Back</Button>
      </div>
    );
  }
  if (done) return <Results questions={quiz.questions} results={results} maxPoints={quiz.maxPoints} onAgain={reset} />;

  const q = quiz.questions[index];
  const score = results.reduce((a, r) => a + r.points, 0);
  return (
    <div>
      <div className="mb-8 flex items-center gap-4 text-sm">
        <button onClick={reset} className="text-paper-3 hover:text-paper">← Quit</button>
        <div className="flex-1 h-1 bg-ink-3 rounded overflow-hidden" role="progressbar" aria-valuenow={index} aria-valuemax={quiz.questions.length}>
          <div className="h-full bg-brass transition-all" style={{ width: `${(results.length / quiz.questions.length) * 100}%` }} />
        </div>
        <span className="tabular text-brass">{score.toLocaleString()}</span>
      </div>
      {index === 0 && results.length === 0 && quiz.offLevel > 0 && (
        <p className="mb-6 text-sm text-warn">
          {quiz.offLevel === quiz.questions.length ? "None" : `${quiz.offLevel} of ${quiz.questions.length}`} of these questions
          {quiz.offLevel === quiz.questions.length ? " are" : " aren't"} at the difficulty you chose; there weren't enough, so the nearest levels fill in.
        </p>
      )}
      <QuestionCard key={q.id} q={q} index={index} total={quiz.questions.length} userId={playerId!}
                    isLast={index === quiz.questions.length - 1}
                    onAnswered={(r) => setResults((rs) => [...rs, r])}
                    onNext={() => (index === quiz.questions.length - 1 ? setDone(true) : setIndex(index + 1))} />
    </div>
  );
}

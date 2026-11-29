import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router";
import {
  api, posterUrl, profileUrl, type AnswerResult, type Breakdown, type GameAnswerResult, type Hint, type QuizQuestion,
  type QuizResponse,
} from "../lib/api";
import { Button, ErrorNote } from "./ui";

const LEVEL_TONE: Record<string, string> = {
  easy: "text-ok border-ok/40", medium: "text-paper-2 border-line", hard: "text-warn border-warn/40", expert: "text-bad border-bad/40",
};

function imageUrl(img: NonNullable<QuizQuestion["payload"]["image"]>) {
  return img.kind === "profile" ? profileUrl(img.path, "h632") : posterUrl(img.path, img.kind === "poster" ? "w500" : "w1280");
}

// --- answer inputs --------------------------------------------------------------

/** Enough of a result to mark the inputs: the right answer. */
type Marked = Pick<AnswerResult, "correct_answer">;

function Options({ q, eliminated, value, onChange, result, locked }: {
  q: QuizQuestion; eliminated: Set<string>; value: string | null; onChange: (v: string) => void; result?: Marked; locked?: boolean;
}) {
  const options = q.payload.options ?? [];
  const tf = q.question_type === "true_false";
  return (
    <div className={tf ? "grid grid-cols-2 gap-3" : "grid sm:grid-cols-2 gap-3"}>
      {options.map((o) => {
        const gone = eliminated.has(o.id);
        const isAnswer = result?.correct_answer.option === o.id;
        const picked = value === o.id;
        const tone = result
          ? isAnswer ? "border-ok bg-ok/10 text-paper" : picked ? "border-bad bg-bad/10 text-paper" : "border-line text-paper-3"
          : picked ? "border-brass bg-brass/10 text-paper" : "border-line hover:border-paper-3 text-paper";
        return (
          <button key={o.id} type="button" disabled={!!result || locked || gone} onClick={() => onChange(o.id)}
                  aria-pressed={picked}
                  className={`text-left rounded-sm border px-4 py-3 text-sm transition-colors ${tone} ${gone ? "opacity-25 line-through" : ""}`}>
            {o.text}
          </button>
        );
      })}
    </div>
  );
}

function Ordering({ q, value, onChange, result, locked }: {
  q: QuizQuestion; value: string[]; onChange: (v: string[]) => void; result?: Marked; locked?: boolean;
}) {
  const items = Object.fromEntries((q.payload.items ?? []).map((i) => [i.id, i]));
  const move = (i: number, d: number) => {
    const next = [...value];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    onChange(next);
  };
  const want = result?.correct_answer.order;
  return (
    <div>
      <p className="eyebrow mb-2">{q.payload.items && "Earliest first"}</p>
      <ol className="space-y-2">
        {value.map((id, i) => (
          <li key={id} className={`flex items-center gap-3 rounded-sm border px-3 py-2 text-sm ${
            want ? (want[i] === id ? "border-ok bg-ok/10" : "border-bad bg-bad/10") : "border-line"}`}>
            <span className="tabular text-paper-3 w-4">{i + 1}</span>
            {items[id]?.poster && <img src={posterUrl(items[id].poster, "w185")!} alt="" className="w-7 rounded-sm" />}
            <span className="flex-1 min-w-0 truncate">{items[id]?.text}</span>
            {!result && !locked && (
              <span className="flex gap-1">
                <button type="button" aria-label={`Move ${items[id]?.text} up`} disabled={i === 0} onClick={() => move(i, -1)}
                        className="px-2 py-0.5 border border-line rounded-sm disabled:opacity-30 hover:border-paper-3">↑</button>
                <button type="button" aria-label={`Move ${items[id]?.text} down`} disabled={i === value.length - 1} onClick={() => move(i, 1)}
                        className="px-2 py-0.5 border border-line rounded-sm disabled:opacity-30 hover:border-paper-3">↓</button>
              </span>
            )}
          </li>
        ))}
      </ol>
      {want && (
        <p className="text-xs text-paper-3 mt-2">Correct order: {want.map((id) => items[id]?.text).join(" → ")}</p>
      )}
    </div>
  );
}

function Matching({ q, value, onChange, result, locked }: {
  q: QuizQuestion; value: Record<string, string>; onChange: (v: Record<string, string>) => void; result?: Marked; locked?: boolean;
}) {
  const right = q.payload.right ?? [];
  const want = result?.correct_answer.pairs;
  return (
    <ul className="space-y-2">
      {(q.payload.left ?? []).map((l) => {
        const ok = want ? want[l.id] === value[l.id] : null;
        return (
          <li key={l.id} className={`grid sm:grid-cols-2 gap-2 items-center rounded-sm border px-3 py-2 text-sm ${
            ok === null ? "border-line" : ok ? "border-ok bg-ok/10" : "border-bad bg-bad/10"}`}>
            <span>{l.text}</span>
            <select value={value[l.id] ?? ""} disabled={!!result || locked} aria-label={`Match for ${l.text}`}
                    onChange={(e) => onChange({ ...value, [l.id]: e.target.value })}
                    className="bg-ink border border-line rounded-sm px-2 py-1.5 text-sm">
              <option value="" disabled>Choose…</option>
              {right.map((r) => <option key={r.id} value={r.id}>{r.text}</option>)}
            </select>
            {want && !ok && <span className="sm:col-start-2 text-xs text-paper-3">→ {right.find((r) => r.id === want[l.id])?.text}</span>}
          </li>
        );
      })}
    </ul>
  );
}

/** The question's picture or film strip. A close-up opens out once the answer is shown. */
export function QuestionMedia({ q, revealed }: { q: QuizQuestion; revealed: boolean }) {
  return (
    <>
      {q.payload.image && (
        <div className={`mt-6 overflow-hidden rounded-sm ring-1 ring-line bg-ink-3 ${
          q.payload.image.kind === "backdrop" ? "aspect-video" : "w-48 sm:w-56 aspect-[2/3]"}`}>
          <img src={imageUrl(q.payload.image)!} alt="Identify this"
               className="size-full object-cover transition-transform duration-700"
               style={q.payload.image.crop ? {
                 // A close-up until answered, then the whole image.
                 transform: `scale(${revealed ? 1 : q.payload.image.crop.zoom})`,
                 transformOrigin: `${q.payload.image.crop.x * 100}% ${q.payload.image.crop.y * 100}%`,
               } : undefined} />
        </div>
      )}
      {q.payload.films && (
        <ul className="mt-6 grid grid-cols-3 gap-3 max-w-md">
          {q.payload.films.map((f) => (
            <li key={f.id} className="text-xs text-paper-2">
              <div className="aspect-[2/3] rounded-sm overflow-hidden bg-ink-3 ring-1 ring-line mb-1">
                {f.poster && <img src={posterUrl(f.poster, "w185")!} alt="" className="size-full object-cover" />}
              </div>
              {f.label}
            </li>
          ))}
        </ul>
      )}

    </>
  );
}

/** The input for any question type. `locked` freezes it (answer sent, waiting for the others). */
export function AnswerInput({ q, response, onChange, eliminated, result, locked }: {
  q: QuizQuestion; response: QuizResponse | null; onChange: (r: QuizResponse) => void; eliminated: Set<string>;
  result?: Marked; locked?: boolean;
}) {
  const setResponse = onChange;
  const off = !!result || !!locked;
  return (
    <>
        {q.payload.options && (
          <Options q={q} eliminated={eliminated} result={result} locked={locked}
                   value={response && "option" in response ? response.option : null}
                   onChange={(option) => setResponse({ option })} />
        )}
        {q.question_type === "free_text" && (
          <input autoFocus disabled={off} aria-label="Your answer"
                 placeholder={q.payload.input === "character" ? "Character name" : "Full name"}
                 value={response && "text" in response ? response.text : ""}
                 onChange={(e) => setResponse({ text: e.target.value })}
                 className="w-full bg-ink border border-line rounded-sm px-4 py-3 focus:border-brass outline-none" />
        )}
        {q.question_type === "closest" && (
          <label className="flex items-center gap-3">
            <input type="number" autoFocus disabled={off} inputMode="numeric" aria-label="Your answer"
                   min={q.payload.min} max={q.payload.max} step={q.payload.step ?? 1}
                   value={response && "value" in response && Number.isFinite(response.value) ? response.value : ""}
                   onChange={(e) => setResponse({ value: e.target.value === "" ? NaN : Number(e.target.value) })}
                   className="w-40 bg-ink border border-line rounded-sm px-4 py-3 tabular focus:border-brass outline-none" />
            <span className="text-paper-3 text-sm">{q.payload.unit}</span>
          </label>
        )}
        {q.question_type === "ordering" && response && "order" in response && (
          <Ordering q={q} value={response.order} result={result} locked={locked} onChange={(order) => setResponse({ order })} />
        )}
        {q.question_type === "matching" && response && "pairs" in response && (
          <Matching q={q} value={response.pairs} result={result} locked={locked} onChange={(pairs) => setResponse({ pairs })} />
        )}

    </>
  );
}

// --- the card ---------------------------------------------------------------------

export function initialResponse(q: QuizQuestion): QuizResponse | null {
  if (q.question_type === "ordering") return { order: (q.payload.items ?? []).map((i) => i.id) };
  if (q.question_type === "matching") return { pairs: {} };
  return null;
}

export function ready(q: QuizQuestion, r: QuizResponse | null): boolean {
  if (!r) return false;
  if ("pairs" in r) return Object.keys(r.pairs).length === (q.payload.left ?? []).length;
  if ("text" in r) return r.text.trim().length > 0;
  if ("value" in r) return Number.isFinite(r.value);
  return true;
}

const KIND_LABEL: Record<string, string> = {
  base: "Answer", hint_penalty: "Hints", speed: "Speed", streak: "Streak", no_hint: "No hints", steal: "Steal", stolen: "Stolen",
};

/** "Answer 300 · Speed +75 · Streak +60 · No hints +30". */
export function BreakdownLine({ parts }: { parts: Breakdown }) {
  return (
    <span className="tabular">
      {Object.entries(parts).map(([k, v], i) => (
        <span key={k}>{i > 0 && " · "}{KIND_LABEL[k] ?? k} {k === "base" ? v : v! > 0 ? `+${v}` : v}</span>
      ))}
    </span>
  );
}

type Submit = (response: QuizResponse, hintsUsed: number, responseMs: number) => Promise<AnswerResult | GameAnswerResult>;

export default function QuestionCard({ q, index, total, userId, onAnswered, onNext, isLast, submitAnswer }: {
  q: QuizQuestion; index: number; total: number; userId: number;
  onAnswered: (r: AnswerResult | GameAnswerResult) => void; onNext: () => void; isLast: boolean;
  /** How to send the answer; a game sends it to the game so bonuses apply. */
  submitAnswer?: Submit;
}) {
  const [response, setResponse] = useState<QuizResponse | null>(() => initialResponse(q));
  const [hints, setHints] = useState<Hint[]>([]);
  const [flagged, setFlagged] = useState<string | null>(null);
  const shownAt = useRef(performance.now());  // for the speed bonus
  const hint = useMutation({
    mutationFn: () => api.hints(q.id, hints.length + 1),
    onSuccess: (h) => setHints(h),
  });
  const submit = useMutation({
    mutationFn: () => {
      const ms = Math.round(performance.now() - shownAt.current);
      return submitAnswer
        ? submitAnswer(response!, hints.length, ms)
        : api.answer(q.id, { user_id: userId, response: response!, hints_used: hints.length });
    },
    onSuccess: onAnswered,
  });
  const flag = useMutation({
    mutationFn: (reason: string) => api.flagQuestion(q.id, { user_id: userId, reason }),
    onSuccess: (_, reason) => setFlagged(reason),
  });
  const result = submit.data;
  const game = result && "breakdown" in result ? (result as GameAnswerResult) : null;
  const shownPoints = game ? game.total_points : result?.points;
  const eliminated = new Set(hints.flatMap((h) => h.eliminate ?? []));
  const penalty = Math.min(hints.length * 0.25, 0.75);
  const available = Math.round(q.points * (1 - penalty));

  return (
    <article className="rise max-w-3xl">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs mb-4">
        <span className="tabular text-paper-3">Question {index + 1} of {total}</span>
        <span className="text-paper-3">·</span>
        <span className="text-paper-2">{q.category_label}</span>
        <span className={`rounded-full border px-2 py-0.5 uppercase tracking-wider text-[0.65rem] ${LEVEL_TONE[q.difficulty]}`}>{q.difficulty}</span>
        <span className="ml-auto tabular text-brass">{result ? `${shownPoints} pts` : `${available} pts`}</span>
      </div>

      <h2 className="font-display text-2xl sm:text-3xl font-light leading-snug">{q.prompt}</h2>

      <QuestionMedia q={q} revealed={!!result} />

      <form className="mt-6" onSubmit={(e) => { e.preventDefault(); if (!result && ready(q, response)) submit.mutate(); }}>
        <AnswerInput q={q} response={response} onChange={setResponse} eliminated={eliminated} result={result} />

        {hints.length > 0 && (
          <ul className="mt-5 space-y-1 border-l-2 border-brass/50 pl-3 text-sm text-paper-2">
            {hints.map((h, i) => <li key={i}><span className="text-paper-3">Hint {i + 1}:</span> {h.text}</li>)}
          </ul>
        )}

        <ErrorNote error={submit.error || hint.error} />

        {!result && (
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={!ready(q, response) || submit.isPending}>Answer</Button>
            {hints.length < q.hint_count && (
              <Button type="button" variant="ghost" disabled={hint.isPending} onClick={() => hint.mutate()}>
                Hint ({hints.length + 1}/{q.hint_count}) · −25%
              </Button>
            )}
          </div>
        )}
      </form>

      {result && (
        <section className="mt-8 border-t border-line pt-6 rise" aria-live="polite">
          <p className={`font-display text-2xl ${result.correct ? "text-ok" : result.credit > 0 ? "text-warn" : "text-bad"}`}>
            {result.correct ? "Correct" : result.credit > 0 ? `Partly right (${Math.round(result.credit * 100)}%)` : "Not quite"}
            <span className="text-paper-3 text-base font-sans tabular"> · {shownPoints} points</span>
          </p>
          {game && Object.keys(game.breakdown).length > 1 && (
            <p className="mt-1 text-xs text-paper-3"><BreakdownLine parts={game.breakdown} /></p>
          )}
          {game && game.streak >= 2 && <p className="mt-1 text-xs text-brass">{game.streak} in a row</p>}
          {!result.correct && q.question_type !== "ordering" && q.question_type !== "matching" && (
            <p className="mt-2 text-sm">Answer: <span className="text-paper">{result.correct_text}</span></p>
          )}
          <p className="mt-3 text-paper-2">{result.explanation}</p>
          {result.extra_info && <p className="mt-2 text-sm text-paper-3">{result.extra_info}</p>}
          <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-xs text-paper-3">
            {result.films.map((f) => (
              <Link key={f.id} to={`/films/${f.id}`} className="hover:text-brass">{f.title} ({f.year})</Link>
            ))}
            {result.sources.map((s, i) => s.url && (
              <a key={i} href={s.url} target="_blank" rel="noreferrer" className="hover:text-brass">Source: {s.description} ↗</a>
            ))}
          </div>
          <p className="mt-2 text-xs text-paper-3">
            {result.times_used > 1 ? `${Math.round((result.times_correct / result.times_used) * 100)}% of answers to this question are right · ` : ""}
            confidence {Math.round(result.confidence * 100)}%
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-4">
            <Button onClick={onNext} autoFocus>{isLast ? "See results" : "Next question"}</Button>
            {flagged ? (
              <span className="text-xs text-paper-3">Thanks, flagged as {flagged.replace("_", " ")}. It's out of play until reviewed.</span>
            ) : (
              <label className="text-xs text-paper-3 flex items-center gap-2">
                Something wrong?
                <select defaultValue="" onChange={(e) => e.target.value && flag.mutate(e.target.value)}
                        className="bg-ink border border-line rounded-sm px-2 py-1">
                  <option value="" disabled>Flag question…</option>
                  <option value="incorrect">The answer is wrong</option>
                  <option value="ambiguous">More than one answer fits</option>
                  <option value="too_obscure">Too obscure</option>
                  <option value="other">Other problem</option>
                </select>
              </label>
            )}
          </div>
        </section>
      )}
    </article>
  );
}

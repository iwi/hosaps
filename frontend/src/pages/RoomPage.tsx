import { useMutation, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { AnswerInput, BreakdownLine, initialResponse, QuestionMedia, ready } from "../components/QuestionCard";
import { Button, ErrorNote, Loading, PageTitle } from "../components/ui";
import {
  api, posterUrl, profileUrl, type Difficulty, type QuizQuestion, type QuizResponse, type ReviewedQuestion,
  type RoomConfig, type RoomMode, type RoomPlayer, type RoomState, type RoomTicket,
} from "../lib/api";
import { usePlayer } from "../lib/player";
import { END_REASON, forgetTicket, loadTicket, MODE_BLURB, MODE_LABEL, saveTicket, useRoomSocket, useTick } from "../lib/rooms";
import { responseText, seconds } from "./GameResultsPage";

type Send = (msg: Record<string, unknown>) => boolean;
const LEVELS: Difficulty[] = ["easy", "medium", "hard", "expert"];
const MIN_QUESTIONS = 5;

export default function RoomPage() {
  const { code = "" } = useParams();
  const { playerId } = usePlayer();
  const [ticket, setTicket] = useState(() => loadTicket(code, playerId));
  if (!ticket) return <JoinPrompt code={code} onJoined={setTicket} />;
  return <Room key={ticket.token} code={ticket.code} token={ticket.token} onLost={() => { forgetTicket(code); setTicket(null); }} />;
}

/** Someone opened an invite link (or lost their ticket): show the room and offer to join it. */
function JoinPrompt({ code, onJoined }: { code: string; onJoined: (t: RoomTicket) => void }) {
  const { playerId } = usePlayer();
  const info = useQuery({ queryKey: ["room-info", code], queryFn: () => api.roomInfo(code), retry: false });
  const join = useMutation({
    mutationFn: () => api.joinRoom(code, playerId!),
    onSuccess: (t) => { saveTicket(t); onJoined(t); },
  });
  if (info.error) return <div className="max-w-xl"><ErrorNote error={info.error} /><Link to="/rooms" className="text-sm text-brass">← Rooms</Link></div>;
  if (!info.data) return <Loading />;
  const r = info.data;
  const inIt = r.players.some((p) => p.user_id === playerId);
  return (
    <div className="max-w-xl rise">
      <PageTitle eyebrow={`${MODE_LABEL[r.mode]} room`}><span className="tracking-[0.2em]">{r.code}</span></PageTitle>
      <p className="text-paper-2 mb-2">{MODE_BLURB[r.mode]}</p>
      <p className="text-sm text-paper-3 mb-6">
        {r.players.length ? `In the room: ${r.players.map((p) => p.display_name).join(", ")}.` : "Nobody's in the room yet."}
      </p>
      <ErrorNote error={join.error} />
      {r.joinable || inIt ? (
        <Button onClick={() => join.mutate()} disabled={join.isPending}>{inIt ? "Return to the room" : "Join the room"}</Button>
      ) : (
        <p className="text-sm text-paper-3">{r.status === "lobby" ? "This room is full." : r.status === "playing" ? "This game has already started." : "This room is closed."}</p>
      )}
      <p className="mt-6"><Link to="/rooms" className="text-sm text-paper-3 hover:text-brass">← All rooms</Link></p>
    </div>
  );
}

function Room({ code, token, onLost }: { code: string; token: string; onLost: () => void }) {
  const { state, status, error, fatal, send, remaining, clearError } = useRoomSocket(code, token);
  if (fatal) {
    return (
      <div className="max-w-xl">
        <ErrorNote error={fatal} />
        <div className="mt-4 flex gap-3">
          <Button variant="ghost" onClick={onLost}>Join again</Button>
          <Link to="/rooms"><Button variant="quiet">← Rooms</Button></Link>
        </div>
      </div>
    );
  }
  if (!state) return <Loading label="Connecting to the room" />;
  return (
    <div className="rise">
      {status !== "open" && (
        <p role="status" className="mb-4 border-l-2 border-warn bg-warn/10 px-3 py-2 text-sm">
          Connection lost. Reconnecting… your place in the game is kept.
        </p>
      )}
      {error && (
        <p role="alert" className="mb-4 border-l-2 border-bad bg-bad/10 px-3 py-2 text-sm flex gap-3">
          <span className="flex-1">{error}</span>
          <button onClick={clearError} className="text-paper-3 hover:text-paper" aria-label="Dismiss">×</button>
        </p>
      )}
      {state.phase === "lobby" && <Lobby s={state} send={send} token={token} />}
      {state.phase === "countdown" && <Countdown ms={remaining(state.deadline)} />}
      {(state.phase === "question" || state.phase === "reveal") && <Play s={state} send={send} remaining={remaining} />}
      {state.phase === "finished" && <Finished s={state} />}
    </div>
  );
}

// --- the lobby -----------------------------------------------------------------------------

function Lobby({ s, send, token }: { s: RoomState; send: Send; token: string }) {
  const me = s.players.find((p) => p.user_id === s.you)!;
  const host = s.host_user_id === s.you;
  const players = s.players.filter((p) => !p.left);
  const others = players.filter((p) => p.user_id !== s.host_user_id);
  const waiting = others.filter((p) => !p.ready || !p.connected);
  const enough = (s.available_questions ?? 0) >= MIN_QUESTIONS;
  const canStart = host && players.length >= 2 && waiting.length === 0 && enough
    && (s.mode !== "head_to_head" || players.length === 2);
  const [copied, setCopied] = useState(false);
  const invite = `${location.origin}/rooms/${s.code}`;
  const copy = async () => {
    try { await navigator.clipboard.writeText(invite); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch { /* no clipboard */ }
  };

  return (
    <div className="max-w-5xl">
      <PageTitle eyebrow={`${MODE_LABEL[s.mode]} room · share the code`}
                 aside={<Button variant="ghost" onClick={copy}>{copied ? "Link copied" : "Copy invite link"}</Button>}>
        <span className="tracking-[0.25em] text-brass">{s.code}</span>
      </PageTitle>

      <div className="grid lg:grid-cols-[2fr_3fr] gap-10">
        <div className="space-y-8 min-w-0">
          <section>
            <h2 className="eyebrow mb-3">Players · {players.length}</h2>
            <ul className="divide-y divide-line border-y border-line">
              {players.map((p) => (
                <li key={p.user_id} className="py-2 flex items-center gap-3 text-sm">
                  <span className={`size-2 rounded-full ${p.connected ? "bg-ok" : "bg-paper-3/40"}`}
                        title={p.connected ? "Connected" : "Not connected"} aria-label={p.connected ? "connected" : "not connected"} />
                  <span className="flex-1 min-w-0 truncate">
                    {p.name}{p.user_id === s.you && <span className="text-paper-3"> (you)</span>}
                  </span>
                  {p.is_host ? <span className="text-xs text-brass">host</span>
                    : <span className={`text-xs ${p.ready ? "text-ok" : "text-paper-3"}`}>{p.ready ? "ready" : "not ready"}</span>}
                  {host && !p.is_host && (
                    <button onClick={() => send({ type: "kick", user_id: p.user_id })}
                            className="text-xs text-paper-3 hover:text-bad">Remove</button>
                  )}
                </li>
              ))}
            </ul>
            {players.length < 2 && <p className="text-sm text-paper-3 mt-3">Waiting for someone to join with the code.</p>}
          </section>

          <Settings s={s} send={send} editable={host} />

          <section className="space-y-3">
            <p className="text-sm text-paper-2">
              {s.available_questions == null ? "Counting questions…"
                : `${s.available_questions.toLocaleString()} questions about ${(s.shared_films ?? 0).toLocaleString()} films ${players.length > 1 ? "you've all seen" : "in your collection"}.`}
            </p>
            {!enough && s.available_questions != null && (
              <p className="text-sm border-l-2 border-warn bg-warn/10 px-3 py-2">
                Not enough questions about films everyone has watched. Try more categories, or check that every player has
                imported their films and they've been matched.
              </p>
            )}
            <div className="flex flex-wrap gap-3">
              {host ? (
                <Button onClick={() => send({ type: "start" })} disabled={!canStart}>Start the game</Button>
              ) : (
                <Button onClick={() => send({ type: "ready", ready: !me.ready })} variant={me.ready ? "ghost" : "primary"}>
                  {me.ready ? "Not ready" : "I'm ready"}
                </Button>
              )}
              <LeaveButton send={send} />
            </div>
            {host && waiting.length > 0 && players.length >= 2 && (
              <p className="text-xs text-paper-3">Waiting for {waiting.map((p) => p.name).join(", ")} to be ready.</p>
            )}
            {!host && <p className="text-xs text-paper-3">The host starts the game when everyone is ready.</p>}
          </section>
        </div>

        <Universe code={s.code} token={token} players={players.map((p) => p.user_id).join(",")} />
      </div>
    </div>
  );
}

function LeaveButton({ send }: { send: Send }) {
  const [sure, setSure] = useState(false);
  if (!sure) return <Button variant="quiet" onClick={() => setSure(true)}>Leave room</Button>;
  return (
    <span className="flex items-center gap-2 text-sm">
      Leave?
      <Button variant="ghost" onClick={() => send({ type: "leave" })}>Yes, leave</Button>
      <Button variant="quiet" onClick={() => setSure(false)}>Stay</Button>
    </span>
  );
}

function Settings({ s, send, editable }: { s: RoomState; send: Send; editable: boolean }) {
  const quiz = useQuery({ queryKey: ["quiz-config"], queryFn: api.quizConfig });
  const c = s.config;
  const set = (config: Partial<RoomConfig>) => send({ type: "configure", config });
  const cats = quiz.data?.categories ?? [];
  const chosen = new Set(c.categories ?? cats.map((x) => x.id));
  const toggle = (id: string) => {
    const next = new Set(chosen);
    if (next.has(id)) next.delete(id); else next.add(id);
    if (next.size === 0) return;
    set({ categories: next.size === cats.length ? null : [...next] });
  };
  const label = (id: string) => cats.find((x) => x.id === id)?.label ?? id;

  if (!editable) {
    return (
      <section>
        <h2 className="eyebrow mb-3">The game</h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-paper-3">Questions</dt><dd>{c.count}, {c.time_limit}s each</dd>
          <dt className="text-paper-3">Difficulty</dt>
          <dd>{c.difficulty ?? (s.mode === "cooperative" ? "climbs from easy to expert" : "mixed")}</dd>
          <dt className="text-paper-3">Categories</dt><dd>{c.categories ? c.categories.map(label).join(", ") : "all"}</dd>
          <dt className="text-paper-3">Rules</dt>
          <dd>{[c.bonuses && "bonuses", c.steal && "steals", c.sudden_death && "sudden death",
                s.mode === "cooperative" && `${c.lives} lives`].filter(Boolean).join(", ") || "plain scoring"}</dd>
        </dl>
      </section>
    );
  }

  const field = "bg-ink border border-line rounded-sm px-2 py-1.5 text-sm";
  return (
    <section className="space-y-4">
      <h2 className="eyebrow">The game · you're the host</h2>
      <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Mode">
        {(Object.keys(MODE_LABEL) as RoomMode[]).map((m) => (
          <button key={m} role="radio" aria-checked={s.mode === m} onClick={() => send({ type: "configure", mode: m })}
                  className={`rounded-full border px-3 py-1 text-xs ${s.mode === m ? "border-brass text-brass" : "border-line text-paper-2 hover:border-paper-3"}`}>
            {MODE_LABEL[m]}
          </button>
        ))}
      </div>
      <p className="text-xs text-paper-3">{MODE_BLURB[s.mode]}</p>
      <div className="grid grid-cols-2 gap-3 text-sm">
        <label className="flex flex-col gap-1">
          <span className="text-paper-3 text-xs">Questions</span>
          <select className={field} value={c.count} onChange={(e) => set({ count: Number(e.target.value) })}>
            {[5, 10, 15, 20, 30].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-paper-3 text-xs">Time per question</span>
          <select className={field} value={c.time_limit} onChange={(e) => set({ time_limit: Number(e.target.value) })}>
            {[10, 15, 20, 30, 45, 60].map((n) => <option key={n} value={n}>{n} seconds</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-paper-3 text-xs">Difficulty</span>
          <select className={field} value={c.difficulty ?? ""}
                  onChange={(e) => set({ difficulty: (e.target.value || null) as Difficulty | null })}>
            <option value="">{s.mode === "cooperative" ? "Climb from easy to expert" : "Mixed"}</option>
            {LEVELS.map((l) => <option key={l} value={l}>{l[0].toUpperCase() + l.slice(1)}</option>)}
          </select>
        </label>
        {s.mode === "cooperative" && (
          <label className="flex flex-col gap-1">
            <span className="text-paper-3 text-xs">Lives</span>
            <select className={field} value={c.lives} onChange={(e) => set({ lives: Number(e.target.value) })}>
              {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
        )}
      </div>
      <fieldset>
        <legend className="text-paper-3 text-xs mb-2">Categories</legend>
        <div className="flex flex-wrap gap-2">
          {cats.map((x) => (
            <button key={x.id} type="button" aria-pressed={chosen.has(x.id)} onClick={() => toggle(x.id)}
                    className={`rounded-full border px-3 py-1 text-xs ${chosen.has(x.id) ? "border-brass/70 text-paper" : "border-line text-paper-3"}`}>
              {x.label}
            </button>
          ))}
        </div>
      </fieldset>
      <div className="space-y-1 text-sm">
        <Check checked={c.bonuses} onChange={(v) => set({ bonuses: v })}
               label="Bonuses" hint="Extra points for speed, a run of right answers and no hints" />
        {s.mode === "competitive" && (
          <>
            <Check checked={c.steal} onChange={(v) => set({ steal: v })}
                   label="Steals" hint={`The fastest right answer takes ${Math.round(s.scoring.steal_share * 100)}% of the question's points from each wrong one`} />
            <Check checked={c.sudden_death} onChange={(v) => set({ sudden_death: v })}
                   label="Sudden death" hint="A wrong or missed answer knocks you out; the last player in wins" />
          </>
        )}
      </div>
    </section>
  );
}

function Check({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint: string }) {
  return (
    <label className="flex gap-2 items-start cursor-pointer">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-1 accent-[var(--color-brass)]" />
      <span><span className="text-paper">{label}</span> <span className="text-paper-3 text-xs">· {hint}</span></span>
    </label>
  );
}

/** The pre-game look at what everyone has watched in common. */
function Universe({ code, token, players }: { code: string; token: string; players: string }) {
  const u = useQuery({ queryKey: ["universe", code, players], queryFn: () => api.roomUniverse(code, token) });
  if (u.error) return <ErrorNote error={u.error} />;
  if (!u.data) return <Loading label="Comparing your films" />;
  const d = u.data;
  const solo = d.players.length < 2;
  return (
    <section className="min-w-0 space-y-6">
      <div>
        <h2 className="eyebrow mb-2">Your shared film universe</h2>
        <p className="font-display text-4xl font-light tabular">{d.shared_films.toLocaleString()}
          <span className="text-base text-paper-3 font-sans"> films {solo ? "in your collection" : "everyone has seen"}</span></p>
        <p className="text-xs text-paper-3 mt-1">
          {d.players.map((p) => `${p.display_name} ${p.films.toLocaleString()}`).join(" · ")} · {d.available_questions.toLocaleString()} questions available
        </p>
      </div>
      {d.connections.length > 0 && (
        <ul className="space-y-1 text-sm text-paper-2 border-l-2 border-brass/50 pl-3">
          {d.connections.map((c) => <li key={c}>{c}</li>)}
        </ul>
      )}
      {d.top_rated.length > 0 && (
        <div>
          <h3 className="eyebrow mb-2">Highest rated between you</h3>
          <ul className="grid grid-cols-3 sm:grid-cols-6 gap-2">
            {d.top_rated.map((f) => (
              <li key={f.id} className="text-[0.7rem] text-paper-3">
                <Link to={`/films/${f.id}`} className="block aspect-[2/3] rounded-sm overflow-hidden bg-ink-3 ring-1 ring-line mb-1 hover:ring-brass">
                  {f.poster_path && <img src={posterUrl(f.poster_path, "w185")!} alt={f.title} className="size-full object-cover" />}
                </Link>
                <span className="block truncate text-paper-2">{f.title}</span>
                {f.average.toFixed(1)}★
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="grid sm:grid-cols-2 gap-6">
        <PeopleList title="Directors" people={d.directors} />
        <PeopleList title="Actors" people={d.actors} />
      </div>
      <div className="grid sm:grid-cols-2 gap-6 text-sm">
        <div>
          <h3 className="eyebrow mb-2">Decades</h3>
          <Bars rows={d.decades.map((x) => ({ label: `${x.decade}s`, n: x.films }))} />
        </div>
        <div>
          <h3 className="eyebrow mb-2">Genres</h3>
          <Bars rows={d.genres.map((x) => ({ label: x.name, n: x.films }))} />
        </div>
      </div>
    </section>
  );
}

function PeopleList({ title, people }: { title: string; people: { id: number; name: string; profile_path: string | null; films: number }[] }) {
  if (!people.length) return null;
  return (
    <div>
      <h3 className="eyebrow mb-2">{title}</h3>
      <ul className="space-y-1.5 text-sm">
        {people.map((p) => (
          <li key={p.id} className="flex items-center gap-2">
            <span className="size-6 rounded-full overflow-hidden bg-ink-3 shrink-0">
              {p.profile_path && <img src={profileUrl(p.profile_path, "w45")!} alt="" className="size-full object-cover" />}
            </span>
            <Link to={`/people/${p.id}`} className="flex-1 min-w-0 truncate hover:text-brass">{p.name}</Link>
            <span className="tabular text-paper-3 text-xs">{p.films} films</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Bars({ rows }: { rows: { label: string; n: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.n));
  return (
    <ul className="space-y-1">
      {rows.map((r) => (
        <li key={r.label} className="grid grid-cols-[5.5rem_1fr_2.5rem] items-center gap-2" title={`${r.label}: ${r.n} films`}>
          <span className="truncate text-paper-2">{r.label}</span>
          <span className="h-1.5 rounded-full bg-ink-3 overflow-hidden">
            <span className="block h-full bg-brass rounded-full" style={{ width: `${(r.n / max) * 100}%` }} />
          </span>
          <span className="tabular text-right text-paper-3 text-xs">{r.n}</span>
        </li>
      ))}
    </ul>
  );
}

// --- playing -------------------------------------------------------------------------------

function Countdown({ ms }: { ms: number }) {
  useTick(true, 100);
  return (
    <div className="py-24 text-center" aria-live="polite">
      <p className="eyebrow mb-4">Get ready</p>
      <p className="font-display text-8xl font-light tabular text-brass">{Math.max(1, Math.ceil(ms / 1000))}</p>
    </div>
  );
}

function TimeBar({ ms, total }: { ms: number; total: number }) {
  const share = Math.max(0, Math.min(1, ms / total));
  return (
    <div className="flex items-center gap-3">
      <div className="flex-1 h-1 rounded-full bg-ink-3 overflow-hidden" role="progressbar" aria-label="Time left"
           aria-valuemin={0} aria-valuemax={Math.round(total / 1000)} aria-valuenow={Math.round(ms / 1000)}>
        <div className={`h-full rounded-full transition-[width] duration-200 ease-linear ${share < 0.25 ? "bg-bad" : "bg-brass"}`}
             style={{ width: `${share * 100}%` }} />
      </div>
      <span className={`tabular text-sm w-8 text-right ${share < 0.25 ? "text-bad" : "text-paper-2"}`}>{Math.ceil(Math.max(0, ms) / 1000)}</span>
    </div>
  );
}

function Play({ s, send, remaining }: { s: RoomState; send: Send; remaining: (d?: number) => number }) {
  useTick(true, 200);
  const q = s.question!;
  return (
    <div className="grid lg:grid-cols-[1fr_16rem] gap-10 max-w-6xl">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs mb-3">
          <span className="tabular text-paper-3">Question {s.position + 1} of {s.total}</span>
          <span className="text-paper-3">·</span>
          <span className="text-paper-2">{q.category_label}</span>
          <span className="rounded-full border border-line px-2 py-0.5 uppercase tracking-wider text-[0.65rem] text-paper-2">{q.difficulty}</span>
          <span className="ml-auto tabular text-brass">{q.points} pts</span>
        </div>
        {s.phase === "question"
          ? <>
              <TimeBar ms={remaining(s.deadline)} total={s.config.time_limit * 1000} />
              <Asking key={`${s.code}-${s.position}`} s={s} q={q} send={send} />
            </>
          : <Revealing s={s} q={q} send={send} ms={remaining(s.deadline)} />}
      </div>
      <Scoreboard s={s} />
    </div>
  );
}

function Asking({ s, q, send }: { s: RoomState; q: QuizQuestion; send: Send }) {
  const [response, setResponse] = useState<QuizResponse | null>(() => initialResponse(q));
  const me = s.players.find((p) => p.user_id === s.you);
  const hints = s.hints ?? [];
  const sent = s.my_answer;
  const out = me && me.eliminated_at !== null;
  const watching = !me?.in_game || me.left;
  const locked = !!sent || !!out || watching;
  const eliminated = useMemo(() => new Set(hints.flatMap((h) => h.eliminate ?? [])), [hints]);
  const waitingFor = s.players.filter((p) => p.in_game && !p.left && p.eliminated_at === null && p.connected && !p.answered);
  const penalty = Math.min(hints.length * 0.25, 0.75);

  return (
    <article className="mt-5">
      <h2 className="font-display text-2xl sm:text-3xl font-light leading-snug">{q.prompt}</h2>
      <QuestionMedia q={q} revealed={false} />
      <form className="mt-6" onSubmit={(e) => {
        e.preventDefault();
        if (!locked && ready(q, response)) send({ type: "answer", position: s.position, response });
      }}>
        <AnswerInput q={q} response={sent?.response ?? response} onChange={setResponse} eliminated={eliminated} locked={locked} />
        {hints.length > 0 && (
          <ul className="mt-5 space-y-1 border-l-2 border-brass/50 pl-3 text-sm text-paper-2">
            {hints.map((h, i) => <li key={i}><span className="text-paper-3">Hint {i + 1}:</span> {h.text}</li>)}
          </ul>
        )}
        <div className="mt-6 flex flex-wrap items-center gap-3" aria-live="polite">
          {!locked && (
            <>
              <Button type="submit" disabled={!ready(q, response)}>Answer</Button>
              {hints.length < q.hint_count && (
                <Button type="button" variant="ghost" onClick={() => send({ type: "hint", position: s.position })}>
                  Hint ({hints.length + 1}/{q.hint_count}) · −25%
                </Button>
              )}
              {penalty > 0 && <span className="text-xs text-paper-3">Worth {Math.round(q.points * (1 - penalty))} pts now</span>}
            </>
          )}
          {sent && s.mode === "head_to_head" && sent.correct === false && (
            <p className="text-sm text-bad">Not right, and you're locked out of this one. Your opponent can still answer.</p>
          )}
          {sent && !(s.mode === "head_to_head" && sent.correct === false) && (
            <p className="text-sm text-paper-2">
              Answer in after {seconds(sent.response_ms)}.
              {waitingFor.length > 0 && ` Waiting for ${waitingFor.map((p) => p.name).join(", ")}…`}
            </p>
          )}
          {out && <p className="text-sm text-paper-3">You're out of this game. Watch the others finish.</p>}
          {watching && !out && <p className="text-sm text-paper-3">You're watching this game.</p>}
        </div>
      </form>
    </article>
  );
}

function Revealing({ s, q, send, ms }: { s: RoomState; q: QuizQuestion; send: Send; ms: number }) {
  const r = s.reveal!;
  const host = s.host_user_id === s.you;
  const mine = r.results.find((x) => x.user_id === s.you);
  const response = s.my_answer?.response ?? initialResponse(q);
  const names = Object.fromEntries(s.players.map((p) => [p.user_id, p.name]));
  const review = q as unknown as ReviewedQuestion;
  const last = s.position >= s.total - 1;

  let headline: string;
  if (s.mode === "cooperative") headline = r.team_correct ? "The team got it" : "The team missed it";
  else if (s.mode === "head_to_head") headline = r.first_correct ? `${names[r.first_correct]} got there first` : "Nobody got it";
  else headline = mine ? (mine.correct ? "Correct" : mine.credit > 0 ? "Partly right" : "Not quite") : "Time's up";
  const tone = (s.mode === "cooperative" ? r.team_correct : s.mode === "head_to_head" ? r.first_correct === s.you : mine?.correct)
    ? "text-ok" : "text-paper";

  return (
    <article className="mt-5" aria-live="polite">
      <h2 className="font-display text-2xl sm:text-3xl font-light leading-snug">{q.prompt}</h2>
      <QuestionMedia q={q} revealed />
      <div className="mt-6">
        <AnswerInput q={q} response={response} onChange={() => {}} eliminated={new Set()} result={r} />
      </div>
      <p className={`mt-6 font-display text-2xl ${tone}`}>{headline}</p>
      {q.question_type !== "ordering" && q.question_type !== "matching" && (
        <p className="mt-1 text-sm">Answer: <span className="text-paper">{r.correct_text}</span></p>
      )}
      <p className="mt-3 text-paper-2">{r.explanation}</p>
      {r.extra_info && <p className="mt-2 text-sm text-paper-3">{r.extra_info}</p>}
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-paper-3">
        {r.films.map((f) => <Link key={f.id} to={`/films/${f.id}`} className="hover:text-brass">{f.title} ({f.year})</Link>)}
        {r.sources.map((src, i) => src.url && (
          <a key={i} href={src.url} target="_blank" rel="noreferrer" className="hover:text-brass">Source: {src.description} ↗</a>
        ))}
      </div>

      <table className="mt-6 w-full text-sm">
        <caption className="eyebrow text-left mb-2">Answers</caption>
        <tbody>
          {r.results.map((x) => (
            <tr key={x.user_id} className="border-t border-line align-top">
              <td className="py-2 pr-3 whitespace-nowrap">
                <span className={x.correct ? "text-ok" : x.credit > 0 ? "text-warn" : "text-bad"}>{x.correct ? "✓" : x.credit > 0 ? "½" : "✗"}</span>{" "}
                {x.name}
              </td>
              <td className="py-2 pr-3 text-paper-2 break-words">{responseText(review, x.response)}</td>
              <td className="py-2 pr-3 text-paper-3 tabular whitespace-nowrap">{seconds(x.response_ms)}</td>
              <td className="py-2 text-right whitespace-nowrap">
                <span className="tabular text-brass">{x.points > 0 ? `+${x.points}` : x.points}</span>
                {Object.keys(x.breakdown).length > 1 && (
                  <span className="block text-[0.7rem] text-paper-3"><BreakdownLine parts={x.breakdown} /></span>
                )}
              </td>
            </tr>
          ))}
          {r.missed.map((n) => (
            <tr key={n} className="border-t border-line"><td className="py-2 text-paper-3" colSpan={4}>– {n} didn't answer</td></tr>
          ))}
        </tbody>
      </table>
      {r.steals.map((st, i) => (
        <p key={i} className="mt-2 text-sm text-brass">{names[st.to]} stole {st.points} points from {names[st.from]}.</p>
      ))}
      {r.eliminated.length > 0 && (
        <p className="mt-2 text-sm text-bad">Out: {r.eliminated.map((u) => names[u]).join(", ")}.</p>
      )}
      {s.mode === "cooperative" && !r.team_correct && <p className="mt-2 text-sm text-bad">The team loses a life.</p>}

      <div className="mt-6 flex items-center gap-4">
        {host && <Button onClick={() => send({ type: "next" })} autoFocus>{last ? "See results" : "Next question"}</Button>}
        <span className="text-xs text-paper-3 tabular">
          {s.paused ? "Paused until a player reconnects" : `${last ? "Results" : "Next question"} in ${Math.max(0, Math.ceil(ms / 1000))}s`}
        </span>
      </div>
    </article>
  );
}

function Scoreboard({ s }: { s: RoomState }) {
  const ps = s.players.filter((p) => p.in_game).sort((a, b) =>
    Number(a.eliminated_at !== null) - Number(b.eliminated_at !== null) || b.score - a.score);
  return (
    <aside className="lg:border-l lg:border-line lg:pl-6 space-y-6">
      {s.team && (
        <div>
          <p className="eyebrow mb-1">Team</p>
          <p className="font-display text-4xl font-light tabular">{s.team.score.toLocaleString()}</p>
          <p className="text-lg tracking-widest mt-1" aria-label={`${s.team.lives} of ${s.team.lives_max} lives left`}>
            {Array.from({ length: s.team.lives_max }, (_, i) => (
              <span key={i} className={i < s.team!.lives ? "text-bad" : "text-paper-3/30"}>♥</span>
            ))}
          </p>
          {s.team.streak >= 2 && <p className="text-xs text-brass mt-1">{s.team.streak} in a row</p>}
        </div>
      )}
      <div>
        <p className="eyebrow mb-2">{s.mode === "cooperative" ? "Players" : "Scores"}</p>
        <ol className="space-y-2 text-sm">
          {ps.map((p) => <ScoreRow key={p.user_id} p={p} s={s} />)}
        </ol>
      </div>
    </aside>
  );
}

function ScoreRow({ p, s }: { p: RoomPlayer; s: RoomState }) {
  const out = p.eliminated_at !== null;
  return (
    <li className={`flex items-center gap-2 ${out || p.left ? "opacity-50" : ""}`}>
      <span className={`size-2 rounded-full shrink-0 ${p.connected ? "bg-ok" : "bg-paper-3/40"}`}
            aria-label={p.connected ? "connected" : "disconnected"} />
      <span className={`flex-1 min-w-0 truncate ${out ? "line-through" : ""} ${p.user_id === s.you ? "text-paper" : "text-paper-2"}`}>
        {p.name}{p.left ? " (left)" : !p.connected ? " (away)" : ""}
      </span>
      {s.phase === "question" && !out && !p.left && (
        <span className={`text-xs ${p.answered ? "text-ok" : "text-paper-3"}`}>{p.answered ? "answered" : "…"}</span>
      )}
      <span className="tabular text-brass">{p.score.toLocaleString()}</span>
    </li>
  );
}

// --- the end -------------------------------------------------------------------------------

function Finished({ s }: { s: RoomState }) {
  const f = s.finished!;
  const coop = s.mode === "cooperative";
  const won = coop ? f.lives_left !== null && f.lives_left > 0 && f.reason === "completed" : f.standings[0]?.user_id === s.you;
  const me = f.standings.find((x) => x.user_id === s.you);
  return (
    <div className="max-w-3xl">
      <PageTitle eyebrow={`${MODE_LABEL[s.mode]} · ${END_REASON[f.reason] ?? f.reason}`}>
        {coop ? (won ? "The team made it" : "Game over")
          : f.standings.filter((x) => x.rank === 1).length > 1 ? "A tie at the top"
          : won ? "You win" : `${f.standings[0]?.name ?? "Nobody"} wins`}
      </PageTitle>
      {coop && f.team_score !== null && (
        <p className="mb-8 text-paper-2">Team score <span className="font-display text-3xl text-brass tabular">{f.team_score.toLocaleString()}</span>
          {f.lives_left !== null && ` · ${Math.max(0, f.lives_left)} ${f.lives_left === 1 ? "life" : "lives"} left`}</p>
      )}
      <ol className="divide-y divide-line border-y border-line">
        {f.standings.map((x) => (
          <li key={x.user_id} className="py-3 flex items-center gap-4">
            <span className="font-display text-2xl w-8 text-paper-3 tabular">{coop ? "" : x.rank}</span>
            <span className="flex-1 min-w-0">
              <span className={x.user_id === s.you ? "text-paper" : "text-paper-2"}>{x.name}</span>
              <span className="block text-xs text-paper-3">
                {x.correct} right
                {x.eliminated_at !== null && ` · out on question ${x.eliminated_at + 1}`}
                {x.left && " · left early"}
              </span>
            </span>
            <span className="tabular text-brass text-lg">{x.score.toLocaleString()}</span>
          </li>
        ))}
      </ol>
      <div className="mt-8 flex flex-wrap gap-3">
        {me && <Link to={`/games/${me.game_id}`}><Button>Your answers and sources</Button></Link>}
        <Link to="/rooms"><Button variant="ghost">New room</Button></Link>
        <Link to="/stats"><Button variant="quiet">Your stats →</Button></Link>
      </div>
    </div>
  );
}

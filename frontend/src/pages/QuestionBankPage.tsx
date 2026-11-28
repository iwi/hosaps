import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import AIQuestionsPanel from "../components/AIQuestionsPanel";
import { Button, ErrorNote, Loading, PageTitle, Stat } from "../components/ui";
import { api, type BankItem } from "../lib/api";

const STATUSES = ["", "verified", "approved", "needs_review", "flagged", "retired"];
const STATUS_TONE: Record<string, string> = {
  verified: "text-ok", approved: "text-ok", needs_review: "text-warn", flagged: "text-bad", retired: "text-paper-3",
};

function Detail({ id }: { id: number }) {
  const qc = useQueryClient();
  const { data: q, error } = useQuery({ queryKey: ["question", id], queryFn: () => api.question(id) });
  const review = useMutation({
    mutationFn: (action: "approve" | "retire") => api.reviewQuestion(id, { action }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["question", id] });
      qc.invalidateQueries({ queryKey: ["bank"] });
      qc.invalidateQueries({ queryKey: ["bank-stats"] });
    },
  });
  if (error) return <ErrorNote error={error} />;
  if (!q) return <Loading />;
  const options = q.payload.options ?? q.payload.items ?? q.payload.left ?? [];
  return (
    <div className="mt-3 grid sm:grid-cols-2 gap-x-8 gap-y-4 text-sm bg-ink-2 border border-line rounded-sm p-4">
      <div className="space-y-2">
        <p><span className="text-paper-3">Answer:</span> {q.correct_text}</p>
        {options.length > 0 && <p className="text-paper-3">Shown: {options.map((o) => o.text).join(" · ")}</p>}
        {q.answers.filter((a) => a.kind === "accepted").length > 0 && (
          <p className="text-paper-3">Also accepted: {q.answers.filter((a) => a.kind === "accepted").map((a) => a.answer_text).join(", ")}</p>
        )}
        <p className="text-paper-2">{q.explanation}</p>
        {q.extra_info && <p className="text-paper-3">{q.extra_info}</p>}
        <p className="text-paper-3">Hints: {q.hints.map((h) => h.text).join(" / ") || "none"}</p>
      </div>
      <div className="space-y-2">
        <p className="text-paper-3">Confidence {Math.round(q.confidence * 100)}% · verified {q.last_verified_at.slice(0, 10)}</p>
        {q.verification_note && <p className="text-paper-3">{q.verification_note}</p>}
        <p className="text-paper-3">
          Films: {q.films.map((f, i) => <span key={f.id}>{i > 0 && ", "}<Link to={`/films/${f.id}`} className="hover:text-brass">{f.title}</Link></span>)}
        </p>
        <ul className="text-paper-3">
          {q.sources.map((s, i) => (
            <li key={i}>{s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="hover:text-brass">{s.description} ↗</a> : s.description}</li>
          ))}
        </ul>
        <details className="text-xs text-paper-3">
          <summary className="cursor-pointer hover:text-brass">Evidence ({q.evidence.length})</summary>
          <pre className="mt-2 whitespace-pre-wrap break-all">{q.evidence.map((e) => JSON.stringify(e)).join("\n")}</pre>
        </details>
        {q.flags.length > 0 && (
          <ul className="text-xs">
            {q.flags.map((f, i) => (
              <li key={i} className={f.resolved_at ? "text-paper-3" : "text-bad"}>
                Flagged {f.reason.replace("_", " ")}{f.note ? `: “${f.note}”` : ""}{f.resolution ? ` → ${f.resolution}` : ""}
              </li>
            ))}
          </ul>
        )}
        <div className="flex gap-2 pt-2">
          {q.verification_status !== "approved" && <Button variant="ghost" className="!py-1" onClick={() => review.mutate("approve")}>Approve</Button>}
          {q.verification_status !== "retired" && <Button variant="ghost" className="!py-1" onClick={() => review.mutate("retire")}>Retire</Button>}
        </div>
      </div>
    </div>
  );
}

function Row({ item }: { item: BankItem }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="py-3">
      <button onClick={() => setOpen((v) => !v)} className="w-full text-left flex gap-3 items-start group" aria-expanded={open}>
        <span className={`text-[0.65rem] uppercase tracking-wider w-24 shrink-0 mt-1 ${STATUS_TONE[item.verification_status] ?? ""}`}>
          {item.verification_status.replace("_", " ")}
        </span>
        <span className="flex-1 min-w-0">
          <span className="text-sm text-paper group-hover:text-brass">{item.prompt}</span>
          <span className="block text-xs text-paper-3 mt-0.5">
            {item.template.replace(/_/g, " ")} · {item.difficulty} · {Math.round(item.confidence * 100)}%
            {item.times_used > 0 && ` · ${item.times_correct}/${item.times_used} right`}
            {item.open_flags > 0 && <span className="text-bad"> · {item.open_flags} open flag{item.open_flags > 1 ? "s" : ""}</span>}
          </span>
        </span>
      </button>
      {open && <Detail id={item.id} />}
    </li>
  );
}

export default function QuestionBankPage() {
  const qc = useQueryClient();
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const stats = useQuery({
    queryKey: ["bank-stats"], queryFn: () => api.bankStats(),
    refetchInterval: (query) => (query.state.data?.generator.running ? 3000 : false),
  });
  const config = useQuery({ queryKey: ["quiz-config"], queryFn: api.quizConfig });
  const list = useQuery({
    queryKey: ["bank", status, category, q, page],
    queryFn: () => api.questionBank({ status, category, q, limit: 50, offset: page * 50 }),
  });
  const regenerate = useMutation({
    mutationFn: api.generateQuestions,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["bank-stats"] }),
  });
  const s = stats.data;

  return (
    <div className="rise">
      <PageTitle eyebrow="Generated from verified metadata" aside={
        <Button variant="ghost" onClick={() => regenerate.mutate()} disabled={s?.generator.running || regenerate.isPending}>
          {s?.generator.running ? "Generating…" : "Re-verify and generate"}
        </Button>
      }>Question bank</PageTitle>
      {s && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-6 mb-10">
          <Stat label="Questions" value={s.total.toLocaleString()} hint={`${Object.keys(s.by_template).length} templates`} />
          <Stat label="Playable" value={((s.by_status.verified ?? 0) + (s.by_status.approved ?? 0)).toLocaleString()} hint="verified or approved" />
          <Stat label="Need review" value={(s.by_status.needs_review ?? 0).toLocaleString()} hint="below the confidence bar" />
          <Stat label="Flagged" value={(s.by_status.flagged ?? 0).toLocaleString()} hint={`${s.by_status.retired ?? 0} retired`} />
        </div>
      )}
      {s?.generator.last_error && <ErrorNote error={s.generator.last_error} />}
      <AIQuestionsPanel />

      <div className="flex flex-wrap gap-3 mb-4">
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(0); }} aria-label="Status"
                className="bg-ink border border-line rounded-sm px-2 py-1.5 text-sm">
          {STATUSES.map((x) => <option key={x} value={x}>{x ? x.replace("_", " ") : "Any status"}</option>)}
        </select>
        <select value={category} onChange={(e) => { setCategory(e.target.value); setPage(0); }} aria-label="Category"
                className="bg-ink border border-line rounded-sm px-2 py-1.5 text-sm">
          <option value="">Any category</option>
          {config.data?.categories.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
        <input value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} placeholder="Search questions" aria-label="Search questions"
               className="flex-1 min-w-40 bg-ink border border-line rounded-sm px-3 py-1.5 text-sm focus:border-brass outline-none" />
      </div>

      {list.isLoading ? <Loading /> : list.error ? <ErrorNote error={list.error} /> : (
        <>
          <p className="text-xs text-paper-3 mb-2">{list.data!.total.toLocaleString()} questions</p>
          <ul className="divide-y divide-line border-y border-line">
            {list.data!.items.map((item) => <Row key={item.id} item={item} />)}
          </ul>
          <div className="flex justify-between mt-4 text-sm">
            <button disabled={page === 0} onClick={() => setPage(page - 1)} className="text-paper-3 hover:text-paper disabled:opacity-30">← Previous</button>
            <button disabled={(page + 1) * 50 >= list.data!.total} onClick={() => setPage(page + 1)} className="text-paper-3 hover:text-paper disabled:opacity-30">Next →</button>
          </div>
        </>
      )}
    </div>
  );
}

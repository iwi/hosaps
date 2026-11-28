import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router";
import { Button, ErrorNote, PageTitle } from "../components/ui";
import { api, type ImportReport } from "../lib/api";
import { formatDate } from "../lib/format";
import { usePlayer } from "../lib/player";

export default function ImportPage() {
  const { playerId } = usePlayer();
  const qc = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [report, setReport] = useState<ImportReport | null>(null);
  const history = useQuery({ queryKey: ["imports", playerId], queryFn: () => api.imports(playerId!) });
  const upload = useMutation({
    mutationFn: (files: File[]) => api.upload(playerId!, files),
    onSuccess: (r) => {
      setReport(r);
      for (const key of ["imports", "profile", "collection", "matching", "players"]) qc.invalidateQueries({ queryKey: [key] });
    },
  });

  const send = (list: FileList | null) => {
    const files = Array.from(list ?? []).filter((f) => /\.(zip|csv)$/i.test(f.name));
    if (files.length) upload.mutate(files);
  };

  return (
    <div className="grid lg:grid-cols-[1fr_20rem] gap-10 rise">
      <div className="min-w-0">
        <PageTitle eyebrow="Letterboxd">Import your viewing history</PageTitle>

        <div
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => { e.preventDefault(); setDragging(false); send(e.dataTransfer.files); }}
          className={`border border-dashed rounded-sm p-10 text-center transition-colors ${dragging ? "border-brass bg-brass/5" : "border-line bg-ink-2"}`}
        >
          <p className="font-display text-xl font-light">Drop your Letterboxd export here</p>
          <p className="text-sm text-paper-3 mt-2">The .zip file, or the CSV files inside it</p>
          <input
            ref={fileInput}
            type="file"
            accept=".zip,.csv"
            multiple
            className="sr-only"
            onChange={(e) => { send(e.target.files); e.target.value = ""; }}
          />
          <Button className="mt-6" onClick={() => fileInput.current?.click()} disabled={upload.isPending}>
            {upload.isPending ? "Importing…" : "Choose files"}
          </Button>
        </div>
        <div className="mt-4"><ErrorNote error={upload.error} /></div>

        {report && <ImportResult report={report} />}
      </div>

      <aside className="space-y-8 text-sm">
        <section>
          <h2 className="eyebrow mb-3">How to export</h2>
          <ol className="list-decimal list-inside space-y-2 text-paper-2">
            <li>Sign in at letterboxd.com</li>
            <li>Go to <span className="text-paper">Settings → Data</span></li>
            <li>Choose <span className="text-paper">Export your data</span> and download the .zip</li>
            <li>Drop it here. You can re-import any time: nothing is duplicated, and nothing you imported before is lost.</li>
          </ol>
        </section>
        <section>
          <h2 className="eyebrow mb-3">What Hosaps reads</h2>
          <p className="text-paper-2">Watched films, diary entries (watch dates and rewatches), ratings, reviews and likes. Your watchlist, lists and deleted entries are ignored.</p>
        </section>
        {history.data && history.data.length > 0 && (
          <section>
            <h2 className="eyebrow mb-3">Previous imports</h2>
            <ul className="space-y-2">
              {history.data.map((h) => (
                <li key={h.id}>
                  <button onClick={() => api.importReport(h.id).then(setReport)} className="w-full text-left flex justify-between gap-2 text-paper-2 hover:text-paper">
                    <span>{formatDate(h.started_at.slice(0, 10))}</span>
                    <span className={h.status === "failed" ? "text-bad" : "text-paper-3"}>
                      {h.status === "failed" ? "failed" : `${h.summary?.films_in_export ?? 0} films`}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>
    </div>
  );
}

function ImportResult({ report }: { report: ImportReport }) {
  const s = report.summary;
  if (report.status === "failed" || !s) {
    return <div className="mt-8"><ErrorNote error={report.error ?? "Import failed"} /></div>;
  }
  const rows: [string, number, string?][] = [
    ["Films in export", s.films_in_export],
    ["New to your collection", s.added_to_collection, `${s.already_in_collection} already there`],
    ["New to the Hosaps film database", s.new_films, `${s.existing_films} already known`],
    ["Ratings", s.ratings],
    ["Diary entries", s.diary_entries_new, s.diary_entries_updated ? `${s.diary_entries_updated} updated` : undefined],
    ["Reviews", s.reviews_new, s.reviews_updated ? `${s.reviews_updated} updated` : undefined],
    ["Liked", s.liked],
  ];
  const problems = report.issues.filter((i) => i.severity !== "info");
  const needsReview = (report.match_counts.ambiguous ?? 0) + (report.match_counts.unmatched ?? 0);
  return (
    <section className="mt-10 rise" aria-live="polite">
      <p className="eyebrow mb-2">Import #{report.id} · {s.letterboxd_username ? `@${s.letterboxd_username}` : "Letterboxd"}</p>
      <h2 className="font-display text-2xl font-light mb-6">
        {s.errors ? "Imported, with some problems" : "Import complete"}
      </h2>
      <dl className="divide-y divide-line border-y border-line">
        {rows.map(([label, n, hint]) => (
          <div key={label} className="flex items-baseline justify-between py-2.5 gap-4">
            <dt className="text-paper-2 text-sm">{label}</dt>
            <dd className="text-right">
              <span className="tabular text-paper">{n.toLocaleString()}</span>
              {hint && <span className="block text-xs text-paper-3">{hint}</span>}
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-paper-2 mt-6">
        Films are now being matched to TMDB in the background.{" "}
        {needsReview > 0 && <><Link to="/review" className="text-brass">{needsReview} need your help</Link>. </>}
        <Link to="/films" className="text-brass hover:text-brass-2">Browse your films →</Link>
      </p>
      {problems.length > 0 && (
        <div className="mt-8">
          <h3 className="eyebrow mb-3">{s.errors} errors · {s.warnings} warnings</h3>
          <div className="overflow-x-auto border border-line rounded-sm">
            <table className="w-full text-sm">
              <thead className="text-left text-paper-3 bg-ink-2">
                <tr><th className="px-3 py-2 font-medium">File</th><th className="px-3 py-2 font-medium">Row</th><th className="px-3 py-2 font-medium">Problem</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {problems.slice(0, 200).map((i, n) => (
                  <tr key={n}>
                    <td className="px-3 py-2 text-paper-3 whitespace-nowrap">{i.file}</td>
                    <td className="px-3 py-2 text-paper-3 tabular">{i.row_number ?? "—"}</td>
                    <td className={`px-3 py-2 ${i.severity === "error" ? "text-bad" : "text-warn"}`}>
                      {i.message}
                      {i.raw?.Name && <span className="text-paper-3"> — {i.raw.Name}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}

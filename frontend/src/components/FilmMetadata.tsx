import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, posterUrl, profileUrl, type CreditRow, type FactRow, type FilmMetadata as Meta } from "../lib/api";
import { formatDate } from "../lib/format";
import { ErrorNote } from "./ui";

const SOURCE: Record<string, { short: string; name: string }> = {
  tmdb: { short: "TMDB", name: "TMDB" },
  wikidata: { short: "WD", name: "Wikidata" },
};

const JOB_LABEL: Record<string, string> = {
  "Director of Photography": "Cinematography",
  "Original Music Composer": "Music",
  Novel: "Novel",
};

/** Fact rows, grouped into labelled sections. Order here is display order. */
const SECTIONS: { title: string; rows: [string, string][] }[] = [
  {
    title: "Details",
    rows: [
      ["release_date", "Released"], ["last_air_date", "Last aired"], ["runtime", "Runtime"],
      ["tv_type", "Format"], ["number_of_episodes", "Episodes"], ["episode_runtime", "Episode length"],
      ["genre", "Genres"], ["country", "Countries"], ["language", "Languages"],
      ["production_company", "Production"], ["network", "Network"],
      ["budget", "Budget"], ["box_office", "Box office"],
    ],
  },
  { title: "Technical", rows: [["aspect_ratio", "Aspect ratio"], ["color", "Colour"], ["film_format", "Film format"]] },
  { title: "Places", rows: [["filming_location", "Filmed in"], ["narrative_location", "Set in"]] },
  {
    title: "Story",
    rows: [["tagline", "Tagline"], ["based_on", "Based on"], ["series", "Series"], ["follows", "Follows"], ["followed_by", "Followed by"]],
  },
];

function SourceTag({ fact }: { fact: FactRow }) {
  const s = SOURCE[fact.source] ?? { short: fact.source, name: fact.source };
  const title = `From ${s.name} · confidence ${Math.round(fact.confidence * 100)}%`;
  const cls = "ml-1 align-super text-[0.6rem] tracking-wider text-paper-3 hover:text-brass";
  return fact.source_url ? (
    <a href={fact.source_url} target="_blank" rel="noreferrer" title={title} className={cls}>{s.short}</a>
  ) : (
    <span title={title} className={cls}>{s.short}</span>
  );
}

/** Same value from several sources → one entry with every source tag. */
function merge(facts: FactRow[]): { text: string; facts: FactRow[] }[] {
  const out = new Map<string, { text: string; facts: FactRow[] }>();
  for (const f of facts) {
    const text = f.value_date && f.value_text === f.value_date ? formatDate(f.value_date) : f.value_text;
    const extra = [f.qualifiers.place, f.qualifiers.year]
      .filter((q) => q !== undefined && !text.includes(String(q)))
      .join(", ");
    const label = extra ? `${text} (${extra})` : text;
    const key = label.toLowerCase();
    if (out.has(key)) out.get(key)!.facts.push(f);
    else out.set(key, { text: label, facts: [f] });
  }
  return [...out.values()];
}

function PersonName({ p }: { p: { person_id: number; name: string } }) {
  return <Link to={`/people/${p.person_id}`} className="text-paper hover:text-brass">{p.name}</Link>;
}

function CastGrid({ cast }: { cast: CreditRow[] }) {
  const [all, setAll] = useState(false);
  const shown = all ? cast : cast.slice(0, 12);
  return (
    <>
      <ul className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-x-6 gap-y-3">
        {shown.map((c) => (
          <li key={c.person_id} className="flex items-center gap-3 min-w-0">
            <div className="size-10 shrink-0 rounded-full overflow-hidden bg-ink-3 ring-1 ring-line">
              {c.profile_path && <img src={profileUrl(c.profile_path, "w185")!} alt="" loading="lazy" className="size-full object-cover" />}
            </div>
            <div className="min-w-0 text-sm">
              <p className="truncate"><PersonName p={c} /></p>
              {c.character && (
                <p className="text-xs text-paper-3 truncate">
                  {c.character}{c.episode_count ? ` · ${c.episode_count} ep.` : ""}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
      {cast.length > 12 && (
        <button onClick={() => setAll((v) => !v)} className="mt-4 text-xs text-paper-3 hover:text-brass">
          {all ? "Show fewer" : `Show all ${cast.length}`}
        </button>
      )}
    </>
  );
}

function FullCrew({ crew }: { crew: CreditRow[] }) {
  const byDept = new Map<string, CreditRow[]>();
  for (const c of crew) {
    const d = c.department ?? "Other";
    byDept.set(d, [...(byDept.get(d) ?? []), c]);
  }
  return (
    <details className="mt-6 group">
      <summary className="cursor-pointer text-xs text-paper-3 hover:text-brass list-none">
        <span className="group-open:hidden">Full crew ({crew.length})</span>
        <span className="hidden group-open:inline">Hide full crew</span>
      </summary>
      <div className="mt-4 grid sm:grid-cols-2 gap-x-8 gap-y-6">
        {[...byDept.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([dept, rows]) => (
          <div key={dept}>
            <h4 className="eyebrow mb-2">{dept}</h4>
            <ul className="space-y-1 text-sm">
              {rows.map((c, i) => (
                <li key={i} className="flex justify-between gap-4">
                  <PersonName p={c} />
                  <span className="text-paper-3 text-xs text-right">{c.job}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </details>
  );
}

function FactSections({ facts }: { facts: Meta["facts"] }) {
  return (
    <div className="grid sm:grid-cols-2 gap-x-10 gap-y-8">
      {SECTIONS.map((section) => {
        const rows = section.rows.filter(([type]) => facts[type]?.length);
        if (!rows.length) return null;
        return (
          <div key={section.title}>
            <h3 className="eyebrow mb-3">{section.title}</h3>
            <dl className="grid grid-cols-[7.5rem_1fr] gap-x-4 gap-y-2 text-sm">
              {rows.map(([type, label]) => (
                <div key={type} className="contents">
                  <dt className="text-paper-3">{label}</dt>
                  <dd className="text-paper-2 min-w-0">
                    {merge(facts[type]).map((v, i, arr) => (
                      <span key={v.text}>
                        {type === "tagline" ? <em className="font-display">“{v.text}”</em> : v.text}
                        {v.facts.map((f) => <SourceTag key={f.source} fact={f} />)}
                        {i < arr.length - 1 ? ", " : ""}
                      </span>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        );
      })}
    </div>
  );
}

function Awards({ facts }: { facts: Meta["facts"] }) {
  const wins = facts.award ?? [];
  const noms = facts.nomination ?? [];
  if (!wins.length && !noms.length) return null;
  const list = (rows: FactRow[]) => (
    <ul className="space-y-1.5 text-sm">
      {merge(rows).map((v) => (
        <li key={v.text} className="text-paper-2">
          {v.text}
          {v.facts[0].qualifiers.for_work && <span className="text-paper-3"> · {v.facts[0].qualifiers.for_work}</span>}
          {v.facts.map((f) => <SourceTag key={f.source} fact={f} />)}
        </li>
      ))}
    </ul>
  );
  return (
    <div>
      <h3 className="eyebrow mb-3">Awards</h3>
      {wins.length > 0 ? list(wins) : <p className="text-sm text-paper-3">No wins recorded.</p>}
      {noms.length > 0 && (
        <details className="mt-3">
          <summary className="cursor-pointer text-xs text-paper-3 hover:text-brass">
            {noms.length} nomination{noms.length === 1 ? "" : "s"}
          </summary>
          <div className="mt-2">{list(noms)}</div>
        </details>
      )}
    </div>
  );
}

export default function FilmMetadata({ filmId, matched }: { filmId: number; matched: boolean }) {
  const qc = useQueryClient();
  const { data: m, error } = useQuery({
    queryKey: ["metadata", filmId],
    queryFn: () => api.metadata(filmId),
    enabled: matched,
    // Poll while this film's details haven't arrived yet.
    refetchInterval: (q) => (q.state.data && q.state.data.enrichment.length === 0 ? 4000 : false),
  });
  const refresh = useMutation({
    mutationFn: () => api.refreshMetadata(filmId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["metadata", filmId] });
      qc.invalidateQueries({ queryKey: ["enrichment"] });
    },
  });
  if (!matched) return null;
  if (error) return <div className="mt-12"><ErrorNote error={error} /></div>;
  if (!m) return null;

  const tmdb = m.enrichment.find((e) => e.source === "tmdb");
  if (!tmdb) {
    return <p className="mt-12 text-sm text-paper-3 animate-pulse">Fetching cast, crew and details…</p>;
  }
  const keywords = m.facts.keyword ?? [];
  const stills = m.images.stills.slice(0, 9);

  return (
    <div className="mt-12 space-y-12">
      {tmdb.status !== "done" && (
        <p className="text-sm text-paper-3">TMDB details aren't available for this film{tmdb.error ? ` (${tmdb.error})` : ""}.</p>
      )}

      {(m.key_crew.length > 0 || m.cast.length > 0) && (
        <section>
          <h2 className="font-display text-2xl font-light mb-6">Cast &amp; crew</h2>
          {m.key_crew.length > 0 && (
            <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-x-8 gap-y-4 mb-8">
              {m.key_crew.map(({ job, people }) => (
                <div key={job}>
                  <dt className="eyebrow">{JOB_LABEL[job] ?? job}</dt>
                  <dd className="mt-1 text-sm">
                    {people.slice(0, 6).map((p, i) => (
                      <span key={p.person_id}>{i > 0 && ", "}<PersonName p={p} /></span>
                    ))}
                    {people.length > 6 && <span className="text-paper-3"> +{people.length - 6}</span>}
                  </dd>
                </div>
              ))}
            </dl>
          )}
          {m.cast.length > 0 && <CastGrid cast={m.cast} />}
          {m.crew.length > 0 && <FullCrew crew={m.crew} />}
        </section>
      )}

      {Object.keys(m.facts).length > 0 && (
        <section className="space-y-8">
          <h2 className="font-display text-2xl font-light">About the film</h2>
          <FactSections facts={m.facts} />
          <Awards facts={m.facts} />
          {keywords.length > 0 && (
            <div>
              <h3 className="eyebrow mb-3">Keywords</h3>
              <ul className="flex flex-wrap gap-1.5">
                {keywords.slice(0, 30).map((k) => (
                  <li key={k.value_text} className="text-xs text-paper-2 border border-line rounded-full px-2 py-0.5">{k.value_text}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {stills.length > 0 && (
        <section>
          <h2 className="font-display text-2xl font-light mb-4">Stills</h2>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {stills.map((s) => (
              <a key={s.file_path} href={posterUrl(s.file_path, "w1280")!} target="_blank" rel="noreferrer"
                 className="block aspect-video overflow-hidden rounded-sm bg-ink-3 ring-1 ring-line/80 hover:ring-brass/60">
                <img src={posterUrl(s.file_path, "w780")!} alt="Still from the film" loading="lazy" className="size-full object-cover" />
              </a>
            ))}
          </div>
        </section>
      )}

      <footer className="text-xs text-paper-3 flex flex-wrap items-center gap-x-4 gap-y-1">
        <span>
          Sources:{" "}
          {m.enrichment.map((e, i) => (
            <span key={e.source}>
              {i > 0 && " · "}
              {SOURCE[e.source]?.name ?? e.source} {e.status === "done" ? formatDate(e.fetched_at.slice(0, 10)) : e.status.replace("_", " ")}
            </span>
          ))}
          . Hover a source tag to see how far each fact is trusted.
        </span>
        <button onClick={() => refresh.mutate()} disabled={refresh.isPending} className="hover:text-brass">
          {refresh.isSuccess ? "Refreshing…" : "Refresh details"}
        </button>
      </footer>
    </div>
  );
}

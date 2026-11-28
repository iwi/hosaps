import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, profileUrl, type PersonRole } from "../lib/api";
import { usePlayer } from "../lib/player";

const ROLES: [PersonRole, string][] = [
  ["director", "Directors"], ["cast", "Actors"], ["writer", "Writers"],
  ["cinematographer", "Cinematographers"], ["composer", "Composers"], ["editor", "Editors"],
];

/** The people behind most of the player's films, by role. */
export default function TopPeople() {
  const { playerId } = usePlayer();
  const [role, setRole] = useState<PersonRole>("director");
  const { data } = useQuery({
    queryKey: ["people", playerId, role],
    queryFn: () => api.topPeople(playerId!, role, 12),
  });
  if (role === "director" && data && data.length === 0) return null; // no metadata fetched yet

  return (
    <section>
      <h2 className="font-display text-2xl font-light mb-4">The people behind your films</h2>
      <div role="tablist" className="flex flex-wrap gap-x-4 gap-y-2 mb-6 text-sm">
        {ROLES.map(([r, label]) => (
          <button key={r} role="tab" aria-selected={role === r} onClick={() => setRole(r)}
                  className={`pb-1 border-b ${role === r ? "text-paper border-brass" : "text-paper-3 border-transparent hover:text-paper"}`}>
            {label}
          </button>
        ))}
      </div>
      <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-x-6 gap-y-4">
        {(data ?? []).map((p) => (
          <li key={p.id}>
            <Link to={`/people/${p.id}`} className="group flex items-center gap-3 min-w-0">
              <div className="size-12 shrink-0 rounded-full overflow-hidden bg-ink-3 ring-1 ring-line group-hover:ring-brass/60">
                {p.profile_path && <img src={profileUrl(p.profile_path, "w185")!} alt="" loading="lazy" className="size-full object-cover" />}
              </div>
              <div className="min-w-0">
                <p className="text-sm text-paper truncate group-hover:text-brass">{p.name}</p>
                <p className="text-xs text-paper-3 tabular">
                  {p.films} film{p.films === 1 ? "" : "s"}
                  {p.avg_rating != null && <span className="text-brass/80"> · {Number(p.avg_rating).toFixed(1)}★</span>}
                </p>
              </div>
            </Link>
          </li>
        ))}
      </ul>
      {data && data.length === 0 && <p className="text-sm text-paper-3">No one yet.</p>}
    </section>
  );
}

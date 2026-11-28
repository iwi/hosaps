import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import Poster from "../components/Poster";
import { ErrorNote, Loading } from "../components/ui";
import { api, profileUrl, type Person } from "../lib/api";
import { usePlayer } from "../lib/player";

type Credit = Person["credits"][number];

/** One card per film, listing every role the person had on it. */
function byFilm(credits: Credit[]) {
  const films = new Map<number, { film: Credit; roles: string[] }>();
  for (const c of credits) {
    const role = c.credit_type === "cast" ? (c.character ? `as ${c.character}` : "Cast") : c.job ?? c.department ?? "Crew";
    const entry = films.get(c.film_id);
    if (entry) {
      if (!entry.roles.includes(role)) entry.roles.push(role);
    } else films.set(c.film_id, { film: c, roles: [role] });
  }
  return [...films.values()];
}

function FilmGrid({ items }: { items: ReturnType<typeof byFilm> }) {
  return (
    <ul className="grid grid-cols-3 sm:grid-cols-4 lg:grid-cols-6 gap-3 sm:gap-4">
      {items.map(({ film, roles }) => (
        <li key={film.film_id}>
          <Link to={`/films/${film.film_id}`} className="group block">
            <Poster path={film.poster_path} title={film.title} size="w185" className="group-hover:ring-brass/60 transition" />
            <p className="mt-2 text-xs text-paper leading-snug line-clamp-2">
              {film.title} <span className="text-paper-3 tabular">{film.year ?? ""}</span>
            </p>
            <p className="text-[0.7rem] text-paper-3 line-clamp-2">{roles.join(", ")}</p>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function PersonPage() {
  const { personId } = useParams();
  const { playerId } = usePlayer();
  const { data: p, error, isLoading } = useQuery({
    queryKey: ["person", Number(personId), playerId],
    queryFn: () => api.person(Number(personId), playerId ?? undefined),
  });
  if (isLoading) return <Loading />;
  if (error || !p) return <ErrorNote error={error} />;

  const films = byFilm(p.credits);
  const seen = films.filter((f) => f.film.watched);
  const others = films.filter((f) => !f.film.watched);
  const photo = profileUrl(p.profile_path, "h632");

  return (
    <article className="rise">
      <div className="grid sm:grid-cols-[10rem_1fr] gap-6 sm:gap-8 items-end">
        <div className="w-28 sm:w-full aspect-[2/3] rounded-sm overflow-hidden bg-ink-3 ring-1 ring-line">
          {photo ? <img src={photo} alt={p.name} className="size-full object-cover" /> : (
            <div className="size-full grid place-items-center font-display text-4xl text-paper-3">{p.name.slice(0, 1)}</div>
          )}
        </div>
        <div>
          {p.known_for_department && <p className="eyebrow mb-2">{p.known_for_department}</p>}
          <h1 className="font-display text-4xl sm:text-5xl font-light leading-tight">{p.name}</h1>
          <p className="mt-3 text-sm text-paper-2">
            {seen.length} of your films{others.length > 0 ? ` · ${others.length} more in Hosaps` : ""}
            {p.tmdb_url && (
              <>
                {" · "}
                <a href={p.tmdb_url} target="_blank" rel="noreferrer" className="text-paper-3 hover:text-brass">TMDB</a>
              </>
            )}
          </p>
        </div>
      </div>

      {seen.length > 0 && (
        <section className="mt-10">
          <h2 className="font-display text-2xl font-light mb-4">In your films</h2>
          <FilmGrid items={seen} />
        </section>
      )}
      {others.length > 0 && (
        <section className="mt-10">
          <h2 className="font-display text-2xl font-light mb-1">Elsewhere in Hosaps</h2>
          <p className="text-sm text-paper-3 mb-4">Films other players have watched.</p>
          <FilmGrid items={others} />
        </section>
      )}
    </article>
  );
}

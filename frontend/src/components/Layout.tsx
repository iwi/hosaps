import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router";
import { api } from "../lib/api";
import { usePlayer } from "../lib/player";
import EnrichmentBanner from "./EnrichmentBanner";
import MatchingBanner from "./MatchingBanner";

const navClass = ({ isActive }: { isActive: boolean }) =>
  `px-1 py-1 text-sm transition-colors border-b ${
    isActive ? "text-paper border-brass" : "text-paper-2 border-transparent hover:text-paper"
  }`;

export default function Layout() {
  const { playerId } = usePlayer();
  const navigate = useNavigate();
  const { data: profile } = useQuery({
    queryKey: ["profile", playerId],
    queryFn: () => api.profile(playerId!),
    enabled: playerId !== null,
  });

  return (
    <div className="min-h-dvh flex flex-col">
      <header className="border-b border-line/70 bg-ink/80 backdrop-blur sticky top-0 z-20">
        <div className="mx-auto max-w-6xl px-4 sm:px-6 h-14 flex items-center gap-4 sm:gap-6">
          <NavLink to="/" className="font-display text-xl tracking-tight text-paper flex items-center gap-2">
            <span className="inline-block size-2 rounded-full bg-brass" aria-hidden />
            Hosaps
          </NavLink>
          {playerId !== null && (
            <nav className="flex gap-3 sm:gap-6 overflow-x-auto min-w-0 [scrollbar-width:none]">
              <NavLink to="/" end className={(s) => `${navClass(s)} hidden sm:block`}>Home</NavLink>
              <NavLink to="/play" className={navClass}>Play</NavLink>
              <NavLink to="/rooms" className={navClass}>Multiplayer</NavLink>
              <NavLink to="/stats" className={navClass}>Stats</NavLink>
              <NavLink to="/films" className={navClass}>Films</NavLink>
              <NavLink to="/questions" className={navClass}>Questions</NavLink>
              <NavLink to="/import" className={navClass}>Import</NavLink>
            </nav>
          )}
          <div className="ml-auto">
            {profile ? (
              <button
                onClick={() => navigate("/players")}
                className="text-sm text-paper-2 hover:text-paper flex items-center gap-2"
                title="Switch player"
              >
                <span className="size-7 rounded-full bg-ink-3 border border-line grid place-items-center font-display text-brass">
                  {profile.display_name.slice(0, 1).toUpperCase()}
                </span>
                <span className="hidden sm:inline">{profile.display_name}</span>
              </button>
            ) : null}
          </div>
        </div>
      </header>
      {playerId !== null && <MatchingBanner />}
      {playerId !== null && <EnrichmentBanner />}
      <main className="flex-1 mx-auto w-full max-w-6xl px-4 sm:px-6 py-8">
        <Outlet />
      </main>
      <footer className="border-t border-line/60 text-xs text-paper-3">
        <div className="mx-auto max-w-6xl px-4 sm:px-6 py-5 flex flex-wrap gap-x-6 gap-y-2 justify-between">
          <span>Hosaps — how well do you really know the films you've watched?</span>
          <span>
            Film data and images from{" "}
            <a className="underline hover:text-paper-2" href="https://www.themoviedb.org" target="_blank" rel="noreferrer">TMDB</a>
            {" "}and{" "}
            <a className="underline hover:text-paper-2" href="https://www.wikidata.org" target="_blank" rel="noreferrer">Wikidata</a>.
            This product uses the TMDB API but is not endorsed or certified by TMDB.
          </span>
        </div>
      </footer>
    </div>
  );
}

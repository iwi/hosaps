import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { Button, ErrorNote, Loading, PageTitle } from "../components/ui";
import { api } from "../lib/api";
import { plural } from "../lib/format";
import { usePlayer } from "../lib/player";

export default function PlayersPage() {
  const { playerId, setPlayerId } = usePlayer();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const players = useQuery({ queryKey: ["players"], queryFn: api.players });
  const create = useMutation({
    mutationFn: api.createPlayer,
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["players"] });
      choose(p.id, true);
    },
  });

  function choose(id: number, isNew = false) {
    setPlayerId(id);
    navigate(isNew ? "/import" : "/");
  }

  return (
    <div className="max-w-xl mx-auto rise">
      <PageTitle eyebrow="Who's watching?">Choose your player</PageTitle>
      {players.isLoading && <Loading />}
      <ErrorNote error={players.error} />
      {players.data && players.data.length > 0 && (
        <ul className="divide-y divide-line border-y border-line mb-10">
          {players.data.map((p) => (
            <li key={p.id}>
              <button
                onClick={() => choose(p.id)}
                className={`w-full flex items-center gap-4 py-4 px-2 text-left hover:bg-ink-2 transition-colors ${p.id === playerId ? "bg-ink-2" : ""}`}
              >
                <span className="size-10 rounded-full bg-ink-3 border border-line grid place-items-center font-display text-lg text-brass">
                  {p.display_name.slice(0, 1).toUpperCase()}
                </span>
                <span className="flex-1">
                  <span className="block text-paper">{p.display_name}</span>
                  <span className="block text-xs text-paper-3">
                    {p.letterboxd_username ? `@${p.letterboxd_username} · ` : ""}
                    {plural(p.film_count ?? 0, "film")}
                  </span>
                </span>
                {p.id === playerId && <span className="eyebrow text-brass">Current</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate(name.trim());
        }}
        className="space-y-3"
      >
        <label htmlFor="player-name" className="eyebrow block">New player</label>
        <div className="flex gap-2">
          <input
            id="player-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={40}
            placeholder="Your name"
            className="flex-1 bg-ink-2 border border-line rounded-sm px-3 py-2 text-paper placeholder:text-paper-3 focus:border-brass outline-none"
          />
          <Button type="submit" disabled={!name.trim() || create.isPending}>Create</Button>
        </div>
        <ErrorNote error={create.error} />
        <p className="text-xs text-paper-3">No passwords yet. Profiles are local to this Hosaps server.</p>
      </form>
    </div>
  );
}

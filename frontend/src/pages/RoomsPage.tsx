import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Button, ErrorNote, PageTitle } from "../components/ui";
import { api, type RoomMode } from "../lib/api";
import { usePlayer } from "../lib/player";
import { END_REASON, MODE_BLURB, MODE_LABEL, saveTicket } from "../lib/rooms";

const MODES: RoomMode[] = ["competitive", "cooperative", "head_to_head"];

export default function RoomsPage() {
  const { playerId } = usePlayer();
  const navigate = useNavigate();
  const [mode, setMode] = useState<RoomMode>("competitive");
  const [code, setCode] = useState("");
  const recent = useQuery({ queryKey: ["my-rooms", playerId], queryFn: () => api.myRooms(playerId!) });
  const create = useMutation({
    mutationFn: () => api.createRoom(playerId!, mode),
    onSuccess: (t) => { saveTicket(t); navigate(`/rooms/${t.code}`); },
  });
  const join = useMutation({
    mutationFn: () => api.joinRoom(code.replace(/\s/g, ""), playerId!),
    onSuccess: (t) => { saveTicket(t); navigate(`/rooms/${t.code}`); },
  });

  return (
    <div className="max-w-4xl rise">
      <PageTitle eyebrow="Multiplayer">Play with friends</PageTitle>
      <p className="text-paper-2 max-w-2xl mb-10">
        Everyone plays on their own device. Questions are only about films all of you have watched, so each player needs
        their Letterboxd history imported under their own profile first.
      </p>

      <div className="grid md:grid-cols-[3fr_2fr] gap-10">
        <section>
          <h2 className="eyebrow mb-3">Open a room</h2>
          <fieldset className="space-y-2">
            <legend className="sr-only">Game mode</legend>
            {MODES.map((m) => (
              <label key={m} className={`flex gap-3 rounded-sm border px-4 py-3 cursor-pointer transition-colors ${
                mode === m ? "border-brass bg-brass/5" : "border-line hover:border-paper-3"}`}>
                <input type="radio" name="mode" value={m} checked={mode === m} onChange={() => setMode(m)}
                       className="mt-1 accent-[var(--color-brass)]" />
                <span>
                  <span className="block text-paper">{MODE_LABEL[m]}</span>
                  <span className="block text-sm text-paper-3">{MODE_BLURB[m]}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <ErrorNote error={create.error} />
          <Button className="mt-4" onClick={() => create.mutate()} disabled={create.isPending}>
            {create.isPending ? "Opening…" : "Open a room"}
          </Button>
          <p className="text-xs text-paper-3 mt-2">You'll be the host: you choose the questions and start the game.</p>
        </section>

        <section>
          <h2 className="eyebrow mb-3">Join with a code</h2>
          <form onSubmit={(e) => { e.preventDefault(); if (code.trim()) join.mutate(); }} className="flex gap-2">
            <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} maxLength={8}
                   aria-label="Room code" placeholder="ABCDE" autoCapitalize="characters" spellCheck={false}
                   className="w-36 bg-ink border border-line rounded-sm px-3 py-2 font-display text-xl tracking-[0.25em] uppercase focus:border-brass outline-none" />
            <Button type="submit" disabled={!code.trim() || join.isPending}>Join</Button>
          </form>
          <ErrorNote error={join.error} />

          {recent.data && recent.data.length > 0 && (
            <>
              <h2 className="eyebrow mt-10 mb-3">Your rooms</h2>
              <ul className="divide-y divide-line border-y border-line text-sm">
                {recent.data.map((r) => (
                  <li key={r.code} className="py-2 flex items-baseline gap-3">
                    <Link to={r.status === "finished" && r.game_id ? `/games/${r.game_id}` : `/rooms/${r.code}`}
                          className="font-display tracking-widest text-paper hover:text-brass">{r.code}</Link>
                    <span className="text-paper-3 flex-1 min-w-0 truncate">
                      {MODE_LABEL[r.mode]} · {r.status === "lobby" ? `in the lobby, ${r.players} player${r.players === 1 ? "" : "s"}`
                        : r.status === "finished" ? (r.final_rank ? `finished #${r.final_rank}` : END_REASON[r.end_reason ?? ""] ?? "finished")
                        : r.status}
                    </span>
                    {r.final_score != null && <span className="tabular text-brass">{r.final_score.toLocaleString()}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

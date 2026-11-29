import { useCallback, useEffect, useRef, useState } from "react";
import type { RoomMode, RoomState, RoomTicket } from "./api";

// A room ticket (code + secret token) proves this browser joined the room. It's kept per tab
// (sessionStorage), so two tabs can be two players, and also in localStorage so a new tab can
// return to the room. Every read and write tolerates storage being unavailable.
const key = (code: string) => `hosaps.room.${code.toUpperCase()}`;

export function saveTicket(t: RoomTicket) {
  const v = JSON.stringify(t);
  try { sessionStorage.setItem(key(t.code), v); } catch { /* unavailable */ }
  try { localStorage.setItem(key(t.code), v); } catch { /* unavailable */ }
}

/** This tab's ticket for the room; failing that, one saved by another tab for the same player. */
export function loadTicket(code: string, playerId: number | null): RoomTicket | null {
  const read = (store: () => Storage): RoomTicket | null => {
    try {
      const v = store().getItem(key(code));
      return v ? (JSON.parse(v) as RoomTicket) : null;
    } catch { return null; /* unavailable or corrupt */ }
  };
  const mine = read(() => sessionStorage);
  if (mine) return mine;
  const shared = read(() => localStorage);
  return shared && shared.user_id === playerId ? shared : null;
}

export function forgetTicket(code: string) {
  try { sessionStorage.removeItem(key(code)); } catch { /* unavailable */ }
  try { localStorage.removeItem(key(code)); } catch { /* unavailable */ }
}

export const MODE_LABEL: Record<RoomMode, string> = {
  competitive: "Competitive", cooperative: "Cooperative", head_to_head: "Head-to-head",
};

export const MODE_BLURB: Record<RoomMode, string> = {
  competitive: "Everyone answers every question; points for being right, fast and hint-free. Optional steals and sudden death.",
  cooperative: "One team, one score. Questions get harder as you go, and the team loses a life when most of you miss.",
  head_to_head: "Two players, the same questions against the clock. Only the first right answer scores.",
};

export const END_REASON: Record<string, string> = {
  completed: "All questions played",
  out_of_lives: "The team ran out of lives",
  last_player_standing: "Last player standing",
  opponent_left: "Your opponent left",
  others_left: "Everyone else left",
  everyone_left: "Everyone left",
  server_restart: "The server restarted mid-game",
};

type Status = "connecting" | "open" | "reconnecting" | "closed";

/** Keeps a WebSocket to the room open (reconnecting after drops) and holds the latest state. */
export function useRoomSocket(code: string, token: string | null) {
  const [state, setState] = useState<RoomState | null>(null);
  const [status, setStatus] = useState<Status>("connecting");
  const [error, setError] = useState<string | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const ws = useRef<WebSocket | null>(null);
  const offset = useRef(0); // server clock minus ours, for the countdowns

  useEffect(() => {
    if (!token) return;
    let stop = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;

    const open = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const sock = new WebSocket(`${proto}://${location.host}/api/rooms/${encodeURIComponent(code)}/ws`);
      ws.current = sock;
      sock.onopen = () => {
        sock.send(JSON.stringify({ type: "auth", token }));
        attempt = 0;
        setStatus("open");
        ping = setInterval(() => sock.readyState === WebSocket.OPEN && sock.send('{"type":"ping"}'), 25_000);
      };
      sock.onmessage = (ev) => {
        let msg: { type: string; state?: RoomState; message?: string; fatal?: boolean };
        try { msg = JSON.parse(ev.data); } catch { return; }
        if (msg.type === "state" && msg.state) {
          offset.current = msg.state.server_now - Date.now();
          setState(msg.state);
          setError(null);
        } else if (msg.type === "error") {
          if (msg.fatal) { setFatal(msg.message ?? "Can't open this room"); stop = true; }
          else setError(msg.message ?? "Something went wrong");
        } else if (msg.type === "removed") {
          setFatal(msg.message ?? "You were removed from this room");
          stop = true;
        }
      };
      sock.onclose = () => {
        clearInterval(ping);
        if (stop) { setStatus("closed"); return; }
        setStatus("reconnecting");
        attempt += 1;
        timer = setTimeout(open, Math.min(8000, 500 * 2 ** Math.min(attempt, 4)));
      };
    };
    open();
    return () => {
      stop = true;
      clearTimeout(timer);
      clearInterval(ping);
      ws.current?.close();
    };
  }, [code, token]);

  const send = useCallback((msg: Record<string, unknown>) => {
    if (ws.current?.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify(msg));
      return true;
    }
    setError("Not connected. Reconnecting…");
    return false;
  }, []);

  /** Milliseconds left until a server timestamp. */
  const remaining = useCallback((deadline?: number) => (deadline ? deadline - (Date.now() + offset.current) : 0), []);

  return { state, status, error, fatal, send, remaining, clearError: () => setError(null) };
}

/** Re-renders every `ms` while `active`, for countdowns. */
export function useTick(active: boolean, ms = 200) {
  const [, set] = useState(0);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => set((n) => n + 1), ms);
    return () => clearInterval(t);
  }, [active, ms]);
}

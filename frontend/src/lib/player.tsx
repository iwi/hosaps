import { createContext, useContext, useState, type ReactNode } from "react";

// The selected player is a per-browser convenience; there are no passwords yet.
const KEY = "hosaps.playerId";

function load(): number | null {
  try {
    const v = localStorage.getItem(KEY);
    return v ? Number(v) : null;
  } catch {
    return null;
  }
}

interface PlayerCtx {
  playerId: number | null;
  setPlayerId: (id: number | null) => void;
}

const Ctx = createContext<PlayerCtx>({ playerId: null, setPlayerId: () => {} });

export function PlayerProvider({ children }: { children: ReactNode }) {
  const [playerId, setState] = useState<number | null>(load);
  const setPlayerId = (id: number | null) => {
    setState(id);
    try {
      if (id === null) localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, String(id));
    } catch { /* storage unavailable */ }
  };
  return <Ctx.Provider value={{ playerId, setPlayerId }}>{children}</Ctx.Provider>;
}

export const usePlayer = () => useContext(Ctx);

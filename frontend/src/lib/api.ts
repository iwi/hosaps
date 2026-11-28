// Typed client for the Hosaps backend. All requests go through the Vite proxy (/api).

export type MatchStatus = "pending" | "matched" | "manual" | "ambiguous" | "unmatched" | "ignored" | "merged";

export interface Player {
  id: number;
  display_name: string;
  created_at: string;
  letterboxd_username?: string | null;
  film_count?: number;
}

export interface PlayerProfile extends Player {
  stats: {
    watched: number; rated: number; reviewed: number; liked: number; rewatched: number;
    matched: number; shared: number; average_rating: number | null; diary_entries: number | null;
  };
  letterboxd: { username: string | null; joined_on: string | null; updated_at: string } | null;
  recent_diary: { watched_on: string; rating: number | null; rewatch: boolean; film_id: number; title: string; year: number | null; poster_path: string | null }[];
  by_decade: { decade: number; films: number }[];
}

export interface FilmCard {
  id: number; title: string; original_title: string | null; year: number | null;
  poster_path: string | null; match_status: MatchStatus; rating: number | null; liked: boolean;
  is_reviewed: boolean; diary_count: number; is_rewatched: boolean; last_watched_on: string | null;
  logged_on: string | null; shared_with_count: number;
}

export interface Candidate {
  source: string; external_id: string; title: string; original_title: string | null; year: number | null;
  poster_path: string | null; overview: string | null; popularity: number; score?: number;
  /** Set on live lookups: found by TMDB id/link, or by title search. */
  matched_by?: "tmdb_id" | "search";
}

/** TMDB numbers films and TV series separately; `source` says which. */
export const isTv = (c: Pick<Candidate, "source">) => c.source === "tmdb_tv";

export interface FilmDetail {
  id: number; title: string; original_title: string | null; year: number | null; overview: string | null;
  poster_path: string | null; backdrop_path: string | null; original_language: string | null;
  letterboxd_title: string; letterboxd_year: number | null; match_status: MatchStatus;
  match_confidence: number | null; match_note: string | null; match_candidates: Candidate[];
  /** Which kind of TMDB record the film is matched to, if any. */
  media_type: "movie" | "tv" | null;
  external_ids: { source: string; external_id: string; url: string | null; retrieved_at: string }[];
  watched_by: { id: number; display_name: string }[];
  mine?: {
    collection: { rating: number | null; liked: boolean; logged_on: string | null } | null;
    diary: { watched_on: string | null; logged_on: string | null; rating: number | null; rewatch: boolean; tags: string[] | null }[];
    reviews: { review_text: string; rating: number | null; watched_on: string | null; published_on: string | null }[];
  };
}

export interface ImportSummary {
  files: string[]; letterboxd_username: string | null; films_in_export: number; new_films: number;
  existing_films: number; added_to_collection: number; already_in_collection: number; ratings: number;
  diary_entries_new: number; diary_entries_updated: number; reviews_new: number; reviews_updated: number;
  liked: number; errors: number; warnings: number;
}

export interface ImportReport {
  id: number; user_id: number; filenames: string[]; status: "processing" | "completed" | "failed";
  summary: ImportSummary | null; error: string | null; started_at: string; finished_at: string | null;
  issues: { file: string | null; row_number: number | null; severity: "error" | "warning" | "info"; message: string; raw: Record<string, string> | null }[];
  match_counts: Partial<Record<MatchStatus, number>>;
}

export interface MatchingStatus {
  running: boolean; processed: number; last_error: string | null; provider_configured: boolean;
  counts: Partial<Record<MatchStatus, number>>;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError(0, "Can't reach the Hosaps server. Is the backend running?");
  }
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch { /* not JSON */ }
    throw new ApiError(res.status, message);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  config: () => request<{ tmdb_configured: boolean; tmdb_image_base_url: string }>("/api/config"),
  players: () => request<Player[]>("/api/users"),
  createPlayer: (display_name: string) => request<Player>("/api/users", json({ display_name })),
  profile: (id: number) => request<PlayerProfile>(`/api/users/${id}`),
  collection: (id: number, params: Record<string, string | number | undefined>) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") qs.set(k, String(v));
    return request<{ total: number; items: FilmCard[] }>(`/api/users/${id}/films?${qs}`);
  },
  film: (id: number, userId?: number) =>
    request<FilmDetail>(`/api/films/${id}${userId ? `?user_id=${userId}` : ""}`),
  searchCandidates: (filmId: number, q: string, year?: number) =>
    request<Candidate[]>(`/api/films/${filmId}/search?${new URLSearchParams({ q, ...(year ? { year: String(year) } : {}) })}`),
  setMatch: (filmId: number, body: { action: "match" | "ignore" | "unmatch" | "retry"; tmdb_id?: number; media_type?: "movie" | "tv" }) =>
    request<FilmDetail>(`/api/films/${filmId}/match`, json(body)),
  imports: (userId: number) => request<ImportReport[]>(`/api/users/${userId}/imports`),
  importReport: (id: number) => request<ImportReport>(`/api/imports/${id}`),
  upload: (userId: number, files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name));
    return request<ImportReport>(`/api/users/${userId}/imports`, { method: "POST", body: form });
  },
  matchingStatus: (userId?: number) => request<MatchingStatus>(`/api/matching/status${userId ? `?user_id=${userId}` : ""}`),
  runMatching: () => request<{ started: boolean }>("/api/matching/run", { method: "POST" }),
};

const IMAGE_BASE = "https://image.tmdb.org/t/p";
export const posterUrl = (path: string | null, size: "w185" | "w342" | "w500" | "w780" = "w342") =>
  path ? `${IMAGE_BASE}/${size}${path}` : null;

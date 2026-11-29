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

export interface PersonLink { person_id: number; name: string; profile_path: string | null }

export interface CreditRow extends PersonLink {
  credit_type: "cast" | "crew"; department: string | null; job: string | null; character: string | null;
  billing_order: number | null; episode_count: number | null;
}

/** One fact with its provenance: where it came from, and how much to trust it (0–1). */
export interface FactRow {
  value_text: string; value_num: number | null; value_date: string | null; entity_id: string | null;
  qualifiers: { year?: number; place?: string; currency?: string; country?: string; for_work?: string };
  source: string; source_url: string | null; confidence: number; retrieved_at: string;
}

export interface ImageRow { kind: "poster" | "backdrop"; file_path: string; width: number | null; height: number | null; language: string | null }

export interface FilmMetadata {
  film_id: number;
  media_type: "movie" | "tv" | null;
  enrichment: { source: string; status: "done" | "not_found" | "failed"; error: string | null; fetched_at: string }[];
  key_crew: { job: string; people: PersonLink[] }[];
  cast: CreditRow[];
  crew: CreditRow[];
  facts: Record<string, FactRow[]>;
  images: { posters: ImageRow[]; stills: ImageRow[] };
  coverage: Record<string, number> | null;
}

export interface Person {
  id: number; name: string; profile_path: string | null; known_for_department: string | null;
  gender: string | null; tmdb_url: string | null;
  credits: {
    film_id: number; title: string; year: number | null; poster_path: string | null;
    credit_type: "cast" | "crew"; department: string | null; job: string | null; character: string | null;
    billing_order: number | null; watched: boolean;
  }[];
}

export type PersonRole = "director" | "cast" | "writer" | "cinematographer" | "composer" | "editor";
export interface TopPerson { id: number; name: string; profile_path: string | null; films: number; avg_rating: number | null; rated: number }

export interface EnrichmentStatus {
  running: boolean; stage: "tmdb" | "wikidata" | null; processed: number; last_error: string | null;
  matched_films: number; tmdb_pending: number; wikidata_enabled: boolean;
  counts: Record<string, Partial<Record<"done" | "not_found" | "failed", number>>>;
}

export type Difficulty = "easy" | "medium" | "hard" | "expert";
export type QuestionType =
  | "multiple_choice" | "true_false" | "free_text" | "image" | "ordering"
  | "matching" | "closest" | "odd_one_out" | "connection";

export interface QuestionOption { id: string; text: string; image?: string }

/** What a player sees before answering. */
export interface QuizQuestion {
  id: number; category: string; category_label: string; question_type: QuestionType; prompt: string;
  difficulty: Difficulty; points: number; hint_count: number;
  payload: {
    options?: QuestionOption[];
    image?: { path: string; kind: "backdrop" | "poster" | "profile"; crop?: { x: number; y: number; zoom: number } };
    items?: { id: string; text: string; poster: string | null }[];
    left?: { id: string; text: string }[];
    right?: { id: string; text: string }[];
    films?: { id: number; label: string; poster: string | null }[];
    unit?: string; min?: number; max?: number; step?: number;
    input?: "person" | "character";
  };
}

export interface Hint { text: string; eliminate?: string[] }

export type QuizResponse =
  | { option: string } | { text: string } | { order: string[] } | { pairs: Record<string, string> } | { value: number };

export interface AnswerResult {
  question_id: number; correct: boolean; credit: number; points: number; difficulty: Difficulty; hints_used: number;
  correct_answer: { option?: string; order?: string[]; pairs?: Record<string, string>; value?: number; accepted?: string[] };
  correct_text: string; explanation: string; extra_info: string | null;
  sources: { source: string; url: string | null; description: string }[];
  films: { id: number; title: string; year: number | null; poster_path: string | null }[];
  detail: Record<string, unknown>; confidence: number; times_used: number; times_correct: number;
}

export interface QuizConfig {
  categories: { id: string; label: string }[];
  question_types: QuestionType[];
  difficulties: Difficulty[];
  scoring: { base_points: Record<Difficulty, number>; hint_penalty: number; max_hint_penalty: number };
}

export interface BankStats {
  total: number; open_flags: number;
  by_status: Record<string, number>; by_category: Record<string, number>; by_type: Record<string, number>;
  by_difficulty: Record<string, number>; by_template: Record<string, number>;
  playable_for_user?: { total: number; by_category: Record<string, Record<Difficulty, number>> };
  generator: { running: boolean; last_error: string | null; last_report: Record<string, unknown> | null };
}

export interface BankItem {
  id: number; template: string; category: string; question_type: QuestionType; difficulty: Difficulty; prompt: string;
  confidence: number; verification_status: string; verification_note: string | null; times_used: number;
  times_correct: number; correct_text: string; open_flags: number;
}

export interface QuestionDetail extends BankItem {
  payload: QuizQuestion["payload"]; hints: Hint[]; evidence: Record<string, unknown>[]; explanation: string;
  extra_info: string | null; sources: AnswerResult["sources"]; films: AnswerResult["films"];
  answers: { kind: string; answer_text: string }[];
  flags: { reason: string; note: string | null; created_at: string; resolved_at: string | null; resolution: string | null }[];
  created_at: string; last_verified_at: string;
}

export interface AIStatus {
  running: boolean; last_error: string | null; model: string; key_configured: boolean; films_waiting?: number;
  current_run: {
    films_requested: number; films_done: number; no_plot: number; proposed: number; kept: number;
    rejected: Record<string, number>; cost_usd: number; calls: number;
  } | null;
  totals: {
    films: number; input_tokens: number; output_tokens: number; cost_usd: number; proposed: number;
    kept: number; avg_cost_per_film: number | null;
  };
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
  metadata: (filmId: number) => request<FilmMetadata>(`/api/films/${filmId}/metadata`),
  refreshMetadata: (filmId: number) =>
    request<{ started: boolean }>(`/api/films/${filmId}/metadata/refresh`, { method: "POST" }),
  person: (id: number, userId?: number) => request<Person>(`/api/people/${id}${userId ? `?user_id=${userId}` : ""}`),
  topPeople: (userId: number, role: PersonRole, limit = 12) =>
    request<TopPerson[]>(`/api/users/${userId}/people?role=${role}&limit=${limit}`),
  enrichmentStatus: (userId?: number) =>
    request<EnrichmentStatus>(`/api/enrichment/status${userId ? `?user_id=${userId}` : ""}`),
  runEnrichment: () => request<{ started: boolean }>("/api/enrichment/run", { method: "POST" }),
  quizConfig: () => request<QuizConfig>("/api/questions/config"),
  newQuiz: (userId: number, body: {
    count: number; categories?: string[]; difficulty?: Difficulty | null;
    category_difficulty?: Record<string, Difficulty>; types?: QuestionType[];
  }) => request<{ questions: QuizQuestion[]; available: number; requested: number; off_level: number; max_points: number }>(
    `/api/users/${userId}/quiz`, json(body)),
  hints: (questionId: number, upto: number) => request<Hint[]>(`/api/questions/${questionId}/hints?upto=${upto}`),
  answer: (questionId: number, body: { user_id: number; response: QuizResponse; hints_used: number }) =>
    request<AnswerResult>(`/api/questions/${questionId}/answer`, json(body)),
  flagQuestion: (questionId: number, body: { user_id?: number; reason: string; note?: string }) =>
    request<{ flagged: boolean }>(`/api/questions/${questionId}/flag`, json(body)),
  reviewQuestion: (questionId: number, body: { action: "approve" | "retire"; note?: string }) =>
    request<QuestionDetail>(`/api/questions/${questionId}/review`, json(body)),
  question: (questionId: number) => request<QuestionDetail>(`/api/questions/${questionId}`),
  questionBank: (params: Record<string, string | number | undefined>) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") qs.set(k, String(v));
    return request<{ total: number; items: BankItem[] }>(`/api/questions?${qs}`);
  },
  bankStats: (userId?: number) => request<BankStats>(`/api/question-bank/stats${userId ? `?user_id=${userId}` : ""}`),
  generateQuestions: () => request<{ started: boolean }>("/api/question-bank/generate", { method: "POST" }),
  aiStatus: (userId?: number) => request<AIStatus>(`/api/ai-questions/status${userId ? `?user_id=${userId}` : ""}`),
  runAI: (userId: number, films: number) =>
    request<{ started: boolean }>("/api/ai-questions/run", json({ user_id: userId, films })),
};

const IMAGE_BASE = "https://image.tmdb.org/t/p";
export const posterUrl = (path: string | null, size: "w185" | "w342" | "w500" | "w780" | "w1280" = "w342") =>
  path ? `${IMAGE_BASE}/${size}${path}` : null;
/** Headshots use TMDB's profile sizes. */
export const profileUrl = (path: string | null, size: "w45" | "w185" | "h632" = "w185") =>
  path ? `${IMAGE_BASE}/${size}${path}` : null;

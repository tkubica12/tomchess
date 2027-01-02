import type {
  AnalysisResponse,
  AnalysisStatus,
  AppConfig,
  BranchReply,
  ChapterCursor,
  ChapterResult,
  ChoiceResult,
  CoachAnswer,
  CoachReview,
  EvaluateResult,
  FindResult,
  HumanMoves,
  LessonDetail,
  LessonPuzzle,
  LessonRun,
  LessonsResponse,
  RunHint,
  RunMoveResult,
  GameState,
  GameSummary,
  ImportPreview,
  ImportResult,
  ImportStatus,
  LiveComment,
  DrillCard,
  DrillExplanation,
  DrillResult,
  Hint,
  MotifCode,
  Progress,
  PuzzleMoveResult,
  PuzzleView,
  PositionLesson,
  PositionOfDay,
  RushState,
  TrainingState,
  Me,
  ProfileResponse,
  ReadyStatus,
  Settings,
  SetupChoice,
  TimeClass,
  TryResult,
} from "./types";

export const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") || "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly body: Record<string, unknown> = {},
  ) {
    super(code);
  }

  /** Server state attached to a rejected game action (stale revision, illegal move…). */
  get state(): GameState | undefined {
    return this.body.state as GameState | undefined;
  }
}

/** The request never reached a server answer (offline, DNS, CORS, aborted replica). */
export class NetworkError extends Error {}

let session: Me["user"] | undefined;
const unauthorizedListeners = new Set<() => void>();

export function setSession(user: Me["user"]): void {
  session = user;
}

export function onUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

export function loginUrl(next: string): string {
  return `${API_BASE}/auth/login?next=${encodeURIComponent(next)}`;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  raw?: boolean;
}

async function request<T>(path: string, options: RequestOptions = {}, refreshLocal = true): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = session?.csrfToken ?? "";
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      credentials: "include",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new NetworkError(String(error));
  }
  if (response.status === 401) {
    unauthorizedListeners.forEach((listener) => listener());
    throw new ApiError(401, "unauthorized");
  }
  if (!response.ok) {
    let body: Record<string, unknown> = {};
    try {
      body = await response.json();
    } catch {
      // Gateways answer 502/503 with HTML while a replica starts.
    }
    const code = typeof body.error === "string" ? body.error : typeof body.detail === "string" ? body.detail : `http_${response.status}`;
    // A tab can outlive the local container. Only retry a write rejected before it ran, never a hosted session.
    if (refreshLocal && session?.local && method !== "GET" && response.status === 403 && code === "bad_csrf") {
      const { user } = await api.me();
      if (user.local && user.csrfToken !== headers["X-CSRF-Token"]) {
        setSession(user);
        return request<T>(path, options, false);
      }
    }
    throw new ApiError(response.status, code, body);
  }
  if (options.raw) return (await response.text()) as T;
  return (await response.json()) as T;
}

export function isTransient(error: unknown): boolean {
  return error instanceof NetworkError || (error instanceof ApiError && (error.status >= 500 || error.status === 429));
}

export const api = {
  me: () => request<Me>("/api/me"),
  ready: (wait: number, signal?: AbortSignal) => request<ReadyStatus>(`/api/ready?wait=${wait}`, { signal }),
  config: () => request<AppConfig>("/api/config"),
  logout: () => request<{ ok: boolean }>("/auth/logout", { method: "POST" }),
  saveSettings: (settings: Partial<Settings>) =>
    request<{ settings: Settings }>("/api/me/settings", { method: "PUT", body: settings }),
  games: () => request<{ games: GameSummary[] }>("/api/games"),
  activeGame: () => request<{ game: GameState | null }>("/api/games/active"),
  newGame: (choice: SetupChoice) => request<GameState>("/api/games", { method: "POST", body: choice }),
  game: (id: string, after?: number, wait = 0, signal?: AbortSignal) => {
    const query = after === undefined ? "" : `?after=${after}&wait=${wait}`;
    return request<GameState>(`/api/games/${encodeURIComponent(id)}${query}`, { signal });
  },
  move: (id: string, body: { requestId: string; expectedRevision: number; uci: string }, signal?: AbortSignal) =>
    request<GameState>(`/api/games/${encodeURIComponent(id)}/moves`, { method: "POST", body, signal }),
  resign: (id: string, requestId: string) =>
    request<GameState>(`/api/games/${encodeURIComponent(id)}/resign`, { method: "POST", body: { requestId } }),
  claimDraw: (id: string) => request<GameState>(`/api/games/${encodeURIComponent(id)}/draw`, { method: "POST" }),
  abort: (id: string) => request<GameState>(`/api/games/${encodeURIComponent(id)}/abort`, { method: "POST" }),
  takeback: (id: string, expectedRevision: number) =>
    request<GameState>(`/api/games/${encodeURIComponent(id)}/takeback`, { method: "POST", body: { expectedRevision } }),
  pause: (id: string) => request<GameState>(`/api/games/${encodeURIComponent(id)}/pause`, { method: "POST" }),
  pgn: (id: string) => request<string>(`/api/games/${encodeURIComponent(id)}/pgn`, { raw: true }),
  heartbeat: (kind: "game" | "analysis" | "lesson" | "training", id: string) =>
    request<{ continue: boolean }>("/api/heartbeat", { method: "POST", body: { kind, id } }),

  // Review (stage 2). ``ply`` addresses the position before move ``ply``; ``moves`` is an
  // optional branch (UCI) played from there in an alternative game.
  analysis: (id: string, signal?: AbortSignal) =>
    request<AnalysisResponse>(`/api/games/${encodeURIComponent(id)}/analysis`, { signal }),
  evaluate: (id: string, body: { ply: number; moves: string[] }, signal?: AbortSignal) =>
    request<EvaluateResult>(`/api/games/${encodeURIComponent(id)}/evaluate`, { method: "POST", body, signal }),
  tryMove: (id: string, body: { ply: number; uci: string }) =>
    request<TryResult>(`/api/games/${encodeURIComponent(id)}/try`, { method: "POST", body }),
  /** A hint for "Procvičit tah"; a fix after it earns less XP. */
  tryHint: (id: string, body: { ply: number; level: number }) =>
    request<Hint>(`/api/games/${encodeURIComponent(id)}/hint`, { method: "POST", body }),
  branchReply: (id: string, body: { ply: number; moves: string[] }, signal?: AbortSignal) =>
    request<BranchReply>(`/api/games/${encodeURIComponent(id)}/branch/reply`, { method: "POST", body, signal }),
  /** The live coach's grade of the player's move ``at`` (an index into ``moves``) in an alternative game. */
  branchComment: (
    id: string,
    body: { ply: number; moves: string[]; at: number; comments: boolean; confirm?: boolean },
    signal?: AbortSignal,
  ) => request<LiveComment>(`/api/games/${encodeURIComponent(id)}/branch/comment`, { method: "POST", body, signal }),
  ask: (id: string, body: { ply: number; moves: string[]; question: string }) =>
    request<CoachAnswer>(`/api/games/${encodeURIComponent(id)}/coach/ask`, { method: "POST", body }),
  retryReview: (id: string) =>
    request<CoachReview>(`/api/games/${encodeURIComponent(id)}/coach/review`, { method: "POST" }),

  // Profile, import and live comments (stage 3).
  profile: () => request<ProfileResponse>("/api/profile"),
  imports: () => request<{ chesscom: ImportStatus | null }>("/api/imports"),
  importPreview: (body: { source: "chesscom"; username?: string; months: number }) =>
    request<ImportPreview>("/api/imports/preview", { method: "POST", body }),
  importGames: (body: { source: "chesscom"; username?: string; months: number; timeClasses: TimeClass[]; analyse: number }) =>
    request<ImportResult>("/api/imports", { method: "POST", body }),
  analyse: (id: string) =>
    request<{ status: AnalysisStatus }>(`/api/games/${encodeURIComponent(id)}/analyse`, { method: "POST" }),
  liveComment: (id: string, ply: number, signal?: AbortSignal, confirm = false) =>
    request<LiveComment>(`/api/games/${encodeURIComponent(id)}/coach/comment`, {
      method: "POST",
      body: confirm ? { ply, confirm } : { ply },
      signal,
    }),
  setCoachComments: (id: string, enabled: boolean) =>
    request<GameState>(`/api/games/${encodeURIComponent(id)}/coach`, { method: "POST", body: { enabled } }),

  // Training: own-mistake drills, puzzles, rush and progress (stage 3b).
  training: () => request<TrainingState>("/api/training"),
  progress: () => request<Progress>("/api/progress"),
  drill: (id: string) => request<DrillCard>(`/api/drills/${encodeURIComponent(id)}`),
  drillAttempt: (id: string, uci: string) =>
    request<DrillResult>(`/api/drills/${encodeURIComponent(id)}/attempt`, { method: "POST", body: { uci } }),
  drillHint: (id: string, level: number) =>
    request<Hint>(`/api/drills/${encodeURIComponent(id)}/hint`, { method: "POST", body: { level } }),
  /** Give up: the solution, counted as not solved when the card is due. */
  drillReveal: (id: string) => request<DrillResult>(`/api/drills/${encodeURIComponent(id)}/reveal`, { method: "POST", body: {} }),
  /** Why the best move works, compared with the try (``uci``; null after "show the solution") and the game move. */
  drillExplain: (id: string, uci: string | null) =>
    request<DrillExplanation>(`/api/drills/${encodeURIComponent(id)}/explain`, { method: "POST", body: uci ? { uci } : {} }),  puzzle: (id: string, mode: PuzzleView["mode"] = "training") =>
    request<PuzzleView>(`/api/puzzles/${encodeURIComponent(id)}?mode=${mode}`),
  nextPuzzle: (motif?: MotifCode) =>
    request<PuzzleView>(`/api/puzzles/next${motif ? `?motif=${motif}` : ""}`),
  /** `moves`: everything played after the setup move so far (player moves and replies, alternating). */
  puzzleMove: (id: string, body: { moves: string[]; uci: string; mode: PuzzleView["mode"]; rushId?: string }) =>
    request<PuzzleMoveResult>(`/api/puzzles/${encodeURIComponent(id)}/move`, { method: "POST", body }),
  /** A hint for the player's next move (not in a rush); a puzzle solved after it is not rated. */
  puzzleHint: (id: string, body: { moves: string[]; level: number; mode: Exclude<PuzzleView["mode"], "rush"> }) =>
    request<Hint>(`/api/puzzles/${encodeURIComponent(id)}/hint`, { method: "POST", body }),
  /** Give up: the solution from the current move; the puzzle ends as not solved. */
  puzzleReveal: (id: string, body: { moves: string[]; mode: Exclude<PuzzleView["mode"], "rush"> }) =>
    request<PuzzleMoveResult>(`/api/puzzles/${encodeURIComponent(id)}/reveal`, { method: "POST", body }),
  startRush: (minutes: 3 | 5) =>
    request<{ rush: RushState; puzzle: PuzzleView }>("/api/rush", { method: "POST", body: { minutes } }),
  rush: (id: string) => request<RushState>(`/api/rush/${encodeURIComponent(id)}`),

  // Position of the day (0.6.0): the position, its lesson, other tries and the coach; rating and XP stay with
  // the ordinary puzzle routes in mode "daily".
  position: () => request<PositionOfDay>("/api/training/position"),
  positionExplain: () => request<PositionLesson>("/api/training/position/explain", { method: "POST", body: {} }),
  /** ``moves``: everything played from the position (the player starts); nothing is stored. */
  positionReply: (moves: string[], signal?: AbortSignal) =>
    request<BranchReply>("/api/training/position/reply", { method: "POST", body: { moves }, signal }),
  positionAsk: (moves: string[], question: string) =>
    request<CoachAnswer>("/api/training/position/ask", { method: "POST", body: { moves, question } }),

  // Lessons: openings, mates and endgames (stage 3c).
  lessons: () => request<LessonsResponse>("/api/lessons"),
  lesson: (id: string) => request<LessonDetail>(`/api/lessons/${encodeURIComponent(id)}`),
  lessonChoice: (id: string, step: string, uci: string) =>
    request<ChoiceResult>(`/api/lessons/${encodeURIComponent(id)}/steps/${encodeURIComponent(step)}/choose`, { method: "POST", body: { uci } }),
  lessonChapter: (id: string, cursor: ChapterCursor, action: "move" | "hint" | "open", uci?: string, legacy?: string) =>
    request<ChapterResult>(`/api/lessons/${encodeURIComponent(id)}/chapter`, {
      method: "POST", body: { line: cursor.line, index: cursor.index, mode: cursor.mode, action, uci, legacy },
    }),
  lessonFind: (id: string, step: string, uci: string) =>
    request<FindResult>(`/api/lessons/${encodeURIComponent(id)}/steps/${encodeURIComponent(step)}/move`, { method: "POST", body: { uci } }),
  lessonPuzzle: (id: string, step: string) =>
    request<LessonPuzzle>(`/api/lessons/${encodeURIComponent(id)}/steps/${encodeURIComponent(step)}/puzzle`),
  /** Same semantics as ``puzzleMove``: ``moves`` is everything played after the setup move. */
  lessonPuzzleMove: (id: string, step: string, puzzleId: string, body: { moves: string[]; uci: string }) =>
    request<PuzzleMoveResult>(
      `/api/lessons/${encodeURIComponent(id)}/steps/${encodeURIComponent(step)}/puzzles/${encodeURIComponent(puzzleId)}/move`,
      { method: "POST", body },
    ),
  startGoalRun: (id: string, step: string) =>
    request<LessonRun>(`/api/lessons/${encodeURIComponent(id)}/steps/${encodeURIComponent(step)}/run`, { method: "POST" }),
  startPractice: (id: string) => request<LessonRun>(`/api/lessons/${encodeURIComponent(id)}/practice`, { method: "POST" }),
  lessonRun: (runId: string) => request<LessonRun>(`/api/lesson-runs/${encodeURIComponent(runId)}`),
  /** ``ply`` = ``run.moves.length`` before the move; repeating the same ply and move is safe. */
  lessonRunMove: (runId: string, body: { uci: string; ply: number }) =>
    request<RunMoveResult>(`/api/lesson-runs/${encodeURIComponent(runId)}/move`, { method: "POST", body }),
  lessonRunHint: (runId: string) => request<RunHint>(`/api/lesson-runs/${encodeURIComponent(runId)}/hint`, { method: "POST" }),
  lessonHuman: (id: string, node: string | null, signal?: AbortSignal) =>
    request<HumanMoves>(`/api/lessons/${encodeURIComponent(id)}/human${node ? `?node=${encodeURIComponent(node)}` : ""}`, { signal }),
};

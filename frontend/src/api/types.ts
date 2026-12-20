export type Color = "white" | "black";

export interface Level {
  id: string;
  engine: string;
  label: string;
  description: string;
}

export interface ClockSnapshot {
  whiteMs: number;
  blackMs: number;
  running: Color | null;
  serverNow: number;
}

export interface GameResult {
  winner: Color | null;
  reason: string;
  score: string;
  at: number;
}

export interface MoveRecord {
  uci: string;
  san: string;
  by: "human" | "bot";
  clockMs: number | null;
  spentMs: number | null;
}

export interface AnalysisStatus {
  status: "queued" | "running" | "done" | "error" | "skipped";
  requestedAt?: number;
  completedAt?: number;
}

export interface GameState {
  id: string;
  revision: number;
  status: "active" | "finished" | "aborted";
  mode: "rated" | "training";
  humanColor: Color;
  opponent: Level;
  timeControl: { initialMs: number; incrementMs: number; label: string } | null;
  startFen: string;
  moves: MoveRecord[];
  fen: string;
  turn: Color;
  check: boolean;
  clock: ClockSnapshot | null;
  result: GameResult | null;
  drawClaim: "threefold_repetition" | "fifty_moves" | null;
  paused: boolean;
  bot: { status: "idle" | "thinking" | "error" };
  canAbort: boolean;
  canTakeback: boolean;
  coachComments: boolean;
  createdAt: number;
  endedAt: number | null;
  source: Record<string, unknown> | null;
  analysis: AnalysisStatus | null;
}

export interface GameSummary {
  id: string;
  status: GameState["status"];
  mode: GameState["mode"];
  humanColor: Color;
  opponent: Level;
  timeControl: string;
  result: GameResult | null;
  moveCount: number;
  createdAt: number;
  endedAt: number | null;
  analysis: AnalysisStatus | null;
}

export interface Settings {
  lastSetup: SetupChoice | null;
  coachComments: boolean;
  chesscomUsername: string | null;
  theme: "system" | "light" | "dark";
}

export interface SetupChoice {
  mode: GameState["mode"];
  color: Color | "random";
  levelId: string;
  timeControl: string;
}

export interface Me {
  user: { name: string; csrfToken: string };
  settings: Settings;
  source: { url: string; revision: string };
}

export interface AppConfig {
  levels: Level[];
  defaultLevel: string;
  ladderVersion: string;
  timeControls: string[];
  defaultTimeControl: string;
}

// ------------------------------------------------------------------ review

/** Engine evaluation, always from White's point of view; wdl in permille (win, draw, loss). */
export interface Eval {
  cp: number | null;
  mate: number | null;
  wdl: [number, number, number];
}

export interface EngineLine extends Eval {
  uci: string;
  san: string;
  pv: string[];
  pvSan: string[];
  depth?: number;
}

export type MoveClass =
  | "brilliant"
  | "great"
  | "best"
  | "excellent"
  | "good"
  | "book"
  | "inaccuracy"
  | "mistake"
  | "blunder"
  | "miss";

export interface AnalysedPosition {
  /** 0 = start position; position ``ply`` is the one before move ``ply``. */
  ply: number;
  fen: string;
  turn: Color;
  eval: Eval;
  lines: EngineLine[];
  played?: { uci: string; san: string; by: "human" | "bot" };
  /** Most likely human moves at the player's level (Maia-3), only where the player is to move. */
  human?: { uci: string; san: string; p: number }[];
}

/** A verified continuation the UI can step through: ``moves`` start at ``fen``. */
export interface Variant {
  id: string;
  label: string;
  fen: string;
  moves: string[];
  san: string[];
}

export interface MoveAssessment {
  ply: number;
  by: "human" | "bot";
  color: Color;
  uci: string;
  san: string;
  cls: MoveClass;
  /** Only one legal move. */
  forced: boolean;
  /** The mover had a forced mate in N and did not keep it. */
  missedMate: number | null;
  /** Expected points lost by the move (0–1, mover's view). */
  loss: number;
  /** Lichess-style move accuracy 0–100. */
  accuracy: number;
  /** Expected points for the mover before and after the move (0–1). */
  epBefore: number;
  epAfter: number;
  /** Engine best move when it differs from the played one. */
  best: { uci: string; san: string } | null;
  /** Machine reason code, translated by the UI (e.g. "only_move", "sacrifice", "hanging_piece"). */
  reasons: string[];
  /** "My game": the moves actually played from here (up to 8 plies). */
  mine: Variant;
  /** "Better line": engine best continuation from the same position, when the move was not best. */
  better: Variant | null;
  /** "Common human move": Maia's most likely move at the player's level and its continuation. */
  human: Variant | null;
  /** Opponent's best answer to the played move (why it fails), for inaccuracies and worse. */
  refutation: Variant | null;
}

export interface KeyMoment {
  ply: number;
  kind: "good" | "missed" | "practice";
  cls: MoveClass;
}

export interface CoachText {
  text: string;
  variants: Variant[];
  tier?: "main" | "deep" | "fast";
}

export interface CoachReview {
  status: "pending" | "done" | "error" | "disabled";
  summary?: CoachText;
  moments?: Record<string, CoachText>;
}

export interface Analysis {
  version: number;
  gameRevision: number;
  engine: { stockfish: string; depth: number };
  positions: AnalysedPosition[];
  /** moves[i] assesses the move played from positions[i]. */
  moves: MoveAssessment[];
  accuracy: { white: number | null; black: number | null };
  counts: Record<Color, Partial<Record<MoveClass, number>>>;
  keyMoments: KeyMoment[];
  opening: { eco: string; name: string; ply: number } | null;
  coach: CoachReview;
}

export interface AnalysisResponse {
  status: AnalysisStatus["status"] | null;
  game: GameState;
  analysis: Analysis | null;
}

export interface EvaluateResult {
  fen: string;
  turn: Color;
  eval: Eval;
  lines: EngineLine[];
  /** Set when the position is already decided (checkmate, stalemate…). */
  gameOver: string | null;
}

export interface TryResult {
  accepted: boolean;
  cls: MoveClass;
  loss: number;
  san: string;
  best: { uci: string; san: string };
  /** Engine continuation after the tried move. */
  line: Variant;
}

export interface CoachAnswer {
  question: string;
  ply: number;
  moves: string[];
  /** The move the question was about, when one was recognised. */
  checked: { san: string; uci: string; legal: true } | { text: string; legal: false } | null;
  answer: CoachText;
}

export interface ReadyStatus {
  ready: boolean;
  state: "idle" | "loading" | "ready" | "error";
  elapsedS?: number;
  error?: string;
}

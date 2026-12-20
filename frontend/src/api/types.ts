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

export interface ReadyStatus {
  ready: boolean;
  state: "idle" | "loading" | "ready" | "error";
  elapsedS?: number;
  error?: string;
}

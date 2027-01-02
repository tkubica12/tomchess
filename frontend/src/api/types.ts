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
  /** ``none``: an imported game that was not queued yet (POST /api/games/{id}/analyse). */
  status: "queued" | "running" | "done" | "error" | "skipped" | "none";
  requestedAt?: number;
  completedAt?: number;
}

export interface GameState {
  id: string;
  revision: number;
  status: "active" | "finished" | "aborted";
  /** ``imported``: a finished game imported from chess.com (never active, never rated by TomChess). */
  mode: "rated" | "training" | "imported";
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
  source: GameSource | null;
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
  /** ``{kind: "continue", gameId, ply, moves}`` or ``{kind: "chesscom", url}`` for imported games. */
  source: GameSource | null;
}

export type GameSource =
  | { kind: "continue"; gameId: string; ply: number; moves: string[] }
  | { kind: "chesscom"; url: string };

export interface Settings {
  lastSetup: SetupChoice | null;
  coachComments: boolean;
  chesscomUsername: string | null;
  theme: "system" | "light" | "dark";
  /** UI and coach language of the account; missing on older profiles (Czech). */
  language?: "cs" | "en";
}

export interface SetupChoice {
  mode: "rated" | "training";
  color: Color | "random";
  levelId: string;
  timeControl: string;
}

export interface Me {
  user: { name: string; csrfToken: string; local?: boolean };
  settings: Settings;
  source: { url: string; version?: string; revision: string };
}

export interface AppConfig {
  levels: Level[];
  defaultLevel: string;
  ladderVersion: string;
  /** Retired level id -> the enabled level it now resolves to (older saved setups). */
  replacedLevels?: Record<string, string>;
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
  /** Still winning, but a verified short mate was missed: not a mistake, never shown as best. */
  | "more"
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
  /** Paragraphs (0-based, split on blank lines) that point at a move: ``ply`` indexes ``analysis.moves``. */
  anchors?: { paragraph: number; ply: number }[];
}

export interface CoachReview {
  /** ``missing``: no current study in this language; request just this game once. */
  status: "pending" | "done" | "error" | "disabled" | "missing";
  lang?: "cs" | "en";
  summary?: CoachText;
  moments?: Record<string, CoachText>;
  preparing?: number[];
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
  /** XP for opening the finished review; only the first time (GAM-1). */
  xp?: XpGain | null;
  /** The bot that answers in an alternative game: the game's own, or for an import the nearest Maia level. */
  branchOpponent?: Level | null;
}

/** The bot's move in an alternative game played from the review (nothing is stored on the server). */
export interface BranchReply {
  uci: string;
  san: string;
  fen: string;
  /** Set when the move ended the game (checkmate, stalemate…). */
  gameOver: string | null;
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
  /** XP for fixing one's own mistake on your own; only the first time (GAM-1). */
  xp?: XpGain | null;
  /** Found after a hint (less XP). */
  hinted?: boolean;
}

/** An on-click hint derived from the verified solution: level 1 names the idea, level 2 also the piece. */
export interface Hint {
  level: number;
  /** Number of hint levels; the step after the last one is the solution. */
  of: number;
  motif: string;
  text: string;
  /** Level 2: the square of the piece to look at (marked on the board). */
  square: string | null;
}

export interface CoachAnswer {
  question: string;
  ply: number;
  moves: string[];
  /** The move the question was about, when one was recognised. */
  /** `after`: moves the question named first ("2… e6" in "3. d5 after 2… e6"), numbered, English SAN. */
  checked: { san: string; uci: string; legal: true; after?: string } | { text: string; legal: false } | null;
  answer: CoachText;
}

export interface ReadyStatus {
  ready: boolean;
  state: "idle" | "loading" | "ready" | "error";
  elapsedS?: number;
  error?: string;
}

// ---------------------------------------------------------- profile (stage 3)

/** chess.com style tempo buckets: estimated duration = initial + 40 × increment. */
export type TimeClass = "bullet" | "blitz" | "rapid" | "classical" | "daily" | "untimed";

/** A share of mistakes among real opportunities; ``enough`` is false for a small sample ("zatím málo příkladů"). */
export interface Rate {
  count: number;
  of: number;
  rate: number | null;
  enough: boolean;
}

export interface RatingPoint {
  at: number;
  rating: number;
  rd: number;
  gameId: string;
  result: "win" | "draw" | "loss";
}

/** TomChess Glicko-2 rating from rated games against the calibrated ladder (not FIDE, not chess.com). */
export interface RatingState {
  timeClass: TimeClass;
  rating: number;
  rd: number;
  provisional: boolean;
  games: number;
  history: RatingPoint[];
}

export type MotifCode =
  | "hanging_piece"
  | "allowed_fork"
  | "allowed_mate"
  | "lost_material"
  | "missed_mate"
  | "missed_material"
  | "missed_fork"
  // Puzzle motifs: a puzzle theme has no direction, so it trains "fork", not "allowed_fork" and "missed_fork".
  | "fork"
  | "mate"
  | "material";

export interface MotifStat {
  code: MotifCode;
  /** allowed: mistakes per own move; missed: misses per real chance (best move had that motif). */
  kind: "allowed" | "missed";
  rate: Rate;
  /** Positions before the mistake, newest first (max 5): open /partie/{gameId}/rozbor?tah={ply}. */
  examples: { gameId: string; ply: number; san: string | null }[];
}

export interface ProfileResponse {
  ratings: RatingState[];
  external: { source: "chesscom"; username: string; ratings: Partial<Record<TimeClass, number>>; at: number } | null;
  sample: { games: number; analysed: number; tomchess: number; imported: number; since: number | null };
  accuracy: {
    recent: number | null;
    previous: number | null;
    trend: { at: number; value: number; gameId: string; source: "tomchess" | "chesscom" }[];
  };
  phases: { phase: "opening" | "middlegame" | "endgame"; mistakes: Rate; avgLoss: number | null }[];
  motifs: MotifStat[];
  timeTrouble: { inTrouble: Rate; normal: Rate } | null;
  openings: { name: string; eco: string; color: Color; games: number; score: number; accuracy: number | null }[];
  /** Mistakes (mistake/blunder/miss) by motif in the last 30 days vs the 30 days before. */
  topMistakes: { code: MotifCode; recent: number; previous: number }[];
}

// ----------------------------------------------------------- import (stage 3)

export interface ImportPreview {
  source: "chesscom";
  username: string;
  months: number;
  total: number;
  newCount: number;
  firstAt: number | null;
  lastAt: number | null;
  /** New standard games per time class. */
  timeClasses: Partial<Record<TimeClass, number>>;
  skipped: { variant: number; other: number };
}

export interface ImportStatus {
  source: "chesscom";
  username: string;
  lastImportAt: number;
  games: number;
  queued: number;
}

export interface ImportResult {
  imported: number;
  duplicates: number;
  queued: number;
  status: ImportStatus;
}

// ------------------------------------------------------ live comments (stage 3)

/**
 * The answer to a live prompt, in words about the pieces where they stand on ``fen`` (the prompt's board);
 * ``line`` is the same in notation, shown small under the words. ``moves`` (UCI) and ``san`` are played from ``fen``.
 */
export interface LiveSolution {
  text: string;
  line?: string;
  moves: string[];
  san: string[];
  fen: string;
}

/** For misses: ask first, then the hint, then the solution on demand. */
export interface LivePrompt {
  question: string;
  hint?: string;
  /** Squares the hint names on the prompt's board: marked there (the arrow comes only with the solution). */
  hintSquares?: string[];
  solution?: LiveSolution;
}

/** Grade (and with coach comments on, a short note) for the human move ``ply`` of an active training game. */
export interface LiveComment {
  ply: number;
  uci: string;
  san: string;
  /** The grade; while ``pending`` only the server's guess, never shown. */
  cls: MoveClass | null;
  /**
   * False for a quick estimate: the client asks again with ``confirm`` and the review's own search, saved with the
   * game and reused by the review, replaces it in place, so the confirmed grade is the review's grade. Missing on
   * older cached answers (= final).
   */
  final?: boolean;
  /** An estimate whose sign is clear: its word is shown, marked as preliminary until it is confirmed. */
  preliminary?: boolean;
  /** An estimate too close to call: no word, no colour and no text until the confirmation comes ("…"). */
  pending?: boolean;
  /** Older name of ``pending``. */
  tentative?: boolean;
  /** The confirmation failed or could not be saved: the answer stays an estimate (the client retries once). */
  unconfirmed?: boolean;
  /** 0–2 short sentences; empty for routine moves and whenever coach comments are off. */
  text: string;
  prompt?: LivePrompt;
  tier: "fast" | "main" | "engine";
}

// --------------------------------------------------- training (stage 3b)

/** XP awarded for one event; repeated events never award again (GAM-6). */
export interface XpGain {
  amount: number;
  /** "game" | "review" | "fix" | "drill" | "puzzle" | "daily" | "dailyPuzzle" | "rush" | "lesson_step" | "lesson" | "opening" */
  reason: string;
  total: number;
  level: number;
  levelUp: boolean;
  /** Badge codes earned by this event. */
  badges: string[];
}

export type BadgeCode =
  | "first_review"
  | "first_puzzle"
  | "first_mate"
  | "drills_10"
  | "puzzles_50"
  | "streak_7"
  | "daily_10"
  | "rush_10"
  | "first_lesson"
  | "opening_mastered";

export interface Progress {
  xp: number;
  level: number;
  /** XP needed for the current level and for the next one (for the bar). */
  levelXp: number;
  nextLevelXp: number;
  /** Days with completed daily training; a missed day resets ``current`` but never other progress. */
  streak: { current: number; best: number; today: boolean };
  badges: { code: BadgeCode; at: number }[];
}

/** Puzzle rating (separate from the game rating, PROF-3). */
export interface PuzzleRating {
  rating: number;
  rd: number;
  provisional: boolean;
  games: number;
  history: { at: number; rating: number }[];
}

/** A position before one of the player's own mistakes, repeated at 1, 3, 7 and 14 days (VYU-1). */
export interface DrillCard {
  id: string;
  gameId: string;
  ply: number;
  /** Position to solve; the player has ``color``. */
  fen: string;
  color: Color;
  /** What the player played in the game (the mistake). */
  played: { uci: string; san: string };
  cls: MoveClass;
  motifs: MotifCode[];
  /** 0–3 = interval step (1, 3, 7, 14 days); ``mastered`` after the last step. */
  step: number;
  status: "learning" | "mastered";
  due: number;
  source: "tomchess" | "chesscom";
  gameAt: number;
}

export interface DrillResult {
  success: boolean;
  cls: MoveClass;
  loss: number;
  san: string;
  best: { uci: string; san: string };
  /** Engine continuation after the tried move. */
  line: Variant;
  /** Engine best continuation from the drill position (shown after a miss). */
  bestLine: Variant;
  card: DrillCard;
  /** False when the card was not due yet: practice only, the schedule and XP stay unchanged. */
  counted: boolean;
  xp: XpGain | null;
  /** Solved after a hint: less XP and the card stays on its step. */
  hinted?: boolean;
  /** The player gave up and asked for the solution. */
  revealed?: boolean;
}

/** One compared move of a drill explanation, its line cut by teaching value (VYU-8). */
export interface DrillExplainBranch {
  /** First of ``roles``; one move can be the best one and the try at once, or the try and the game move. */
  role: "best" | "attempt" | "played" | "tempting";
  roles: DrillExplainBranch["role"][];
  uci: string;
  san: string;
  cls: MoveClass | null;
  /** What happens in ``line``, in the account language, without notation. */
  text: string;
  /** Exactly the plies the text talks about. */
  line: Variant;
  /** Material balance for the player in pawn units: at the start, at the end and lowest/highest in between. */
  material: { start: number; end: number; low: number; high: number; change: number; temporary: boolean };
  /** The engine's verdict for the player, or null for a database solution without a verified evaluation. */
  outcome: "mate" | "winning" | "better" | "equal" | "worse" | "losing" | "mated" | null;
  /** ``settled``/``mate`` when the line has shown its point; ``open`` when it never settles and is shown to a quiet
   *  ply of a readable length (the text then speaks of the engine's verdict); ``end``/``limit`` when even that
   *  quiet ply is missing. */
  reason: "settled" | "mate" | "open" | "end" | "limit";
  settled: boolean;
  /** Plies Stockfish added to the stored line. */
  extended: number;
}

/** Why the best move works and what goes wrong after the try and after the game move (VYU-8). */
export interface DrillExplanation {
  v: number;
  lang: "cs" | "en";
  kind: "reveal" | "best" | "order" | "good" | "repeat" | "better";
  headline: string;
  branches: DrillExplainBranch[];
  /** Moves almost as good as the best one. */
  alternatives: { uci: string; san: string }[];
  /** How to recognise it next time. */
  tip: string;
  polished: boolean;
}

/** A Lichess puzzle (CC0). The client first plays ``setup`` (the opponent's move), then the player solves. */
export interface PuzzleView {
  id: string;
  fen: string;
  setup: string;
  color: Color;
  /** Player moves in the solution. */
  plies: number;
  mode: "training" | "daily" | "rush" | "lesson";
  /** The weakness this puzzle trains, when chosen for one (label "Trénuješ: …"). */
  motif: MotifCode | null;
  /** Hidden until the puzzle ends (no hints). */
  rating: number | null;
  themes: string[] | null;
  rushId?: string;
}

export interface PuzzleOutcome {
  solved: boolean;
  /** Solved after a hint: not rated, fewer XP. */
  hinted?: boolean;
  /** Only the first attempt at a puzzle changes the rating and earns XP. */
  firstAttempt: boolean;
  ratingChange: number | null;
  puzzleRating: PuzzleRating | null;
  xp: XpGain | null;
  rating: number;
  themes: string[];
  /** Lesson puzzles only: progress of the lesson step. */
  lesson?: LessonPuzzleInfo;
}

export interface PuzzleMoveResult {
  correct: boolean;
  done: boolean;
  /** Opponent reply to animate after a correct, unfinished move. */
  reply: string | null;
  /** On a miss: the correct line from the position before the wrong move (UCI). */
  solution: string[] | null;
  outcome: PuzzleOutcome | null;
  rush?: RushState;
  /** Rush only: the next puzzle when this one ended and the rush goes on. */
  next?: PuzzleView | null;
}

export interface RushState {
  id: string;
  /** Only from GET /api/rush/{id} while the rush runs: the puzzle to resume after a reload. */
  puzzle?: PuzzleView;
  minutes: 3 | 5;
  endsAt: number;
  serverNow: number;
  score: number;
  /** Three misses end the rush. */
  strikes: number;
  finished: boolean;
  best: number | null;
  xp: XpGain | null;
}

export interface MotifTraining {
  code: MotifCode;
  /** First-try success on puzzles never seen before with this motif (VYU-6: proof of learning). */
  recent: Rate;
  previous: Rate;
}

export interface TrainingState {
  day: string;
  daily: {
    /** First repetition, then a new motif (VYU-6). */
    drills: string[];
    puzzles: string[];
    motif: MotifCode | null;
    /** Finished items: drill ids and puzzle ids. */
    done: string[];
    complete: boolean;
    dailyPuzzle: string | null;
    dailyPuzzleDone: boolean;
    /** The position of the day (it is ``dailyPuzzle``); the category only once it is played. */
    position?: { category: PositionCategory | null; weakness: MotifCode | null; result: PositionResult | null } | null;
  };
  dueDrills: DrillCard[];
  drillCounts: { due: number; learning: number; mastered: number };
  puzzleRating: PuzzleRating | null;
  progress: Progress;
  motifs: MotifTraining[];
  rush: { best3: number | null; best5: number | null };
}

// --------------------------------------------------- position of the day (0.6.0)

export type PositionCategory =
  | "weakness" | "sacrifice" | "poisoned" | "double" | "defence" | "quiet" | "deflection" | "endgame";
/** Solved alone, solved after a hint, or missed / given up. */
export type PositionResult = "solved" | "hinted" | "failed";

/** Today's position: the opponent's last move as a non-revealing prompt; the rest only after the attempt. */
export interface PositionOfDay {
  day: string;
  puzzle: PuzzleView;
  prompt: { lead: string; ask: string };
  done: boolean;
  /** Null for a day whose result is unknown (played before the position of the day existed). */
  result: PositionResult | null;
  /** The player's wrong move, when they missed. */
  attempt: string | null;
  /** The correct moves (with the opponent's replies) before the wrong move or the revealed solution. */
  prefix: string[];
  category: PositionCategory | null;
  weakness: MotifCode | null;
}

/** The lesson after the attempt: the shared explanation plus what made the position worth it. */
export interface PositionLesson extends DrillExplanation {
  /** Null when neither the puzzle's themes nor Stockfish support naming one. */
  category: PositionCategory | null;
  weakness: MotifCode | null;
  result: PositionResult | null;
  attempt: string | null;
  prefix: string[];
  /** The move players of the owner's strength are most tempted by (Maia). */
  tempting: { uci: string; san: string } | null;
  /** False when the lesson tells the puzzle database's solution without the engine (not kept; asked again later). */
  engine?: boolean;
}


// --------------------------------------------------- lessons (stage 3c)

export type LessonKind = "repertoire" | "steps";
export type LessonCourseId = "openings" | "mates" | "endgames" | "decisions";

export interface LessonSummary {
  id: string;
  course: LessonCourseId;
  kind: LessonKind;
  title: string;
  summary: string;
  /** Repertoire: the player's colour. */
  side: Color | null;
  /** Steps, or repertoire lines. */
  total: number;
  /** Steps done, or lines played cleanly at least once. */
  done: number;
  /** Unique repertoire decisions, counting a shared prefix only once. */
  studied?: number;
  mastered?: number;
  decisions?: number;
  complete: boolean;
}

export interface LessonCourse {
  id: LessonCourseId;
  title: string;
  summary: string;
  lessons: LessonSummary[];
}

export interface LessonsResponse {
  courses: LessonCourse[];
}

export type LessonStepType = "find" | "puzzles" | "goal" | "choice";
export type LessonGoal = "mate" | "promote" | "hold";

export interface LessonStep {
  id: string;
  type: LessonStepType;
  /** Short authored label for the stepper. */
  title: string;
  prompt: string;
  done: boolean;
  /** find, goal: start position (player to move). */
  fen?: string;
  /** find, goal: the player's colour = side to move in ``fen``. */
  side?: Color;
  /** find: only a checkmating move counts. */
  mate?: boolean;
  goal?: LessonGoal;
  /** goal mate/promote: the player's move limit. */
  maxMoves?: number;
  /** goal hold: opponent moves to survive. */
  holdMoves?: number;
  /** goal: technique hint shown before starting. */
  tip?: string;
  options?: PlanMove[];
  themes?: string[];
  /** puzzles: how many to solve, and how many are solved. */
  count?: number;
  solved?: number;
  /** After the step is done (null until then). */
  explain?: string | null;
}

/** Lichess chess-openings name (English), shown as-is. */
export interface OpeningName {
  eco: string;
  name: string;
}

export interface RepertoireNode {
  id: string;
  /** null = first move from the initial position. */
  parent: string | null;
  san: string;
  uci: string;
  /** Position after the move. */
  fen: string;
  /** Why this move (player's moves) / what the opponent wants (opponent's moves). */
  purpose: string;
  mover: Color;
  opening: OpeningName | null;
  children: string[];
}

export interface RepertoireLine {
  id: string;
  title: string;
  nodes: string[];
  clean: number;
  chapters: { start: number; end: number; goal: string }[];
  decisions: string[];
  plans: Plan[];
}

export interface PlanMove {
  san: string;
  uci: string;
  balance: number;
}

export interface Plan {
  fen: string;
  side: Color;
  prompt: string;
  tip: string;
  options: PlanMove[];
  setup?: PlanMove[];
  review?: Comparison | null;
}

export interface Comparison {
  accepted: boolean;
  target: PlanMove[];
  alternative: PlanMove[];
  explain: string;
  contrast: string;
}

export interface ChoiceResult extends Comparison {
  step: LessonStep;
  lesson: LessonSummary;
  xp: XpGain | null;
}

export interface ChapterCursor {
  line: string;
  index: number;
  mode: "learn" | "practice";
  answered: boolean;
}

export interface ChapterProgress {
  seen: string[];
  known: string[];
  aided: string[];
  resume: ChapterCursor | null;
  clean: Record<string, number>;
}

export interface ChapterResult {
  progress: ChapterProgress;
  lesson: LessonSummary;
  accepted: boolean;
  comparison: Comparison | null;
  xp: XpGain | null;
}

export interface Repertoire extends ChapterProgress {
  side: Color;
  roots: string[];
  nodes: RepertoireNode[];
  lines: RepertoireLine[];
}

export interface LessonDetail extends LessonSummary {
  intro: string[];
  steps?: LessonStep[];
  repertoire?: Repertoire;
}

export interface FindResult {
  accepted: boolean;
  /** Mate task and the move is not mate: the engine class can still be good, so show this instead. */
  notMate: boolean;
  cls: "best" | "excellent" | "good" | "inaccuracy" | "mistake" | "blunder";
  san: string;
  best: { uci: string; san: string };
  /** After the tried move. */
  line: Variant;
  bestLine: Variant;
  /** Authored explanation: shown after success or on "Ukázat řešení". */
  explain: string;
  step: LessonStep;
  lesson: LessonSummary;
  xp: XpGain | null;
}

/** ``puzzle.mode === "lesson"``. */
export interface LessonPuzzle {
  puzzle: PuzzleView;
  solved: number;
  count: number;
}

export interface LessonPuzzleInfo {
  solved: number;
  count: number;
  stepDone: boolean;
  step: LessonStep;
  lesson: LessonSummary;
}

export interface RunMove {
  uci: string;
  san: string;
  by: "player" | "opponent";
  purpose?: string;
}

/** undecided = the attempt ended without an exact verdict (no tablebase answer): no success, no XP. */
export type RunStatus = "running" | "won" | "failed" | "undecided";
export type RunReason =
  | "wrong_move"
  | "lost_win"
  | "lost_draw"
  | "stalemate"
  | "too_slow"
  | "mated"
  | "mate"
  | "promoted"
  | "held"
  | "unstoppable"
  | "lost_promotion"
  | "unverified"
  | "line_done";

export interface LessonRun {
  id: string;
  lessonId: string;
  stepId: string | null;
  kind: "goal" | "practice";
  startFen: string;
  /** Current position. */
  fen: string;
  side: Color;
  /** Everything played since ``startFen`` (practice for Black starts with White's move). */
  moves: RunMove[];
  status: RunStatus;
  reason: RunReason | null;
  goal: LessonGoal | null;
  maxMoves: number | null;
  holdMoves: number | null;
  /** Goal: player moves left (mate/promote) or opponent moves left to survive (hold). */
  movesLeft: number | null;
  lineId: string | null;
  lineTitle: string | null;
  mistakes: number;
  hints: number;
  /** tablebase = every verdict so far was an exact tablebase answer; engine = Stockfish stood in; null = nothing
   * judged yet or only a bound from the tables. */
  verifiedBy: "tablebase" | "engine" | "repertoire" | null;
  /** Goal: the piece the player promoted to. */
  promoted: PromotedPiece | null;
}

export interface RunMoveResult {
  /** false = a wrong practice move or a failed goal. */
  ok: boolean;
  reason: RunReason | null;
  player: { uci: string; san: string } | null;
  /** Opponent answer to animate. */
  reply: RunMove | null;
  /** Practice: purpose of the player's (correct) move. */
  purpose: string | null;
  /** Practice: the repertoire move after a wrong one. */
  expected: { uci: string; san: string; purpose: string } | null;
  /** Goal failure: what would have kept the result. */
  best: { uci: string; san: string } | null;
  run: LessonRun;
  step: LessonStep | null;
  lesson: LessonSummary;
  xp: XpGain | null;
}

export type PromotedPiece = "q" | "r" | "b" | "n";

export interface RunHint {
  uci: string;
  san: string;
  purpose: string | null;
  /** What gave the hint: an exact tablebase answer, Stockfish, only a tablebase bound, or the repertoire line. */
  source: "tablebase" | "engine" | "bound" | "repertoire";
  verifiedBy: LessonRun["verifiedBy"];
}

/** Maia prediction of the most common human moves at a level in a repertoire position. */
export interface HumanMoves {
  elo: number;
  moves: { uci: string; san: string; p: number; node: string | null }[];
}

# TomChess

Play a game against a human-like opponent, find the move that changed it, and try that position again. TomChess turns mistakes from your own games into short practice sessions, so you can work on the decisions you actually face.

[Open TomChess](https://sachy.tomasonline.net/) · [Run locally](#run-locally) · [How it works](#how-it-works) · [Licence](#licence-and-credits)

The source is public. The hosted app is **invitation-only**: sign in with a Google account on the allowlist.

## Run locally

1. Download [**compose.yaml**](https://github.com/tkubica12/tomchess/releases/latest/download/compose.yaml) into an empty folder.
2. In that folder, run `docker compose up` (Docker Compose v2+, Linux/amd64).
3. Open [**localhost:8080**](http://localhost:8080). No login, build or Azure account needed.

The first start downloads the images and verifies Maia-3 weights from the authors. One local profile, games, reviews and weights stay in Docker volumes across `docker compose down` and `up`. **Don’t use `down -v`** unless you want to erase them. Keep the app on localhost.

Stockfish reviews and training work without an LLM. Chess.com imports and endgame tablebases need internet access. Switch between Czech and English in Settings.

## On your phone

**Play and review.** Tap a piece and its destination, or drag it. After the game, **Show on the board** jumps to each turning point in the summary. The move list scrolls with the page on your phone. Tap any move to jump back to the board.

<p align="center">
  <a href="docs/screenshots/mobile-game.png"><img src="docs/screenshots/mobile-game.png" width="300" alt="Rated 10+5 game on a phone: White to move after 9...Ke7, with both clocks and the move list under the board"></a>
  <a href="docs/screenshots/mobile-review.png"><img src="docs/screenshots/mobile-review.png" width="300" alt="Dark theme on a phone: the review of 6.Bb5, graded Blunder, with an arrow for 6.Nxe5, Play through lines collapsed and a tip to try another move on the board"></a>
</p>

**Learn while you play.** In a training game the coach grades each move at once. After 7.g3, when 7.Qf7# was on the board, it asks whether you can see the mate you had, and the hint circles your queen. **Show solution** names the mate and draws the arrow.

<p align="center">
  <a href="docs/screenshots/mobile-coach.png"><img src="docs/screenshots/mobile-coach.png" width="300" alt="Training game on a phone: 7.g3 graded Miss, with the question about the missed mate in one and the hint Start with a queen check; the board stays pinned above the card and circles the queen"></a>
  <a href="docs/screenshots/mobile-coach-solution.png"><img src="docs/screenshots/mobile-coach-solution.png" width="300" alt="Dark theme on a phone: the same coach card with the solution, Your queen goes to f7 and it's mate, 7.Qf7#, and an arrow from d5 to f7"></a>
</p>

**Practise and learn.** Stuck on a puzzle or one of your own mistakes? **Hint** gives the idea first, without naming a square. **Another hint** points to the piece and circles it on the board, and only then can you **Show solution**. Everything is in Czech too: here the second hint for a drill from your own game asks whether your g2 pawn could attack the bishop. Lessons start from the first move, such as 1.e4 in the Italian Game.

<p align="center">
  <a href="docs/screenshots/mobile-training.png"><img src="docs/screenshots/mobile-training.png" width="300" alt="Puzzle on a phone with both hints open: The opponent's king is weak, look for an attack that ends in mate; then Think about your queen on b7, start with a check. The queen is circled and Show solution is offered"></a>
  <a href="docs/screenshots/mobile-hint-cs.png"><img src="docs/screenshots/mobile-hint-cs.png" width="300" alt="Czech interface on a phone: a drill from your own game where castling missed a chance. Hint 1 asks whether you can attack a piece that isn't safe, hint 2 circles the pawn on g2 and asks whether it could attack the bishop"></a>
</p>

**See what happened.** After you try one of your own mistakes, or show the solution, the explanation compares three moves from the same position: the best move, your try and the move from your game. Each one has its own line to replay, only as long as the point takes: one trade when that settles it, more moves when the point comes later. It also says whether material you give up comes back, and what to watch for next time. When you play the right moves in the wrong order, it shows what the other order changes, for example which square your opponent's reply takes. The **Position of the day** works the same way: a real position where the move that tempts players of your strength isn't the best one. If your first move was right and a later one wasn't, the lesson starts where it went wrong. After your try, you can play other moves against the bot or ask the coach about it.

<p align="center">
  <a href="docs/screenshots/mobile-explain.png"><img src="docs/screenshots/mobile-explain.png" width="300" alt="Dark theme on a phone: Fix a mistake with the board pinned at the top. Of the tabs Best move, Your try and Game move, Game move says that after 6.Bb5 the opponent moves the bishop to d6, material stays the same and the advantage is gone, with the line 6.Bb5 Bd6 7.Nc3 h6 to replay"></a>
  <a href="docs/screenshots/mobile-position.png"><img src="docs/screenshots/mobile-position.png" width="300" alt="Czech interface on a phone: the Position of the day after a miss, with the theme Deflection and the tabs Lesson, Try differently and Ask the coach. The tempting first idea is g5; the best move is the rook taking on d7"></a>
</p>

<p align="center">
  <a href="docs/screenshots/mobile-lesson.png"><img src="docs/screenshots/mobile-lesson.png" width="300" alt="Italian Game lesson on a phone with an arrow for 1.e4 and the explanation You take the centre and open the way for your queen and the bishop on f1"></a>
</p>

On Android, open the site in Chrome and choose **Add to Home screen** or **Install app**. It's the same progressive web app (PWA) you use on desktop. You still need a connection to play. In **Settings**, choose Czech (the default) or English for both the interface and coach, and select light, dark or system appearance.

## From a game to a lesson

Choose a colour and one of eight difficulty levels. Levels 1–7 are Maia-3, which plays like a person; level 8 is a limited Stockfish. An improving beginner should win most games at level 2, find an even game at level 3 and meet a real challenge from level 5. The levels describe how the bot plays, not an equivalent rating on another site. **Quick start** on the home screen begins a rated 10+5 game with a random colour against the opponent from your last rated game.

- **Rated:** The default is **10+5**: ten minutes each, plus five seconds per move. No hints or evaluations appear during play.
- **Training:** There's no clock and you can take moves back. Right after each of your moves you see its grade, the same one the review will show: a quick estimate is marked **preliminary** until the deeper check confirms it, and one too close to call shows "…". The coach speaks only when it matters: a mate or a capture you missed, a move that let a cheaper piece take one of yours, or an attack that wasn't ready yet. It asks a question first. **Hint** points at the piece to look at, and **Show solution** explains the answer in plain words, with the notation underneath and an arrow on the board. **Show the position** puts the board back to the moment the question is about, even after the bot has replied. Switch comments off to keep just the grades.

<a href="docs/screenshots/desktop-coach.png"><img src="docs/screenshots/desktop-coach.png" width="100%" alt="Desktop training game in the dark theme: 8.Ba6 graded Blunder, with the question, the hint about the bishop on a6 and the solution in the coach card, and Back to the game in its footer"></a>

*After 8.Ba6 the coach warns that the move leaves a piece unprotected. The solution shows how the pawn from b7 takes your bishop.*

TomChess reviews every finished game, even if you close the app. Start replaying as soon as Stockfish finishes. Select any move, by **either player**, to see what it changed: material, the centre, open files, pawn structure, development, king safety and the right to castle. The coach names techniques such as forks (including pawn forks), pins, skewers, discovered attacks and removing a defender, and says how you could have prevented your opponent's trick. Code and Stockfish check every claim first: whether a piece is really loose, whether a trade wins material once all the captures are played, and whether a check leads to mate. After a trade the coach says who gained and why, but only when the line proves it. A winning move that skipped a short forced mate is graded **faster win**. **Next time** tips are tied to a moment in this game, for its main lesson and at most one more. A theme you saw in your last few reviewed games isn't repeated unless it decided this one, and then the coach says it has come up before. When the opening matches a known trap, the coach names it and shows how the bait worked.

The **game summary** tells the story in plain words: who was better after the opening, which move changed that, up to three turning points with a **Show on the board** button, how the game was decided and what to take away. It separates a missed chance from your own mistake, and the final position from the result: you can win on time while standing worse, or resign with the better position.

**Ask the coach** about any position of the review or of an alternative game, in your own words: *What if I castle here?*, *Is that a sacrifice?*, *Could I have played d6 instead?* or *What is my opponent threatening?* Stockfish first plays out every move you mention and the best replies, and keeps going while a winning capture is left, so the answer can tell a real sacrifice from a piece that comes back through a pin. A move that isn't legal is explained, for example a pawn pinned to your king. Show any line from the answer on the board. If the AI service is unavailable, you still get the verified facts.

The board shows the position **after** the selected move. **Material** counts the pieces. **Outlook** shows your side of the Stockfish evaluation, just like the bar and graph. At 50% the position is level; higher is better for you. It isn't a forecast of your result. Both numbers follow the board even when you flip it or explore a variation. A separate dot tracks the variation on the original game graph. Tap **?** for a short guide to the arrows and piece values.

<a href="docs/screenshots/desktop-review.png"><img src="docs/screenshots/desktop-review.png" width="100%" alt="Desktop review in the dark theme: an alternative game from move 6, where 6.Nxe5 is graded Best, with the yellow Alternative game bar and Back to review under the board, and the coach's answer to What if I take on f7 with my knight now?"></a>

*Instead of the game's 6.Bb5, an alternative game tries 6.Nxe5 and the bot answers. Asked about 7.Nxf7+, the coach explains the fork of the king and rook, after Stockfish has checked the line.*

### Would a different move have stopped that pawn?

Suppose you played Black and the game began **1. e4 c5 2. d4 Nc6 3. d5**. The white pawn now attacks your knight on c6.

1. Go back to the position after **2. d4** and ask the coach: *Does 2...e6 prevent 3.d5?* No. The pawn on d4 can still advance. **2...cxd4**, by contrast, takes that pawn.
2. Open **Play through lines** to compare the game with a better choice or a typical human move.
3. Play a different move straight on the board, by dragging or tapping. An **Alternative game** starts there: the same bot answers and you play on, with the coach grading your moves, until you choose **Back to review**. The original game stays intact, and you can resume the alternative game later. Turn off **Opponent replies** to move both sides.

To practise just one decision, choose **Practise move** in **Key moments** or open **Play through lines** on one of your inaccuracies, mistakes, blunders or missed chances. The board goes back to the position before your move and hides the solution. You can ask for a hint, get your move graded and **Try again** if needed. Fixing a mistake earns XP the first time, a little less with a hint.

## What to practise next

- **Your mistakes.** Selected positions return the next day. Solve them to extend the interval to 3, 7 and 14 days. Miss one and it comes back tomorrow. Solved with a hint, it comes back after the same interval, so you can still solve it alone next time. After every try, an explanation compares your move, the move from your game and the best one, with lines checked by Stockfish.
- **Your patterns.** Your profile shows when you make mistakes, which tactics you miss and how time pressure affects your play. Link a Chess.com username to preview and import public games. Your TomChess rating (Glicko-2) tracks each time control category separately. Only rated games played from the starting position in TomChess count, never imports or puzzles.
- **Daily practice.** Combine due positions with fresh Lichess puzzles matched to your level and the weak spots from your recent games and puzzles; when two weaknesses are close, the days take turns. There's also an optional two-to-five-minute **Position of the day**: a real Lichess position where the move Maia predicts will tempt players of your strength isn't the best one (Stockfish); the themes take turns (a sacrifice, a defence, a quiet move, an endgame) with your weak spots, and the positions get a little harder as you solve them alone. After your try, a short lesson explains why the best move works and why the tempting one doesn't. You can try other moves against the bot or ask the coach. A three- or five-minute puzzle rush is there too. Earn XP, levels, streaks and badges without a public leaderboard. A hint costs a few XP, and a puzzle you open a hint for never changes your puzzle rating.
- **Guided lessons.** Study an opening in blocks of up to five decisions, then practise the same branch from memory and choose a middlegame plan. Each move is saved. Studied and unaided moves count separately, so you can revisit just the tricky ones.
- **How to decide.** Compare two similar positions, try both plans on the board and track material through a series of captures. Explore trades, pins, outposts, pawn chains and doubled pawns. In **Mate in three**, first see the mating net, then play the toughest defence before solving the full puzzle and fresh examples. Endgame exercises still use the Lichess tablebase to check whether you've kept a win or a draw.

<a href="docs/screenshots/desktop-home.png"><img src="docs/screenshots/desktop-home.png" width="100%" alt="Desktop home screen in the dark theme with a game in progress, today's practice, a lesson, the rating card and recent games"></a>

<a href="docs/screenshots/desktop-position.png"><img src="docs/screenshots/desktop-position.png" width="100%" alt="Desktop Position of the day in the light theme: instead of the tempting g5, take the bishop on d7 with check. When the king leaves e7 to take your rook, it stops guarding the rook on f7. You can take that rook and come out a bishop ahead in the exchange. The lesson suggests looking for ways to lure a defender away"></a>

<a href="docs/screenshots/desktop-hint.png"><img src="docs/screenshots/desktop-hint.png" width="100%" alt="Desktop drill in the dark theme: after 6.Bb5 from your own game, hint 1 says Have a look at the captures and hint 2 asks whether your knight on f3 could capture something, with the knight circled"></a>

*Return to a game in progress, open a lesson or revisit any of your recent games from the home screen.*

## How it works

| Component | Role |
| --- | --- |
| [Maia-3](https://github.com/CSSLab/maia3) | Predicts moves people might play at a given skill level. It chooses your opponent's moves and provides a human comparison in reviews. |
| [Stockfish 19](https://github.com/official-stockfish/Stockfish) | Evaluates positions, compares candidate moves and calculates continuations, including moves you ask about. A limited Stockfish is also the strongest opponent. |
| [Coach](backend/tomchess/coach) | Code checks board facts, engine lines and forced mates, and decides every grade and lesson. Azure AI Foundry only turns those facts into natural sentences and cites the facts behind each one. A sentence that adds anything is rejected, and the verified wording is used instead. Training comments come from the engine alone. |

The React client runs in the browser. FastAPI owns the position, clocks and result, and runs both engines. Locally it also reviews games in-process. In Azure, Static Web Apps serves the client and Front Door routes API requests to Container Apps Express. A queue-triggered Container Apps Job on Consumption uses the same private image for reviews. Both workloads use managed identity to access Cosmos DB and Queue Storage through an enforced network security perimeter.

<details>
<summary>Development from source (Google sign-in)</summary>

Use **Python 3.13** and **Node.js 24** with npm, as in [CI](.github/workflows/ci.yml). The commands below use PowerShell, starting from the repository root. On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe` and `cp` instead of `Copy-Item`.

**Just running the [tests](#testing-and-documentation)?** Install the dependencies in steps 1 and 2. You can skip `.env`, Google sign-in, Azure and both servers.

### 1. Prepare the API

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

On first setup, run `Copy-Item .env.example .env`. Edit the ignored `backend/.env` before starting the server:

- Set `SESSION_SECRET` to a fresh random secret of at least 32 characters. Keep it private.
- For sign-in, set `GOOGLE_CLIENT_ID` to your own Google **Web application** client ID and `ALLOWED_EMAILS` to a comma-separated list of invited Google accounts. Register `http://localhost:8000` as an authorised JavaScript origin and `http://localhost:8000/auth/google/callback` as the redirect URI. Google sign-in runs on the **API** origin. Keep `FRONTEND_ORIGIN=http://localhost:5173` and `PUBLIC_API_URL=http://localhost:8000`.
- For a quick smoke test, set `ENGINE_MODE=fake`. This uses deterministic substitutes, not meaningful chess analysis. A placeholder client ID only checks startup. `tomchess.main` never enables guest access.

```powershell
.\.venv\Scripts\python.exe -m uvicorn tomchess.main:app --port 8000 --env-file .env
```

Check [health](http://localhost:8000/healthz) and [engine readiness](http://localhost:8000/api/ready?wait=20). Expect `status: ok` with the release `version`, and `ready: true`, respectively. `/api/me` returns `401` until you sign in.

### 2. Start the web app

In a second terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open [localhost:5173](http://localhost:5173). The client defaults to `http://localhost:8000`; set `VITE_API_BASE` in `frontend/.env` only if the API is elsewhere. Never put secrets in `VITE_` variables.

### 3. Enable real analysis and coaching

- **Chess engines:** For `ENGINE_MODE=real`, install CPU PyTorch separately, point `STOCKFISH_PATH` at the Stockfish executable and set `MAIA_CHECKPOINT` to the Maia-3 5M weights, or leave it empty for the pinned download.
- **Coach:** Set `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_DEPLOYMENT` (default `gpt-6.2-sol`) and provide an authorised Microsoft Entra identity through `DefaultAzureCredential`. Optionally set `AZURE_OPENAI_REVIEW_DEPLOYMENT` to write review explanations with a different deployment, and `AZURE_OPENAI_ASK_DEPLOYMENT` (with `AZURE_OPENAI_ASK_EFFORT`, default `low`) to answer free-form coach questions with a different deployment. Without the endpoint, reviews use the verified wording without AI phrasing.
- **Storage:** With `COSMOS_ENDPOINT` and `STORAGE_ACCOUNT_URL` unset, the API processes reviews in-process. The example uses `LOCAL_DATA_FILE` for local persistence; clear it to keep data only in memory. You don't need a separate worker for local development.

</details>

## Testing and documentation

Run the [API tests](backend/tests) from `backend` with `.\.venv\Scripts\python.exe -m pytest`. From `frontend`, run the [client checks](frontend/package.json): `npm run typecheck`, `npm test` and `npm run build`. Browser tests use Edge on Windows or Chrome elsewhere; set `CHROME_BIN` to override the executable. [CI](.github/workflows/ci.yml) also tests the container with real engines, checks API readiness and runs the worker against an empty queue.

The detailed project documents are in **Czech**. They include plans as well as implemented features.

- [Requirements and user scenarios](docs/requirements.md) · [Roadmap and acceptance criteria](docs/roadmap.md)
- [Architecture](docs/architecture.md) · [Game review pipeline](docs/architecture.md#43-rozbor-partie) · [Security and privacy](docs/architecture.md#7-bezpečnost-a-soukromí)
- [Azure deployment](infra/README.md) · [Deployment verification](infra/README.md#přechod-na-vlastní-síť-a-ověření) · [Component licences](docs/architecture.md#8-licence)

Keep player names, email addresses, Chess.com handles, allowlists, private game data, cloud resource identifiers and credentials out of commits, screenshots and logs.

## Versioning

TomChess uses [semantic versioning](https://semver.org/): **MAJOR.MINOR.PATCH**.

- **PATCH** (0.3.0 → 0.3.1) for fixes.
- **MINOR** (0.3.1 → 0.4.0) for new features.
- **MAJOR** (1.x → 2.0.0) for incompatible changes, from 1.0 onwards. Until 1.0, incompatible changes may also go into a MINOR release.

[`VERSION`](VERSION) is the source of truth. Update `backend/tomchess/__init__.py`, both `compose.yaml` image tags and run `npm version X.Y.Z --no-git-tag-version` in `frontend`. [CI](.github/scripts/check_version.py) checks every copy.

After green CI and deployment from `main`, run [Publish standalone images](.github/workflows/local.yml) on that commit. Verify anonymous pulls and local play, tag the deployed commit `vX.Y.Z` and attach `compose.yaml` to the GitHub Release.

## Licence and credits

Copyright (C) 2026 Tomáš Kubica. TomChess is free software under the [GNU Affero General Public License v3.0 only](LICENSE) (`AGPL-3.0-only`), provided without warranty. If you run a modified version over a network, offer its users the corresponding source as required by section 13. **Settings → About** links to the source and shows the release version and the deployed revision.

[Maia-3 code](https://github.com/CSSLab/maia3) is AGPL-3.0. The public images do **not** include the [5M weights](https://huggingface.co/UofTCSSLab/Maia3-5M/tree/b6559de2398d7140b985f28fd2c19fb5e47ddabe). The local API image includes [Stockfish 19](https://github.com/official-stockfish/Stockfish/tree/edb0d9db6731067ec50ce619ff372b463bc4dd5d) with source and GPL-3.0 licence in `/opt/stockfish`, and [python-chess](https://github.com/niklasf/python-chess). The web image includes [chessground](https://github.com/lichess-org/chessground) and [chessops](https://github.com/niklasf/chessops) sources under `/opt/source` (GPL-3.0+), cburnett pieces (GPL-2.0+) and Anybody and Atkinson Hyperlegible Next fonts (SIL OFL 1.1). See `/third-party.txt` on the local web server for licences.

The [Lichess puzzle database](https://database.lichess.org/#puzzles) and [opening names](https://github.com/lichess-org/chess-openings) are CC0. Endgame practice uses the [Lichess tablebase service](https://tablebase.lichess.ovh/).

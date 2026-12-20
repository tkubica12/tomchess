"""The coach: turns verified engine facts into short Czech explanations.

The language model only explains. Facts (evaluations, classes, verified lines) come from the analysis;
answers to questions about other moves are computed by Stockfish first. Every text passes
:func:`validate.check` before it is stored or shown.
"""

from __future__ import annotations

import json
import logging
import re
import time

import chess

from ..analysis.classify import BAD, BEST_EPS, BLUNDER, EXCELLENT, INACCURACY, MISTAKE, ep, other, variant
from ..analysis import motifs
from ..analysis.evaluate import ANALYSIS_VERSION, line_dict
from ..analysis.opening_names import localize
from ..games.rules import build_board
from . import notation
from .validate import Facts, check

log = logging.getLogger(__name__)

CLASS_CZ = {
    "brilliant": "brilantní", "great": "skvělý", "best": "nejlepší", "excellent": "výborný", "good": "dobrý",
    "book": "teorie", "inaccuracy": "nepřesnost", "mistake": "chyba", "blunder": "hrubá chyba",
    "miss": "promarněná šance",
}
REASON_CZ = {
    "forced": "jediný možný tah",
    "book": "známá teorie zahájení",
    "only_move": "jediný tah, který drží pozici",
    "sacrifice": "korektní oběť materiálu",
    "best_move": "tah, který doporučuje engine",
    "missed_mate": "přehlédnutý vynucený mat",
    "allowed_mate": "tah dovolil soupeři vynucený mat",
    "hanging_piece": "tah nechal figuru nekrytou a soupeř ji může vzít",
    "lost_material": "po nejlepší odpovědi soupeře se ztrácí materiál",
    "missed_material": "šlo získat materiál",
    "allowed_fork": "soupeř má vidličku",
    "missed_fork": "šlo zahrát vidličku",
    "missed_win": "z vyhrané pozice se stala nejistá",
}
COLOR_CZ = {"white": "bílý", "black": "černý"}

SYSTEM = """Jsi trenér šachu v aplikaci TomChess pro hráče, kteří mají zhruba 400–800 bodů (chess.com rapid).
Pravidla:
- Piš česky a hráči tykej. Krátce, konkrétně a přátelsky, bez obecných frází.
- Šachy sám nepočítáš. Vycházíš jen z faktů v JSON, které spočítal engine; nic si nedomýšlej.
- Tahy piš přesně tak, jak jsou ve faktech, v české notaci (K král, D dáma, V věž, S střelec, J jezdec, pěšec bez písmene). Žádný jiný tah ani variantu nepiš.
- Mat, zisk či ztrátu materiálu nebo hrozbu zmiň jen tehdy, když vyplývá z faktů.
- Čísla a procenta uváděj jen ta, která jsou ve faktech. Hodnocení enginu v pěšcích neuváděj.
- Procenta „vyhlídky“ jsou očekávané skóre podle enginu (100 % jistá výhra, 50 % vyrovnaná pozice, 0 % jistá prohra). Nenazývej je šancí na výhru; piš třeba „vyhlídky 54 %“ nebo slovy, např. „vyrovnaná pozice“.
- Používej správné české šachové výrazy (figura, pěšec, jezdec, střelec, věž, dáma, král, braní, šach, mat, vidlička, vazba, rošáda), nikdy „kámen“.
- Hráče neoslovuj jménem a nepiš žádné osobní údaje.
- Piš prostý text bez Markdownu (žádné hvězdičky, nadpisy ani odrážky). Tahy s číslem piš jako „4. Jxe5“ nebo „4… Jf6“."""

SHORT_TASK = ("Vysvětli tento tah ve 2–3 větách: co tah udělal, proč je dobrý nebo špatný a co bylo lepší. "
              "U chyby přidej jedno jednoduché pravidlo pro příště. Dobrý tah oceň.")
MORE_TASK = ("Vysvětli tento tah podrobněji v 5–8 větách: myšlenku nebo hrozbu v pozici, co se stane po zahraném tahu "
             "(projdi ověřenou odpověď soupeře), proč je lepší pokračování lepší (projdi jeho první tahy) "
             "a jedno pravidlo pro příště.")
ASK_TASK = ("Odpověz na otázku hráče ve 2–4 větách. Pokud se ptá na konkrétní tah, fakta obsahují jeho propočet "
            "enginem: řekni, jak dobrý je ve srovnání s nejlepším tahem a proč, podle ověřené varianty.")
COMMENT_TASK = ("Okomentuj hráčův právě zahraný tah v tréninkové partii jednou až dvěma krátkými větami "
                "(nejvýš 30 slov). Řekni, co tah udělal; u chyby proč a co bylo lepší, u dobrého tahu ho pochval. "
                "Nepiš procenta ani jiná čísla kromě čísla tahu. Varianty mají čísla tahů; tah s třemi tečkami "
                "hraje černý, nepřipisuj tahy soupeře hráči. Když fakta uvádějí i stejně dobrý jiný tah, nepiš, "
                "že správný byl jen jeden: napiš „například“ a řekni jejich společnou myšlenku.")
REVIEW_TASK = ("Napiš krátké shrnutí partie (2–3 věty) a ke každému klíčovému momentu 2–3 věty výkladu. "
               "Odpověz pouze jako JSON ve tvaru {\"summary\": \"...\", \"moments\": {\"<ply>\": \"...\"}} "
               "s klíči ply z faktů.")


class CoachError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def coach_item_id(game_id: str) -> str:
    return f"coach:{game_id}"


def _pct(x: float) -> int:
    return int(round(x * 100))


def _number_forms(values: list[int]) -> set[str]:
    return {f"{v}%" for v in values}


def _move_label(board: chess.Board, san_cz: str) -> str:
    return f"{board.fullmove_number}. {san_cz}" if board.turn == chess.WHITE else f"{board.fullmove_number}… {san_cz}"


def _numbered(board: chess.Board, cz: list[str]) -> str:
    """``4. Jg5 4… d5 5. exd5``: move numbers make clear which side plays which move."""
    out = []
    for i, san in enumerate(cz):
        white = (board.turn == chess.WHITE) == (i % 2 == 0)
        number = board.fullmove_number + (i + (0 if board.turn == chess.WHITE else 1)) // 2
        out.append(f"{number}. {san}" if white else f"{number}… {san}")
    return " ".join(out)


def _variant_facts(var: dict | None, facts: Facts) -> dict | None:
    if not var or not var.get("moves"):
        return None
    cz = notation.czech_line(chess.Board(var["fen"]), var["moves"])
    facts.add_line(cz, chess.Board(var["fen"]))
    return {"id": var["id"], "tahy": cz}


def move_facts(analysis: dict, game: dict, ply: int) -> tuple[dict, Facts, list[dict]]:
    """Facts about the move played from position ``ply`` (or the position itself at the end)."""
    positions = analysis["positions"]
    pos = positions[ply]
    board = chess.Board(pos["fen"])
    human = game["humanColor"]
    facts = Facts()
    data: dict = {
        "pozice": {"naTahu": COLOR_CZ[pos["turn"]], "hráčHraje": "bílými" if human == "white" else "černými",
                   "fen": pos["fen"]},
    }
    numbers = [_pct(ep(pos["eval"], human))]
    data["pozice"]["vyhlídkyHráče%"] = numbers[0]
    if pos["eval"].get("mate"):
        facts.mate = True
    variants: list[dict] = []
    if ply < len(analysis["moves"]):
        a = analysis["moves"][ply]
        san_cz = notation.to_czech(a["san"])
        facts.add_move(san_cz)
        before, after = _pct(a["epBefore"]), _pct(a["epAfter"])
        numbers += [before, after]
        data["zahranýTah"] = {
            "tah": _move_label(board, san_cz),
            "kdo": "hráč" if a["by"] == "human" else ("soupeř" if game.get("mode") == "imported" else "soupeř (bot)"),
            "známka": CLASS_CZ[a["cls"]],
            "důvody": [REASON_CZ[r] for r in a["reasons"] if r in REASON_CZ],
            "vyhlídkyTáhnoucíhoPřed%": before,
            "vyhlídkyTáhnoucíhoPo%": after,
        }
        if a.get("missedMate"):
            facts.mate = True
            data["zahranýTah"]["přehlédnutýMatVTazích"] = a["missedMate"]
        if a.get("best"):
            data["nejlepšíTah"] = notation.to_czech(a["best"]["san"])
        swing = a.get("materialChange") or {}
        facts.material = max(facts.material, abs(swing.get("played", 0)), abs(swing.get("best", 0)))
        for key, label in (("better", "lepšíPokračování"), ("refutation", "nejlepšíOdpověďSoupeře"),
                           ("human", "běžnýTahHráčůTvéÚrovně"), ("mine", "pokračováníVPartii")):
            var = a.get(key)
            vf = _variant_facts(var, facts)
            if vf:
                data[label] = vf
                variants.append(var)
        refutation = a.get("refutation")
        if refutation and refutation.get("moves"):
            # "5. Jf3 5… Jc6": the played move followed by the reply that punishes it is one verified line.
            facts.add_line([san_cz] + notation.czech_line(chess.Board(refutation["fen"]), refutation["moves"]), board)
    others = []
    for line in pos.get("lines", [])[:3]:
        cz = notation.czech_line(board, line["pv"][:6])
        facts.add_line(cz, board)
        if line.get("mate"):
            facts.mate = True
        others.append({"tahy": cz, "vyhlídkyTáhnoucího%": _pct(ep(line, pos["turn"]))})
        numbers.append(others[-1]["vyhlídkyTáhnoucího%"])
    if others:
        data["nejlepšíVariantyEnginu"] = others
    facts.numbers = _number_forms(numbers)
    return data, facts, variants


def _referenced(text: str, variants: list[dict], fallback: bool) -> list[dict]:
    used = []
    for var in variants:
        if not var or not var.get("moves"):
            continue
        first = notation.bare(notation.czech_line(chess.Board(var["fen"]), var["moves"][:1])[0])
        if re.search(rf"(?<![\w]){re.escape(first)}(?![\w])", text):
            used.append(var)
    if not used and fallback:
        used = [v for v in variants if v and v["id"].endswith(("better", "refutation"))]
    return used


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```\w*\n?|```$", "", raw).strip()
    start, end = raw.find("{"), raw.rfind("}")
    return json.loads(raw[start:end + 1]) if start >= 0 and end > start else {}


def fallback_text(data: dict) -> str:
    """A plain sentence from the facts when the model is unavailable or everything was dropped."""
    played = data.get("zahranýTah")
    if not played:
        return ""
    text = f"Tah {played['tah']} je hodnocen jako {played['známka']}."
    if data.get("nejlepšíTah") and played["známka"] in (CLASS_CZ[c] for c in BAD):
        text += f" Lepší bylo {data['nejlepšíTah']}."
    return text


class Coach:
    def __init__(self, repo, llm, engines, settings, now=lambda: int(time.time() * 1000)):
        self.repo = repo
        self.llm = llm
        self.engines = engines
        self.settings = settings
        self.now = now

    @property
    def enabled(self) -> bool:
        return self.llm is not None and self.llm.enabled

    # ----------------------------------------------------------------- limits

    async def _spend(self, user_id: str) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime(self.now() / 1000))
        item_id = f"usage:{day}"
        for _ in range(3):
            found = await self.repo.get(user_id, item_id)
            if found is None:
                try:
                    await self.repo.create({"id": item_id, "type": "usage", "userId": user_id, "count": 1,
                                            "ttl": 3 * 24 * 3600})
                    return
                except Exception:  # noqa: BLE001 - concurrent create, retry as replace
                    continue
            doc, etag = found
            if doc.get("count", 0) >= self.settings.llm_daily_limit:
                raise CoachError(429, "coach_limit")
            doc["count"] = doc.get("count", 0) + 1
            try:
                await self.repo.replace(doc, etag)
                return
            except Exception:  # noqa: BLE001 - lost a race, read again
                continue

    async def _complete(self, task: str, data: dict, tier: str, max_tokens: int = 1500) -> str:
        if not self.enabled:
            raise CoachError(503, "coach_unavailable")
        prompt = task + "\n\nFakta (JSON):\n" + json.dumps(data, ensure_ascii=False)
        try:
            return await self.llm.complete(SYSTEM, prompt, tier=tier, max_output_tokens=max_tokens)
        except CoachError:
            raise
        except Exception as exc:  # noqa: BLE001 - any model failure is "unavailable" for the player
            log.warning("coach model call failed: %s", type(exc).__name__)
            raise CoachError(503, "coach_unavailable") from exc

    # ------------------------------------------------------------------ review

    async def review(self, game: dict, analysis: dict) -> dict:
        """Summary plus a short text for each key moment; used by the worker after the engine pass."""
        if not self.enabled:
            return {"status": "disabled"}
        human = game["humanColor"]
        moments_data, moment_facts = {}, {}
        all_variants: dict[str, list[dict]] = {}
        for km in analysis["keyMoments"]:
            data, facts, variants = move_facts(analysis, game, km["ply"])
            data["druhMomentu"] = {"good": "povedené rozhodnutí", "missed": "promarněná příležitost",
                                   "practice": "situace k procvičení"}[km["kind"]]
            moments_data[str(km["ply"])] = data
            moment_facts[str(km["ply"])] = facts
            all_variants[str(km["ply"])] = variants
        result = game.get("result") or {}
        summary_facts = Facts()
        for facts in moment_facts.values():
            summary_facts.merge(facts)
        acc_h, acc_b = analysis["accuracy"].get(human), analysis["accuracy"].get(other(human))
        summary_facts.numbers = {f"{v:.0f}%" for v in (acc_h, acc_b) if v is not None}
        data = {
            "partie": {
                "hráčHraje": "bílými" if human == "white" else "černými",
                "výsledek": ("výhra hráče" if result.get("winner") == human else
                             "prohra hráče" if result.get("winner") else "remíza"),
                "důvodKonce": result.get("reason"),
                "početTahů": (len(analysis["moves"]) + 1) // 2,
                "zahájení": localize((analysis.get("opening") or {}).get("name")),
                "přesnostHráče%": None if acc_h is None else round(acc_h),
                "přesnostSoupeře%": None if acc_b is None else round(acc_b),
                "známkyHráče": {CLASS_CZ[k]: v for k, v in analysis["counts"].get(human, {}).items()},
            },
            "klíčovéMomenty": moments_data,
        }
        try:
            raw = await self._complete(REVIEW_TASK, data, "main", max_tokens=2500)
            parsed = _parse_json(raw)
        except (CoachError, ValueError) as exc:
            log.warning("coach review failed: %s", exc)
            return {"status": "error", "at": self.now()}
        summary = check(str(parsed.get("summary", "")), summary_facts).text
        moments = {}
        for key, text in (parsed.get("moments") or {}).items():
            key = str(key)
            if key not in moment_facts:
                continue
            checked = check(str(text), moment_facts[key]).text or fallback_text(moments_data[key])
            moments[key] = {"text": checked, "variants": _referenced(checked, all_variants[key], True),
                            "tier": "main"}
        return {"status": "done", "summary": {"text": summary, "variants": []}, "moments": moments,
                "at": self.now()}

    # ----------------------------------------------------------------- explain

    async def _cached(self, user_id: str, game: dict) -> tuple[dict, str | None]:
        found = await self.repo.get(user_id, coach_item_id(game["gameId"]))
        fresh = {"id": coach_item_id(game["gameId"]), "type": "coach", "userId": user_id, "gameId": game["gameId"],
                 "analysisVersion": ANALYSIS_VERSION, "gameRevision": game["revision"], "explain": {}}
        if found is None:
            return fresh, None
        doc, etag = found
        if doc.get("analysisVersion") != ANALYSIS_VERSION or doc.get("gameRevision") != game["revision"]:
            fresh["_etag"] = etag
            return fresh, etag
        return doc, etag

    async def _store(self, doc: dict, etag: str | None) -> None:
        doc.pop("_etag", None)
        try:
            if etag is None:
                await self.repo.create(doc)
            else:
                await self.repo.replace(doc, etag)
        except Exception:  # noqa: BLE001 - cache only; a lost race just repeats the call later
            log.info("coach cache write skipped")

    async def explain(self, user_id: str, game: dict, analysis: dict, ply: int, more: bool) -> dict:
        if not 0 <= ply < len(analysis["moves"]):
            raise CoachError(422, "invalid_ply")
        key = f"{ply}:{'more' if more else 'short'}"
        cache, etag = await self._cached(user_id, game)
        if key in cache["explain"]:
            return cache["explain"][key]
        data, facts, variants = move_facts(analysis, game, ply)
        await self._spend(user_id)
        tier = "deep" if more else "main"
        raw = await self._complete(MORE_TASK if more else SHORT_TASK, data, tier, max_tokens=2500 if more else 1200)
        text = check(raw, facts).text or fallback_text(data)
        result = {"text": text, "variants": _referenced(text, variants, more), "tier": tier}
        cache["explain"][key] = result
        await self._store(cache, etag)
        return result

    # --------------------------------------------------------------------- ask

    async def ask(self, user_id: str, game: dict, analysis: dict, ply: int, branch: list[str], question: str) -> dict:
        positions = analysis["positions"]
        if not 0 <= ply < len(positions):
            raise CoachError(422, "invalid_ply")
        board = chess.Board(positions[ply]["fen"])
        for uci in branch:
            move = chess.Move.from_uci(uci) if notation.UCI_TOKEN.fullmatch(uci) else None
            if move is None or move not in board.legal_moves:
                raise CoachError(422, "invalid_branch")
            board.push(move)
        if board.is_game_over():
            raise CoachError(422, "game_over_position")
        asked, token = notation.find_move(board, question)
        if asked is None and token is not None:
            return {"question": question, "ply": ply, "moves": branch,
                    "checked": {"text": token, "legal": False},
                    "answer": {"text": f"Tah {token} v této pozici zahrát nejde.", "variants": []}}

        if not await self.engines.ensure_ready(timeout=60):
            raise CoachError(503, "engines_not_ready")
        mover = "white" if board.turn == chess.WHITE else "black"
        human = game["humanColor"]
        facts = Facts()
        top = await self.engines.deep_eval(board, depth=16, max_time_s=1.5, multipv=min(2, board.legal_moves.count()))
        best = line_dict(board, top[0])
        best_cz = notation.czech_line(board, best["pv"][:8])
        facts.add_line(best_cz, board)
        best_ep = ep(best, mover)
        if best.get("mate"):
            facts.mate = True
        fen = board.fen()
        variants = [variant("ask-best", "Nejlepší pokračování", fen, best["pv"], best["pvSan"])]
        data: dict = {
            "otázka": question,
            "pozice": {"naTahu": COLOR_CZ[mover], "hráčHraje": "bílými" if human == "white" else "černými", "fen": fen},
            "nejlepšíTah": {"varianta": best_cz, "vyhlídkyTáhnoucího%": _pct(best_ep)},
        }
        numbers = [_pct(best_ep)]
        checked = None
        if asked is not None:
            if asked.uci() == best["uci"]:
                line = best  # one calculation, one number: the asked move is the engine's choice
            else:
                asked_lines = await self.engines.deep_eval(board, depth=16, max_time_s=1.5, multipv=1,
                                                           root_moves=[asked])
                line = line_dict(board, asked_lines[0]) if asked_lines and asked_lines[0].pv else None
            san_cz = notation.to_czech(board.san(asked))
            facts.add_move(san_cz)
            checked = {"san": board.san(asked), "uci": asked.uci(), "legal": True}
            if line is best:
                data["dotazovanýTah"] = {"tah": san_cz, "hodnocení": "nejlepší tah podle enginu",
                                         "variantaPoNěm": best_cz, "vyhlídkyTáhnoucího%": _pct(best_ep)}
            elif line is not None:
                asked_cz = notation.czech_line(board, line["pv"][:8])
                facts.add_line(asked_cz, board)
                asked_ep = ep(line, mover)
                loss = max(0.0, best_ep - asked_ep)
                verdict = ("stejně dobrý jako nejlepší" if loss <= BEST_EPS or line["uci"] == best["uci"] else
                           "výborný" if loss < EXCELLENT else "dobrý" if loss < INACCURACY else
                           "nepřesnost" if loss < MISTAKE else "chyba" if loss < BLUNDER else "hrubá chyba")
                if line.get("mate"):
                    facts.mate = True
                data["dotazovanýTah"] = {"tah": san_cz, "variantaPoNěm": asked_cz,
                                         "vyhlídkyTáhnoucího%": _pct(asked_ep), "hodnocení": verdict}
                numbers.append(_pct(asked_ep))
                variants.insert(0, variant("ask-move", f"Po {san_cz}", fen, line["pv"], line["pvSan"]))
        elif not branch and ply < len(analysis["moves"]):
            move_data, move_fact, move_variants = move_facts(analysis, game, ply)
            data["zahranýTahVPartii"] = move_data.get("zahranýTah")
            facts.merge(move_fact)
            numbers += [int(n.rstrip("%")) for n in move_fact.numbers]
            variants += move_variants
        facts.numbers = _number_forms(numbers)
        await self._spend(user_id)
        raw = await self._complete(ASK_TASK, data, "main", max_tokens=1500)
        text = check(raw, facts).text
        if not text:
            text = ("Na tohle ti z ověřených výpočtů neumím spolehlivě odpovědět. "
                    f"Engine tu doporučuje {best_cz[0]}.") if best_cz else "Na tohle ti neumím spolehlivě odpovědět."
        return {"question": question, "ply": ply, "moves": branch, "checked": checked,
                "answer": {"text": text, "variants": _referenced(text, variants, True), "tier": "main"}}

    # ----------------------------------------------------------- live comments

    async def comment(self, user_id: str, game: dict, ply: int) -> dict:
        """Short comment on the human move ``ply`` of an active training game (LLM-8, fast tier).

        The move never waits for it: the client asks after the move was accepted and drops stale answers.
        """
        if not self.enabled:
            raise CoachError(503, "coach_unavailable")
        if game.get("mode") != "training":
            raise CoachError(409, "not_training")
        if game.get("status") != "active":
            raise CoachError(409, "game_not_active")
        if not game.get("coachComments"):
            raise CoachError(409, "coach_comments_off")
        moves = game["moves"]
        if not 0 <= ply < len(moves) or moves[ply]["by"] != "human":
            raise CoachError(422, "invalid_ply")
        played = moves[ply]
        item_id = f"comments:{game['gameId']}"
        found = await self.repo.get(user_id, item_id)
        cache, etag = found if found else ({"id": item_id, "type": "comments", "userId": user_id,
                                            "gameId": game["gameId"], "items": {}, "ttl": 14 * 24 * 3600}, None)
        board = build_board(game.get("initialFen"),
                            list(game.get("setupMoves") or []) + [m["uci"] for m in moves[:ply]])
        # After a takeback the same move at the same index can stand in another position: key by both.
        position = board.fen()
        hit = cache["items"].get(str(ply))
        if hit and hit.get("uci") == played["uci"] and hit.get("fen") == position:
            return hit["result"]
        move = chess.Move.from_uci(played["uci"])
        mover = "white" if board.turn == chess.WHITE else "black"
        lines = [line_dict(board, ln) for ln in await self.engines.quick_eval(board, multipv=2, time_s=0.3) if ln.pv]
        best = lines[0] if lines else None
        same = next((ln for ln in lines if ln["uci"] == played["uci"]), None)
        if same is None:
            own = await self.engines.quick_eval(board, multipv=1, time_s=0.2, root_moves=[move])
            same = line_dict(board, own[0]) if own and own[0].pv else None
        cls = None
        facts = Facts()
        label = _move_label(board, notation.to_czech(played["san"]))
        facts.add_move(notation.to_czech(played["san"]))
        data: dict = {"zahranýTah": {"tah": label, "hráčHraje": "bílými" if mover == "white" else "černými"}}
        if best is not None and same is not None:
            loss = max(0.0, ep(best, mover) - ep(same, mover))
            cls = ("best" if loss <= BEST_EPS or same["uci"] == best["uci"] else "excellent" if loss < EXCELLENT
                   else "good" if loss < INACCURACY else "inaccuracy" if loss < MISTAKE
                   else "mistake" if loss < BLUNDER else "blunder")
            data["zahranýTah"]["známka"] = CLASS_CZ[cls]
            reply = notation.czech_line(board, same["pv"][:3])
            facts.add_line(reply, board)
            if len(reply) > 1:
                data["zahranýTah"]["pravděpodobnéPokračování"] = _numbered(board, reply)
            if cls in BAD and best["uci"] != same["uci"]:
                better = notation.czech_line(board, best["pv"][:3])
                facts.add_line(better, board)
                data["lepšíTah"] = _numbered(board, better[:1])
                data["lepšíPokračování"] = _numbered(board, better)
                # Another move about as good as the best: the advice is "for example", not the one right move.
                peer = next((ln for ln in lines[1:] if ln["uci"] not in (best["uci"], same["uci"])
                             and ep(best, mover) - ep(ln, mover) < EXCELLENT), None)
                if peer is not None:
                    alt = notation.czech_line(board, peer["pv"][:1])
                    facts.add_line(alt, board)
                    data["stejněDobrýJeTaké"] = _numbered(board, alt)
            if best.get("mate") or same.get("mate"):
                facts.mate = True
            after = board.copy(stack=False)
            after.push(move)
            loose = [chess.square_name(sq) for sq in motifs.hanging(after, board.turn)]
            if loose:
                data["nekrytéFiguryPoTahu"] = loose
        await self._spend(user_id)
        tier = "fast"
        raw = await self._complete(COMMENT_TASK, data, tier, max_tokens=300)
        text = check(raw, facts).text
        if not text:
            text = f"Tah {label}: {data['zahranýTah'].get('známka', 'zahráno')}."
        result = {"ply": ply, "uci": played["uci"], "san": played["san"], "cls": cls, "text": text,
                  "tier": "fast" if self.settings.azure_openai_fast_deployment else "main"}
        cache["items"][str(ply)] = {"uci": played["uci"], "fen": position, "result": result}
        await self._store(cache, etag)
        return result

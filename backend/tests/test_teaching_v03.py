"""v0.3 coaching regressions on real positions: compact engine windows (FEN + moves + engine numbers)."""
import chess
import pytest

from tomchess.analysis.classify import summarise
from tomchess.coach import teaching


def build(fen: str, color: str, data: list) -> dict:
    """Analysis doc from a window: per ply [eval(cp, mate, wdl), lines[(pv, cp, mate, wdl)], human, played]."""
    board = chess.Board(fen)
    positions = []
    for i, (ev, lines, human, played) in enumerate(data):
        entry = {"ply": i, "fen": board.fen(), "turn": "white" if board.turn else "black",
                 "eval": {"cp": ev[0], "mate": ev[1], "wdl": ev[2]}, "lines": []}
        for pv, cp, mate, wdl in lines:
            replay, sans = board.copy(), []
            for uci in pv:
                sans.append(replay.san(chess.Move.from_uci(uci)))
                replay.push_uci(uci)
            entry["lines"].append({"uci": pv[0], "san": sans[0], "pv": pv, "pvSan": sans, "cp": cp, "mate": mate,
                                   "wdl": wdl, "depth": 20})
        if human:
            entry["human"] = [{"uci": uci, "san": board.san(chess.Move.from_uci(uci)), "p": p} for uci, p in human]
        if played:
            entry["played"] = {"uci": played[0], "san": board.san(chess.Move.from_uci(played[0])), "by": played[1]}
            board.push_uci(played[0])
        positions.append(entry)
    return {"version": 5, "positions": positions, **summarise(positions, color)}


# Corpus windows: (FEN at the window start, player colour, index of the cited move, per-ply engine data).
WINDOWS = {
    "R06": ("1r4r1/p4p2/P1Pp1p1p/2p1p3/2PbPk2/3P1P2/4R1PP/5R1K b - - 0 28", "white", 1,
        [[[-610,None,[0,0,1000]],[[["g8c8","g2g3","f4g5","c6c7","c8c7","e2a2","g5g6","a2a5","c7c6","a5b5"],-610,None,[0,0,1000]],[["b8b3","g2g3","f4g5","e2a2","g8c8","h1g2","g5g6","f3f4","e5f4","g3f4"],-561,None,[0,0,1000]]],[],["b8b2","bot"]],[[-15,None,[2,988,10]],[[["g2g3","f4g5","e2b2","d4b2","f1b1","g8c8","c6c7","c8c7","b1b2","c7c6"],-15,None,[2,988,10]],[["e2b2","d4b2"],-462,None,[0,0,1000]]],[["e2b2",0.526],["g2g3",0.166]],["e2b2","human"]],[[-458,None,[0,0,1000]],[[["d4b2","f1b1","b2c3","b1b7","g8c8","c6c7","c3a5","b7a7","a5c7","a7b7"],-458,None,[0,0,1000]],[["g8c8","b2a2","d4c3","a2c2","c3d4","f1b1","f4e3","c2a2","e3d3","b1b7"],329,None,[1000,0,0]]],[],["d4b2","bot"]],[[-528,None,[0,0,1000]],[[["f1b1","b2c3","b1b7","g8c8","c6c7","c3a5","b7a7","a5c7","a7b7","c7a5"],-528,None,[0,0,1000]],[["g2g3","f4e3"],-623,None,[0,0,1000]]],[["f1b1",0.416],["c6c7",0.403]],["c6c7","human"]]]),
    "B48": ("rn1qkb1r/p3pp1p/2p2np1/8/2B3b1/2N2Q2/PPPP1PPP/R1B1K1NR w KQkq - 2 7", "white", 1,
        [[[173,None,[955,45,0]],[[["f3d3","b8d7","h2h3","g4f5","d3e2","f6d5","c3d5","c6d5","c4d5","a8c8"],173,None,[955,45,0]],[["f3g3","f8g7","g1f3","b8d7","e1g1","g4f3","g3f3","d7e5","f3e2","e5c4"],157,None,[916,84,0]]],[["f3c6",0.213],["f3g3",0.178]],["f3d3","human"]],[[165,None,[937,63,0]],[[["d8d3","c4d3","f6d5","b2b3","d5c3","d2c3","a7a5","h2h3","g4e6","c1b2"],165,None,[937,63,0]],[["b8d7","h2h3","g4f5","d3e2","d7b6","c4b3","f8g7","g1f3","e8g8","e1g1"],176,None,[959,41,0]]],[],["g4f5","bot"]],[[902,None,[1000,0,0]],[[["c4f7","e8f7","d3d8","e7e5","g1f3","f7g7","d8a5","c6c5","a5a4","f5d7"],902,None,[1000,0,0]],[["d3d8","e8d8","h2h3","e7e6","d2d3","h7h5","g1f3","f6d5","c1d2","b8d7"],312,None,[1000,0,0]]],[["d3d8",0.209],["d3f3",0.129]],["d3d8","human"]],[[258,None,[999,1,0]],[[["e8d8","d2d3","e7e6","c1g5","f8e7","g1f3","h7h5","e1d2","b8d7","h1e1"],258,None,[999,1,0]]],[],["e8d8","bot"]]]),
    "B08": ("rnbqkb1r/ppp2ppp/5n2/4p3/8/1BNp4/PPP2PPP/R1BQK1NR w KQkq - 0 6", "white", 1,
        [[[-123,None,[0,283,717]],[[["c2d3","b8c6","g1f3","f8d6","e1g1","h7h6","c1e3","e8g8","h2h3","a7a6"],-123,None,[0,283,717]],[["g1f3","b8c6","c2d3","f8d6","e1g1","e8g8","h2h3","h7h6","c1e3","a7a6"],-126,None,[0,257,743]]],[["c2d3",0.767],["d1d3",0.104]],["d1d3","human"]],[[-183,None,[0,30,970]],[[["d8d3","c2d3","b8c6","c1e3","c8f5","g1f3","f5d3","e1c1","d3g6","c3b5"],-183,None,[0,30,970]],[["b8c6","d3d8","c6d8","g1f3","f8d6","c1g5","h7h6","g5h4","g7g5","h4g3"],-76,None,[1,735,264]]],[],["f6g4","bot"]],[[569,None,[1000,0,0]],[[["b3f7","e8e7","d3c4","d8d7","g1f3","b8c6","e1g1","g4f6","f1e1","d7g4"],569,None,[1000,0,0]],[["d3d8","e8d8","g1f3","f7f6","h2h3","g4h6","c1h6","g7h6","e1c1","f8d6"],105,None,[552,448,0]]],[["d3c4",0.18],["g1f3",0.09]],["g1f3","human"]],[[-62,None,[1,829,170]],[[["d8d3","c2d3","f8d6","h2h3","g4f6","e1g1","b8c6","d3d4","e8g8","f1d1"],-62,None,[1,829,170]],[["b8c6","d3d8","c6d8","h2h3","g4f6","f3e5","f8b4","c1g5","d8e6","g5f6"],58,None,[148,851,1]]],[],["f8c5","bot"]]]),
    "B38A": ("3r1rk1/ppp2ppp/4b3/8/1n1N4/8/PP2QPPP/3RKB1R b K - 5 15", "black", 1,
        [[[713,None,[1000,0,0]],[[["e6a2","f2f4","f8e8","e1f2","e8e2","f1e2","g7g6","d4b5","d8d1","h1d1"],713,None,[1000,0,0]],[["e6d7","f2f3","f8e8","e1f2","c7c5","d4b3","b4c6","e2d2","d7e6","d2c1"],748,None,[1000,0,0]]],[["e6a2",0.381],["f8e8",0.207]],["f8e8","human"]],[[780,None,[1000,0,0]],[[["d4e6","d8d5","d1d5","b4d5","e1d1","e8e6","e2b5","d5b6","f1e2","e6d6"],780,None,[1000,0,0]],[["f2f3","e6a2","e1f2","e8e2","f1e2","a7a6","h1g1"],674,None,[1000,0,0]]],[],["e2d2","bot"]],[[399,None,[1000,0,0]],[[["d8d4","d2e2","b4c6","f2f3","e6d7","e1f2","e8e2","f1e2","g8f8","b2b4"],399,None,[1000,0,0]],[["e6c4","d4e2","b4d3","d2d3","c4d3","h2h4","d3f5","d1d8","e8d8","h4h5"],558,None,[1000,0,0]]],[["e6g4",0.28],["e6a2",0.187]],["e6g4","human"]],[[683,None,[1000,0,0]],[[["d4e2","d8d2","d1d2","g4f5","e1d1","b4a2","e2d4","f5e4","f1c4","a2b4"],683,None,[1000,0,0]],[["f1e2"],371,None,[1000,0,0]]],[],["f1e2","bot"]]]),
    "B38B": ("3rr1k1/ppp2ppp/4b3/8/1n1N4/8/PP1Q1PPP/3RKB1R b K - 7 16", "black", 1,
        [[[399,None,[1000,0,0]],[[["d8d4","d2e2","b4c6","f2f3","e6d7","e1f2","e8e2","f1e2","g8f8","b2b4"],399,None,[1000,0,0]],[["e6c4","d4e2","b4d3","d2d3","c4d3","h2h4","d3f5","d1d8","e8d8","h4h5"],558,None,[1000,0,0]]],[["e6g4",0.28],["e6a2",0.187]],["e6g4","human"]],[[683,None,[1000,0,0]],[[["d4e2","d8d2","d1d2","g4f5","e1d1","b4a2","e2d4","f5e4","f1c4","a2b4"],683,None,[1000,0,0]],[["f1e2"],371,None,[1000,0,0]]],[],["f1e2","bot"]],[[267,None,[1000,0,0]],[[["d8d4","a2a3","d4d2","d1d2","b4d5","f2f3","g4e6","e1f2","c7c6","h2h4"],267,None,[1000,0,0]],[["g4e2","d4e2","d8d2","e1d2","b4a2","e2c3","a2b4","h1e1","e8a8","d2c1"],741,None,[1000,0,0]]],[["g4e2",0.384],["e8e2",0.196]],["g4e2","human"]],[[720,None,[1000,0,0]],[[["d4e2","d8d2","e1d2","e8e7","e2c3","g7g6","d2c1","e7e6","c1b1","e6d6"],720,None,[1000,0,0]],[["d2e2","b4c6","e2e8","d8e8","d4e2","g8f8","d1d2","e8d8","d2d8","c6d8"],679,None,[1000,0,0]]],[],["d4e2","bot"]]]),
    "B47": ("rn3rk1/3p1ppp/2q1pn2/1Q6/1p1B4/5N2/3R1PPP/4R1K1 w - - 4 20", "white", 1,
        [[[-335,None,[0,0,1000]],[[["b5e2","f6e8","e1b1","c6a6","e2d1","b8c6","f3e5","c6e5","d4e5","d7d5"],-335,None,[0,0,1000]],[["b5b4","f6d5","b4b1","f7f6","e1e4","d5e7","h2h4","a8a5","e4e3","c6a6"],-341,None,[0,0,1000]]],[["b5b4",0.615],["b5d3",0.087]],["b5b4","human"]],[[-376,None,[0,0,1000]],[[["f6d5","b4b1","f7f6","e1e4","f8c8","d4b2","d5c3","b2c3","c6c3","e4e1"],-376,None,[0,0,1000]],[["b8a6","b4b1","f6d5","f3g5","f7f5","b1d1","h7h6","g5f3","a6b4","f3e5"],-225,None,[0,2,998]]],[],["f6e4","bot"]],[[5,None,[8,987,5]],[[["d4g7","b8a6","b4e4","c6e4","e1e4","g8g7","d2d7","a6c5","e4g4","g7f6"],5,None,[8,987,5]],[["f3e5","c6c7","d2d1","b8a6","b4b2","f8b8","b2e2","f7f5","d1c1"],-161,None,[0,45,955]]],[["e1e4",0.226],["d2e2",0.169]],["d2e2","human"]],[[-340,None,[0,0,1000]],[[["d7d5","b4b2","b8d7","e2c2","c6a4","c2c7","f8b8","b2c1","e4f6","d4f6"],-340,None,[0,0,1000]],[["b8a6","b4b1","e4c3","d4c3","c6c3","f3e5","d7d6","e2c2","c3b4","c2b2"],-276,None,[0,0,1000]]],[],["e4f6","bot"]]]),
    "B46": ("r1bqk2r/p4ppp/n1pbp3/6B1/Np2n3/5N2/PPPQBPPP/R4RK1 b kq - 1 11", "white", 1,
        [[[-696,None,[0,0,1000]],[[["e4d2","g5d8","d2f3","e2f3","e8d8","f3c6","a8b8","c2c4","b4c3","a4c3"],-696,None,[0,0,1000]],[["d6h2","f3h2","e4d2","g5d8","d2f1","d8a5","f1h2","g1h2","a8b8","b2b3"],-320,None,[0,0,1000]]],[],["e4g5","bot"]],[[-86,None,[0,645,355]],[[["d2g5","e8g8","f1d1","a6c7","g5d8","f8d8","f3e5","c8b7","e5c4","b7a6"],-86,None,[0,645,355]],[["f1d1","d6e7","d2d8","e7d8","d1d8","e8d8","f3g5","d8e7","a2a3","b4a3"],-472,None,[0,0,1000]]],[["f3g5",0.708],["d2g5",0.152]],["f3g5","human"]],[[-878,None,[0,0,1000]],[[["d6h2","g1h2","d8d2","e2f3","d2g5","f3c6","c8d7","c6a8","d7a4","a2a3"],-878,None,[0,0,1000]],[["d8c7","d2d4","d6h2","g1h1","h2e5","d4h4","e5f6","h4h5","h7h6","f2f4"],-96,None,[0,544,456]]],[],["e8g8","bot"]],[[-79,None,[0,720,280]],[[["f1d1","d6e7","d2d8","f8d8","d1d8","e7d8","g5f3","d8f6","a2a3","b4a3"],-79,None,[0,720,280]],[["g5e4","d6e7","f1d1","d8a5","b2b3","a6c7","e2f3","f7f5","e4g3","c7d5"],-117,None,[0,313,687]]],[["g5e4",0.145],["e2a6",0.088]],["g5e4","human"]]]),
    "B33": ("2kr4/pp4R1/2pp1R2/8/n1B5/1KP3P1/8/4r3 b - - 1 30", "white", 1,
        [[[-559,None,[0,0,1000]],[[["a4c5","b3c2","a7a5","g3g4","d6d5","c4f1","d8h8","f6f2","c5e4","g7e7"],-559,None,[0,0,1000]],[["e1a1","c4f1","a4c5","b3b2","a1e1","f6f2","d8e8","g3g4","e1e7","g7e7"],-406,None,[0,0,1000]]],[],["b7b5","bot"]],[[-364,None,[0,0,1000]],[[["c4f1","a4c5","b3a3","c8b8","f1g2","d8d7","f6f8","b8c7","g7d7","c7d7"],-364,None,[0,0,1000]],[["c4d3","a4c5","b3c2","c5d3","c2d3","d8d7","g7g8","c8c7","g3g4","d7e7"],-427,None,[0,0,1000]]],[["c4e6",0.575],["c4d3",0.198]],["c4e6","human"]],[[-770,None,[0,0,1000]],[[["e1e6","f6e6","a4c5","b3b4","c5e6","g7a7","c8b8","a7h7","e6c7","g3g4"],-770,None,[0,0,1000]],[["c8b8","e6g4","a4c5","b3c2","a7a5","f6f7","d8h8","c2d2","e1g1","g4f5"],-363,None,[0,0,1000]]],[],["c8b8","bot"]],[[-400,None,[0,0,1000]],[[["e6g4","a4c5","b3a2","e1e3","g4h5","e3c3","g3g4","b5b4","g4g5","b4b3"],-400,None,[0,0,1000]],[["b3c2","e1e2","c2c1","a4c5","e6g4","e2e3","g4f5","e3e1","c1d2","d8e8"],-427,None,[0,0,1000]]],[["f6f7",0.378],["g3g4",0.088]],["e6h3","human"]]]),
    "B36": ("r2q1rk1/ppp1bpp1/2np1n1p/4p3/2P1P2B/2N2N2/PPP1QPPP/R4RK1 b - - 0 10", "white", 1,
        [[[3,None,[15,974,11]],[[["f6d7","h4e7","d8e7","c3d5","e7d8","g2g3","a7a5","a1d1","d7c5","b2b3"],3,None,[15,974,11]],[["c6d4","f3d4","e5d4","h4f6","e7f6","c3d5","f8e8","e2f3","f6g5","g2g3"],12,None,[21,972,7]]],[],["c6d4","bot"]],[[21,None,[31,964,5]],[[["f3d4","e5d4","h4f6","e7f6","c3d5","f8e8","a1d1","c7c6","d5f6","d8f6"],21,None,[31,964,5]],[["e2d3","d4e6","g1h1","c7c6","f3g1","e6f4","d3f3","a7a6","a2a4","f4e6"],-25,None,[4,960,36]]],[["f3d4",0.288],["e2e3",0.166]],["e2d2","human"]],[[-276,None,[0,0,1000]],[[["f6e4","c3e4","d4f3","g2f3","e7h4","d2d5","b7b6","g1h1","g8h8","d5c6"],-276,None,[0,0,1000]],[["d4f3","g2f3","f6e4","f3e4","e7h4","a1d1","d8d7","g1h1","h4g5","d2d3"],-205,None,[0,10,990]]],[],["d4f3","bot"]],[[-197,None,[0,12,988]],[[["g2f3","f6e4","f3e4","e7h4","g1h1","d8d7","f1g1","h4g5","d2e2","f7f5"],-197,None,[0,12,988]],[["g1h1","f3d2"],-1092,None,[0,0,1000]]],[["g2f3",0.748],["g1h1",0.252]],["g1h1","human"]]]),
    "B03": ("2kr2nr/1pp2ppp/p1n3Q1/3N4/1bBP1Bb1/5N2/PP3PPP/R4RK1 b - - 0 16", "white", 1,
        [[[220,None,[997,3,0]],[[["h7g6","f3g5","g8e7","d5e7","b4e7","g5f7","d8d4","f7h8","d4f4","b2b3"],220,None,[997,3,0]],[["f7g6","f3e5","g8f6","d5f6","c6e5","f4e5","g7f6","e5f6","h8f8","f6d8"],395,None,[1000,0,0]]],[],["h7g6","bot"]],[[217,None,[997,3,0]],[[["f3g5","f7f6","d5b4","c6b4","g5f7","d8d4","f7h8","d4c4","f1e1","g4d7"],217,None,[997,3,0]],[["d5b4","c6b4","f3e5","d8d4","f4g3","g4e6","c4e6","f7e6","a2a3","b4d5"],138,None,[872,128,0]]],[["f4c7",0.293],["d5b4",0.142]],["f4c7","human"]],[[-195,None,[0,8,992]],[[["d8d5","c4d5","c8c7","f3e5","c6e5","d4e5","b4d2","f2f3","g4d7","f1d1"],-195,None,[0,8,992]],[["g4f3","c7d8","f3d5","c4d5","c6d8","a1c1","c8b8","f1d1","g8e7","d5f3"],-163,None,[0,39,961]]],[],["d8d7","bot"]],[[584,None,[1000,0,0]],[[["f3e5","c6e5","c7e5","f7f6","e5g3","b4d6","d5b6","c8c7","b6d7","d6g3"],584,None,[1000,0,0]],[["c7f4","b4a5","f3e5","c6e5","f4e5","b7b5","c4b3","g4e6","f1c1","c8b7"],313,None,[1000,0,0]]],[["d5b6",0.165],["f3e5",0.162]],["d5b6","human"]]]),
    "Q48": ("rn1qkb1r/p3pp1p/2p2np1/8/2B3b1/2NQ4/PPPP1PPP/R1B1K1NR b KQkq - 3 7", "white", 1,
        [[[165,None,[937,63,0]],[[["d8d3","c4d3","f6d5","b2b3","d5c3","d2c3","a7a5","h2h3","g4e6","c1b2"],165,None,[937,63,0]],[["b8d7","h2h3","g4f5","d3e2","d7b6","c4b3","f8g7","g1f3","e8g8","e1g1"],176,None,[959,41,0]]],[],["g4f5","bot"]],[[902,None,[1000,0,0]],[[["c4f7","e8f7","d3d8","e7e5","g1f3","f7g7","d8a5","c6c5","a5a4","f5d7"],902,None,[1000,0,0]],[["d3d8","e8d8","h2h3","e7e6","d2d3","h7h5","g1f3","f6d5","c1d2","b8d7"],312,None,[1000,0,0]]],[["d3d8",0.209],["d3f3",0.129]],["d3d8","human"]],[[258,None,[999,1,0]],[[["e8d8","d2d3","e7e6","c1g5","f8e7","g1f3","h7h5","e1d2","b8d7","h1e1"],258,None,[999,1,0]]],[],["e8d8","bot"]],[[283,None,[1000,0,0]],[[["g1f3","e7e6","d2d3","h7h5","c1g5","f8e7","e1c1","f6d5","h2h3","d5c3"],283,None,[1000,0,0]],[["d2d3","e7e6","c1g5","f8e7","g1f3","h7h5","e1c1","f6d5","h2h3","h5h4"],279,None,[1000,0,0]]],[["c4f7",0.411],["g1f3",0.167]],["c4f7","human"]]]),
    "R17": ("rnbqk2r/p4ppp/1p2pn2/2Np4/4P3/5N2/P1P2PPP/1RBQKB1R b Kkq - 0 9", "black", 1,
        [[[-37,None,[3,938,59]],[[["b6c5","e4d5","e8g8","d5d6","c8a6","c2c4","b8c6","c1e3"],-37,None,[3,938,59]],[["e8g8","e4e5","b6c5","e5f6","d8f6","f1b5","c8d7","e1g1","d7b5","b1b5"],461,None,[1000,0,0]]],[["b6c5",0.91],["f6e4",0.013]],["b6c5","human"]],[[-33,None,[2,953,45]],[[["f1b5","c8d7","e4d5","f6d5","c1d2","d7b5","b1b5","e8g8","e1g1","c5c4"],-33,None,[2,953,45]],[["e4d5","e8g8","d5d6","c8a6","c1b2","a6f1","b2f6","d8f6","e1f1","f8d8"],-44,None,[1,925,74]]],[],["b1b8","bot"]],[[-624,None,[0,0,1000]],[[["a8b8","c1f4","b8b4","c2c4","e8g8","e4e5","f6e4","f1d3","c8b7","d1c2"],-624,None,[0,0,1000]],[["d8a5","c1d2","a5d2","f3d2","a8b8","e4e5","f6d7","f1e2","d7e5","e1g1"],668,None,[1000,0,0]]],[["a8b8",0.798],["e8g8",0.035]],["a8b8","human"]],[[-603,None,[0,0,1000]],[[["e4e5","f6e4","f3d2","e4c3","d1g4","e8g8","g4h3","c3a2","f1d3","h7h6"],-603,None,[0,0,1000]],[["c2c4","d8a5","d1d2","a5d2","f3d2","f6e4","d2e4","d5e4","e1d2","f7f6"],-621,None,[0,0,1000]]],[],["e4d5","bot"]]]),
    "N35": ("3r1rk1/p1p2ppp/2N2n2/8/8/2PbP3/P4PPP/R1B1R1K1 b - - 2 14", "black", 1,
        [[[153,None,[943,57,0]],[[["d8d7","f2f3","f8e8","e3e4","f6d5","c1d2","d5b6","d2f4","b6c4","a1d1"],153,None,[943,57,0]],[["d8a8","f2f3","d3b5","c6d4","f8b8","e3e4","b5d7","c1f4","f6e8","e1d1"],224,None,[999,1,0]]],[["d8d6",0.63],["f6e4",0.079]],["d8d6","human"]],[[534,None,[1000,0,0]],[[["c6e7","g8h8","c1a3","d6d7","e7g6","h7g6","a3f8","f6e4","f2f3","e4c3"],534,None,[1000,0,0]],[["c6d4","c7c5","e1d1","d3g6","c1a3","f6e4","f2f3"],67,None,[144,856,0]]],[],["c6a7","bot"]],[[-513,None,[0,0,1000]],[[["d6a6","f2f3","a6a7","a2a4","f8a8","a4a5","d3b5","e1d1","b5e8","e3e4"],-513,None,[0,0,1000]],[["f8a8","e3e4","f6e4","c1e3","e4c3","a2a4","d6a6","a1a3","c3e2","g1h1"],-19,None,[2,985,13]]],[["f6e4",0.312],["f8d8",0.187]],["c7c5","human"]],[[37,None,[33,966,1]],[[["e1d1","f8a8","a7c6","f6e4","c1b2","d3c2","d1d6","e4d6","c6e7","g8f8"],37,None,[33,966,1]],[["c3c4","d6a6","a7b5","f6e4","f2f3","d3c4","b5a3","e4d6","a3c4","d6c4"],31,None,[24,975,1]]],[],["e1d1","bot"]]]),
    "N01": ("8/1R6/pQp5/k7/5P2/1p4K1/8/8 b - - 1 45", "white", 1,
        [[[None,1,[1000,0,0]],[[["a5a4","b6a6"],None,1,[1000,0,0]]],[],["a5a4","bot"]],[[None,1,[1000,0,0]],[[["b6a6"],None,1,[1000,0,0]],[["b6b4"],None,1,[1000,0,0]]],[["b6b3",0.476],["b6b4",0.223]],["b6b3","human"]],[[None,1,[1000,0,0]],[[["a4a5","b3a2"],None,1,[1000,0,0]]],[],["a4a5","bot"]],[[None,1,[1000,0,0]],[[["b3a2"],None,1,[1000,0,0]],[["b3b4"],None,1,[1000,0,0]]],[["b3b4",0.329],["b3b6",0.199]],["b3b4","human"]]]),
    "M04": ("r7/1bQ5/p3p1p1/2kpP3/8/2N5/PPP2PPP/R4RK1 b - - 0 19", "white", 1,
        [[[None,8,[1000,0,0]],[[["b7c6","c3a4","c5d4","a1d1","d4e4","a4c5","e4f5","c7f7","f5e5","f7e6"],None,8,[1000,0,0]],[["c5d4","a1d1"],None,1,[1000,0,0]]],[],["c5d4","bot"]],[[None,1,[1000,0,0]],[[["a1d1"],None,1,[1000,0,0]],[["f1d1"],None,1,[1000,0,0]]],[["c7b7",0.838],["a1d1",0.06]],["c7b7","human"]],[[None,7,[1000,0,0]],[[["d4e5","b7a8","e5d6","a8d8","d6c6","f1e1","e6e5","e1e5","g6g5","e5e6"],None,7,[1000,0,0]],[["a8a7","b7a7","d4e5","a7b8","e5f5","b8f8","f5g4","h2h3","g4g5","f2f4"],None,7,[1000,0,0]]],[],["a8f8","bot"]],[[None,3,[1000,0,0]],[[["b7c7","f8f2","g1f2","g6g5","a1d1"],None,3,[1000,0,0]],[["f1e1","f8b8","b7c7","b8b2","a1d1"],None,3,[1000,0,0]]],[["b7a6",0.289],["b7b4",0.21]],["b7a6","human"]]]),
    "C04": ("r1b1kb1r/2p1qppp/p3pn2/3pN3/3P4/2N5/PPP2PPP/R1BQ1RK1 w kq - 2 10", "white", 1,
        [[[116,None,[669,331,0]],[[["f1e1","h7h6","c3a4","f6d7","c1f4","d7e5","f4e5","e7d8","a1c1","d8d7"],116,None,[669,331,0]],[["c1g5","h7h6"],94,None,[430,570,0]]],[["c1g5",0.327],["e5c6",0.324]],["c1g5","human"]],[[122,None,[727,273,0]],[[["e7d8","c3a4","h7h6","g5h4","g7g5","h4g3","f8g7","f2f3","e8g8","a4c5"],122,None,[727,273,0]],[["e7d6","c3a4"],124,None,[747,253,0]]],[],["g7g6","bot"]],[[809,None,[1000,0,0]],[[["e5c6","h7h6","c6e7","h6g5","e7c6","f8d6","c6e5","d6e5","d4e5","f6d7"],809,None,[1000,0,0]],[["d1f3","f8g7","e5g4","c8b7","g4f6","e8d8","a1e1","b7c6","h2h4","h7h6"],784,None,[1000,0,0]]],[["g5f6",0.277],["e5c6",0.205]],["d1f3","human"]],[[717,None,[1000,0,0]],[[["f8g7","e5g4","c8b7","g4f6","e8d8","f6h7","f7f6","g5f6","g7f6","h7f6"],717,None,[1000,0,0]],[["f6g4","g5e7","g4e5","f3g3","e5f3","g2f3","h7h5","g3c7","f8e7","c7c6"],850,None,[1000,0,0]]],[],["e7d7","bot"]]]),
    "P05A": ("r4rk1/ppp2ppp/6b1/3pP3/4p1P1/1P2P2P/PBP2P2/R3R1K1 b - - 1 17", "black", 1,
        [[[32,None,[26,973,1]],[[["f7f5","e5f6","g7f6","e1d1","a8d8","c2c4","d5c4","d1d8","f8d8","b2f6"],32,None,[26,973,1]],[["a8d8","e1d1","f7f6","e5f6","g7f6","c2c4","d5c4","d1d8","f8d8","b2f6"],32,None,[26,973,1]]],[["f8e8",0.225],["a8e8",0.2]],["f7f5","human"]],[[37,None,[34,965,1]],[[["e5f6","g7f6","a1d1","a8d8","c2c4","d5c4","d1d8","f8d8","b2f6","d8d6"],37,None,[34,965,1]],[["e5e6","f5g4","h3g4","a8e8","a1d1","c7c6","c2c4","e8e6","c4d5","c6d5"],-2,None,[4,991,5]]],[],["g4f5","bot"]],[[-173,None,[0,20,980]],[[["g6f5","b2a3","f8f7","h3h4","f5e6","a1d1","a8e8","f2f4","e4f3","g1f2"],-173,None,[0,20,980]],[["f8f5","e1d1","g6f7","c2c4","c7c6","g1g2","f5g5","g2h2","g5h5","a1c1"],-151,None,[0,60,940]]],[["g6f5",0.814],["f8f5",0.153]],["g6f5","human"]],[[-179,None,[0,14,986]],[[["h3h4","f5e6","f2f4","e4f3","g1f2","c7c5","a1d1","a8e8","a2a4","h7h6"],-179,None,[0,14,986]],[["b2a3","f8f7","h3h4","f5e6","a1d1","f7f5","f2f4","e4f3","g1f2","f5e5"],-192,None,[0,7,993]]],[],["e1e2","bot"]]]),
    "P05B": ("8/7k/8/3p3K/2p1pP2/B1P5/8/8 b - - 0 41", "black", 1,
        [[[686,None,[1000,0,0]],[[["e4e3","a3c1","e3e2","c1d2","h7g7","h5g4","g7f6","d2e1","f6e6","g4f3"],686,None,[1000,0,0]],[["d5d4","c3d4","e4e3","a3c1","e3e2","c1d2","h7g7","h5g4","e2e1q","d2e1"],725,None,[1000,0,0]]],[["e4e3",0.703],["d5d4",0.216]],["e4e3","human"]],[[658,None,[1000,0,0]],[[["a3c1","e3e2","c1d2","h7g7","h5g4","e2e1q","d2e1","g7f6","g4f3","f6g6"],658,None,[1000,0,0]],[["a3c5","e3e2","c5f2","d5d4","f2e1","d4c3","e1c3","h7g8","h5g6","g8f8"],657,None,[1000,0,0]]],[],["f4f5","bot"]],[[-680,None,[0,0,1000]],[[["e3e2","h5g5","e2e1q","a3b4","e1e5","g5g4","e5f6","g4f4","f6h4","f4e5"],-680,None,[0,0,1000]],[["d5d4","a3c1","h7g7","c3d4","g7f6","h5g4","e3e2"],684,None,[1000,0,0]]],[["e3e2",0.855],["d5d4",0.07]],["e3e2","human"]],[[-800,None,[0,0,1000]],[[["f5f6","e2e1q","f6f7","e1e5","h5g4","e5g7","g4f5","g7f7","f5e5","h7g6"],-800,None,[0,0,1000]],[["a3b4","e2e1q","h5g5","d5d4","b4d6","d4c3","d6h2","c3c2","h2f4","e1e4"],-883,None,[0,0,1000]]],[],["f5f6","bot"]]]),
    "G44": ("r3r1k1/p4pp1/2p4p/1pn5/3K4/N4P2/P1Q3qP/1R1R4 b - - 8 30", "white", 1,
        [[[-1441,None,[0,0,1000]],[[["g2f3","d1d3","c5d3","c2d1","a8d8","d4c3"],-1441,None,[0,0,1000]],[["e8e2","c2e2","g2e2","d4c5","e2e7","c5c6","a8c8","c6b5","e7a3","b1c1"],-1206,None,[0,0,1000]]],[],["g2g5","bot"]],[[-1121,None,[0,0,1000]],[[["a3b5","c6b5","d4c3","a8c8","c3b2","g5f6","b2a3","f6b6","c2d2","a7a5"],-1121,None,[0,0,1000]],[["a3c4","c5a4","c2a4","b5a4","d4c3","g5f6","c3b4","c6c5","b4a4","f6a6"],-1139,None,[0,0,1000]]],[["c2c5",0.333],["d4c3",0.106]],["c2c5","human"]],[[None,-1,[0,0,1000]],[[["g5e3"],None,-1,[0,0,1000]],[["a8d8","d4c3","g5c5","c3b2","e8e2","d1d2","d8d2","a3c2","c5c2","b2a3"],None,-6,[0,0,1000]]],[],["a8d8","bot"]],[[None,-5,[0,0,1000]],[[["d4c3","g5c5","c3b2","e8e2","b2b3","e2e3","d1d3","e3d3","b3b2","c5c3"],None,-5,[0,0,1000]],[["c5d6","g5e3"],None,-1,[0,0,1000]]],[["d4c3",0.84],["c5d5",0.121]],["d4c3","human"]]]),
    "G03": ("2kr2nr/1pB2pp1/p1n3p1/3N4/1bBP2b1/5N2/PP3PPP/R4RK1 b - - 0 17", "white", 1,
        [[[-195,None,[0,8,992]],[[["d8d5","c4d5","c8c7","f3e5","c6e5","d4e5","b4d2","f2f3","g4d7","f1d1"],-195,None,[0,8,992]],[["g4f3","c7d8","f3d5","c4d5","c6d8","a1c1","c8b8","f1d1","g8e7","d5f3"],-163,None,[0,39,961]]],[],["d8d7","bot"]],[[584,None,[1000,0,0]],[[["f3e5","c6e5","c7e5","f7f6","e5g3","b4d6","d5b6","c8c7","b6d7","d6g3"],584,None,[1000,0,0]],[["c7f4","b4a5","f3e5","c6e5","f4e5","b7b5","c4b3","g4e6","f1c1","c8b7"],313,None,[1000,0,0]]],[["d5b6",0.165],["f3e5",0.162]],["d5b6","human"]],[[-105,None,[0,439,561]],[[["c8c7","b6d7","g4f3","d7e5","c6e5","d4e5","f3c6","c4f7","g8e7","a1c1"],-105,None,[0,439,561]]],[],["c8c7","bot"]],[[-90,None,[0,625,375]],[[["b6d7","g4f3","a2a3","b4d6","d7e5","f3e4","f2f4","g8h6","c4f7","h6f7"],-90,None,[0,625,375]],[["d4d5","c6d4"],-502,None,[0,0,1000]]],[["b6d7",0.909],["b6a8",0.041]],["b6d7","human"]]]),
    "M52": ("r5k1/2p3pp/6b1/3P2Bn/7P/P4r2/4K1q1/R2Q4 w - - 0 29", "black", 1,
        [[[None,-1,[0,0,1000]],[[["e2e1","f3f1"],None,-1,[0,0,1000]]],[],["e2e1","bot"]],[[None,-1,[0,0,1000]],[[["f3f1"],None,-1,[0,0,1000]],[["g2f2"],None,-1,[0,0,1000]]],[["f3f1",0.311],["a8e8",0.118]],["g2f1","human"]],[[None,-3,[0,0,1000]],[[["e1d2","f1d3","d2c1","d3c3","d1c2","c3c2"],None,-3,[0,0,1000]]],[],["e1d2","bot"]],[[None,-3,[0,0,1000]],[[["f1d3","d2c1","d3c3","d1c2","c3c2"],None,-3,[0,0,1000]],[["f3d3","d2c2","d3d1","c2c3","f1d3","c3b4","a8b8","b4a4","d3b5"],None,-5,[0,0,1000]]],[["f1f2",0.185],["f1d1",0.177]],["f1d3","human"]]]),
    "T37": ("rnb1kbnr/ppp1pppp/8/5q2/8/2N2N2/PPPP1PPP/R1BQKB1R b KQkq - 3 4", "white", 1,
        [[[127,None,[751,249,0]],[[["g8f6","d2d4","c7c6","f1d3","f5a5","c1d2","c8g4","h2h3","a5h5","d3e2"],127,None,[751,249,0]],[["c7c6","d2d4","g8f6","f1d3","f5a5","c1d2","c8g4","h2h3","g4h5","g2g4"],127,None,[754,246,0]]],[],["e7e6","bot"]],[[186,None,[971,29,0]],[[["d2d4","g8f6","f1d3","f5a5","e1g1","b8d7","f1e1","f8e7","d1e2","e8g8"],186,None,[971,29,0]],[["c3b5","b8a6","d2d4","c7c6","f1d3","f5h5","d3e2","h5d5","b5c3","d5a5"],165,None,[936,64,0]]],[["f1b5",0.245],["d2d4",0.182]],["f1d3","human"]],[[78,None,[291,708,1]],[[["f5a5","e1g1","g8f6","f1e1","f8e7","b2b3","c8d7","c1b2","c7c5","f3e5"],78,None,[291,708,1]],[["f5c5","e1g1","g8f6","c3e4","c5a5","c2c3","b8d7","f1e1"],121,None,[706,294,0]]],[],["f5f6","bot"]],[[134,None,[803,197,0]],[[["d3c4","f6d8","d1e2","f8e7","d2d4","g8f6","c1g5","c7c6","e1c1","b8d7"],134,None,[803,197,0]],[["d1e2","f8d6","d3b5","c8d7","d2d4","h7h6","b5d3","f6e7","e1g1","g8f6"],118,None,[678,322,0]]],[["e1g1",0.409],["d3b5",0.147]],["e1g1","human"]]]),
    "F01A": ("rn1qkbnr/ppp3pp/3p4/4pb2/2B5/5N2/PPPP1PPP/RNBQ1RK1 b kq - 1 5", "white", 1,
        [[[97,None,[464,536,0]],[[["f8e7","b1c3"],97,None,[464,536,0]],[["g8f6","d2d4","e5e4","f3h4","f5g4","d1e1","d6d5","c4b3","f8e7","f2f3"],106,None,[564,436,0]]],[],["d6d5","bot"]],[[144,None,[857,143,0]],[[["c4b3","b8c6","f3e5","c6e5","f1e1","d8f6","d2d4","e8c8","d4e5","f6g6"],144,None,[857,143,0]],[["c4e2","f8d6","d2d4","e5e4","f3e5","b8c6","e5c6","b7c6","c2c4","d8h4"],22,None,[38,955,7]]],[["c4b3",0.395],["c4b5",0.339]],["c4b3","human"]],[[163,None,[931,69,0]],[[["b8c6","f3e5","c6e5","f1e1","d8f6","d2d4","e8c8","d4e5","f6g6","b1c3"],163,None,[931,69,0]],[["f5g4","h2h3","g4f3","d1f3","g8f6","d2d4","e5e4","f3d1","f8e7","c2c4"],187,None,[973,27,0]]],[],["e5e4","bot"]],[[251,None,[998,2,0]],[[["f3d4","d8f6","b3d5","c7c6","d4f5","c6d5","f5e3","f6f7","d2d4","g8f6"],251,None,[998,2,0]],[["f1e1","b8c6","b1c3","f8e7","c3d5","e4f3","d1f3","c6d4","f3f4","d4b3"],189,None,[975,25,0]]],[["f3e5",0.468],["f3d4",0.313]],["f3e5","human"]]]),
    "F01B": ("2kr3r/pp1bq2p/2p2Bp1/8/8/1B6/PPP1QPPP/R4RK1 b - - 0 17", "white", 1,
        [[[-654,None,[0,0,1000]],[[["e7e2","h2h3","h8f8","f6d8","c8d8","a1e1","e2h5","e1e3","d8c7","f1e1"],-654,None,[0,0,1000]],[["e7f6","e2e3","a7a6","c2c3","h8e8","e3h6","c6c5","b3d5"],113,None,[659,341,0]]],[],["e7f6","bot"]],[[111,None,[634,366,0]],[[["e2e3","a7a6","c2c3","h7h5","a1e1","h8e8","e3h6","d7e6","b3e6","e8e6"],111,None,[634,366,0]],[["c2c3","h8e8","e2c4","d7e6","c4a4","e6b3","a2b3","a7a6","a1d1","f6e6"],60,None,[116,884,0]]],[["a1d1",0.312],["c2c3",0.134]],["c2c3","human"]],[[60,None,[116,884,0]],[[["h8e8","e2c4","d7e6","c4a4","e6b3","a2b3","a7a6","a1d1","f6e6","h2h3"],60,None,[116,884,0]],[["a7a5","e2c4","h8e8","a1e1","c8c7","h2h4","h7h6","c4a4","b7b6","a4c4"],116,None,[690,310,0]]],[],["h7h5","bot"]],[[121,None,[747,253,0]],[[["e2e3","a7a6","a1e1","h8e8","e3h6","h5h4","h2h3","e8h8","h6c1","h8e8"],121,None,[747,253,0]],[["f2f4","h8e8","e2f2","d7f5","a1e1","b7b6","e1e8","d8e8","f1e1","e8e1"],115,None,[686,314,0]]],[["a1d1",0.293],["b3c2",0.117]],["a1d1","human"]]]),
}


def texts(analysis: dict, ply: int, lang: str) -> tuple[str, str, str]:
    m = analysis["moves"][ply]
    lesson = teaching._lesson(analysis, ply, lang)
    return lesson.point, lesson.habit, teaching._decision(analysis, m, False, m["by"] == "human", lang == "en")


EVEN, WHITE_MATES = [30, None, [60, 900, 40]], [None, 1, [1000, 0, 0]]
BLACK_BETTER = [-60, None, [10, 850, 140]]
# V03-05: 1.e4 e5 2.Bc4 c6 3.Qh5 Nf6 4.Qh3? while 4.Qxf7# mates.
QH3 = build(chess.STARTING_FEN, "white", [
    [EVEN, [[["e2e4", "e7e5"], 30, None, [60, 900, 40]]], [], ["e2e4", "human"]],
    [EVEN, [[["e7e5", "f1c4"], 30, None, [60, 900, 40]]], [], ["e7e5", "engine"]],
    [EVEN, [[["f1c4", "g8f6"], 30, None, [60, 900, 40]]], [], ["f1c4", "human"]],
    [EVEN, [[["g8f6", "d2d3"], 30, None, [60, 900, 40]]], [], ["c7c6", "engine"]],
    [EVEN, [[["d1h5", "d8e7"], 40, None, [70, 890, 40]]], [], ["d1h5", "human"]],
    [EVEN, [[["d8e7", "g1f3"], 40, None, [70, 890, 40]]], [], ["g8f6", "engine"]],
    [WHITE_MATES, [[["h5f7"], None, 1, [1000, 0, 0]], [["h5h3", "d7d5"], -60, None, [10, 850, 140]]], [],
     ["h5h3", "human"]],
    [BLACK_BETTER, [[["d7d5", "c4b3"], -60, None, [10, 850, 140]]], [], None],
])


@pytest.mark.parametrize("lang, said, unsaid", [
    ("cs", "Před ústupem se nejdřív podívej po šachu, který matuje: na f7 jsi mohl dát mat braním.", "Než vezmeš figuru"),
    ("en", "Before retreating, look for a check that mates: taking on f7 was mate.", "Before taking a piece"),
])
def test_missed_mate_tip_follows_the_played_retreat_and_the_mating_capture(lang, said, unsaid):
    m = QH3["moves"][6]
    assert m["missedMate"] == 1
    point, habit, _ = texts(QH3, 6, lang)
    assert habit == said
    assert unsaid not in habit
    plan = teaching._plan(QH3, lang)
    assert next(iter(plan)) == 6 and plan[6][0] == "missed_mate"


def window(name: str) -> tuple[dict, int]:
    fen, color, index, data = WINDOWS[name]
    return build(fen, color, data), index


# (window, lang, phrases in this order in card + decision, phrases that must not appear)
CARDS = [
    # An even trade is not "level material"; the rook trade was no hanging piece; the in-between check comes first.
    ("R06", "cs", ["Výměna na celkovém poměru materiálu nic nezměnila (soupeř má dál o 2 body víc).",
                   "Lepší bylo nejdřív dát šach pěšcem na g3 (g3+) a vyhnat krále, teprve pak měnit věže."],
     ["Materiál zůstal vyrovnaný", "nikdo ji nekryl", "Podívej se o jedno braní dál"]),
    ("R06", "en", ["The exchange left the material balance unchanged (your opponent is still 2 points up).",
                   "Better was to first give check with the pawn on g3 (g3+) to drive the king away, and only then trade rooks."],
     ["Material stays level", "nobody", "one capture further"]),
    ("Q48", "cs", ["Lepší bylo nejdřív vzít pěšce na f7 se šachem (Sxf7+) a odlákat krále, teprve pak měnit dámy."],
     ["nikdo ji nekryl", "Po přesunu na"]),
    ("Q48", "en", ["Better was to first take the pawn on f7 with check (Bxf7+) to lure the king away, and only then trade queens."],
     ["nobody", "After moving to"]),
    ("R17", "cs", ["Soupeřova věž z b1 bere jezdce na b8.", "Pro soupeře bylo lepší dát šach Sb5+."], ["nikdo", "Podle enginu"]),
    ("R17", "en", ["Your opponent’s rook from b1 takes the knight on b8.", "Better for your opponent was the check Bb5+."],
     ["nobody", "According to the engine"]),
    # The exchange is counted along the engine line until the position settles.
    ("B48", "cs", ["Po Kxf7 ale tvoje dáma z d3 vezme dámu na d8", "bys celkem získal 7 bodů materiálu"], ["V té výměně bys"]),
    ("B48", "en", ["After Kxf7, though, your queen from d3 takes the queen on d8", "you would gain 7 points of material in total"],
     ["In that trade you would"]),
    ("B08", "cs", ["Kdyby soupeřův král z e8 dobral na f7, tvoje dáma z d3 by vzala dámu na d8.",
                   "bys celkem získal 1 bod materiálu"], ["V té výměně bys"]),
    ("B08", "en", ["If your opponent’s king from e8 took back on f7, your queen from d3 would take the queen on d8.",
                   "you would gain 1 point of material in total"], ["In that trade you would"]),
    ("B38A", "cs", ["přišla by vidlička Jc2+ na krále na e1 i dámu na d4", "bys celkem získal 3 body materiálu"],
     ["V té výměně bys"]),
    ("B38A", "en", ["Nc2+ would fork the king on e1 and the queen on d4", "you would gain 3 points of material in total"],
     ["In that trade you would"]),
    ("B38B", "cs", ["vidlička Jc2+", "bys celkem získal 7 bodů materiálu"], ["V té výměně bys"]),
    ("B38B", "en", ["Nc2+ would fork", "you would gain 7 points of material in total"], ["In that trade you would"]),
    ("B47", "cs", ["Navíc tím odkryl útok: tvoje dáma z b4 teď napadá jezdce na e4.", "bys celkem získal 2 body materiálu"],
     ["V té výměně bys"]),
    ("B47", "en", ["It also uncovers an attack: your queen from b4 now hits the knight on e4.",
                   "you would gain 2 points of material in total"], ["In that trade you would"]),
    ("B46", "cs", ["Po Kxh2 ale soupeřova dáma z d8 vezme dámu na d2", "bys celkem ztratil 4 body materiálu",
                   "Lepší bylo brát na g5 dámou (Dxg5)."], ["V té výměně bys"]),
    ("B46", "en", ["After Kxh2, though, your opponent’s queen from d8 takes the queen on d2",
                   "you would lose 4 points of material in total"], ["In that trade you would"]),
    ("B33", "cs", ["soupeřův jezdec z a4 táhne na c5 se šachem a napadne zároveň krále na b3 i věž na e6",
                   "bys celkem ztratil 2 body materiálu"], ["V té výměně bys"]),
    ("B33", "en", ["your opponent’s knight from a4 goes to c5 with check and attacks both the king on b3 and the rook on e6",
                   "you would lose 2 points of material in total"], ["In that trade you would"]),
    ("B36", "cs", ["Po Jxe4 ale soupeřův jezdec z d4 vezme jezdce na f3 se šachem.", "bys celkem ztratil 1 bod materiálu"],
     ["V té výměně bys"]),
    ("B36", "en", ["After Nxe4, though, your opponent’s knight from d4 takes the knight on f3 with check.",
                   "you would lose 1 point of material in total"], ["In that trade you would"]),
    # Material comes out even, the eval drops: no number that contradicts the engine.
    ("B03", "cs", ["vyjde materiál nastejno", "Stockfish přesto potom hodnotí pozici výrazně lépe pro soupeře."],
     ["V té výměně bys", "získal", "ztratil"]),
    ("B03", "en", ["the material comes out even", "Even so, Stockfish then rates the position clearly better for your opponent."],
     ["In that trade you would", "gain", "lose"]),
    # The only-reply sentence names its move and follows the actual sequence.
    ("N35", "cs", ["Po Va6: jezdec na a7 by neměl kam bezpečně uhnout", "Pro soupeře bylo lepší dát šach Je7+.",
                   "Kdyby soupeř zahrál Je7+, neměl bys jinou možnost než Kh8."], ["Pak bys neměl", "ústup"]),
    ("N35", "en", ["After Ra6: the knight on a7 would have no safe square left", "Better for your opponent was the check Ne7+.",
                   "Had your opponent played Ne7+, you would have had no choice but Kh8."], ["retreat"]),
    ("N01", "cs", ["Po tvém šachu Dxb3+ nemá soupeř jinou možnost než Ka5.", "mat jedním tahem",
                   "Minul jsi mat jedním tahem"], []),
    ("N01", "en", ["After your Qxb3+, your opponent has no choice but Ka5.", "mate in 1", "You missed mate in one"], []),
    ("M04", "cs", ["Vyhráváš dál, ale šlo to rychleji: mat jedním tahem", "Minul jsi mat jedním tahem"], ["koncovk"]),
    ("M04", "en", ["You still win, but faster was possible: mate in 1", "You missed mate in one"], ["endgame"]),
    # Who should have played the better move.
    ("C04", "cs", ["Soupeř měl místo tahu pěšcem raději stáhnout dámu na d8 (Dd8)."], ["Podle enginu"]),
    ("C04", "en", ["Your opponent should have retreated the queen to d8 (Qd8) instead."], ["According to the engine"]),
    # Exchange verdict from facts; en passant spelled out.
    ("P05A", "cs", ["Výměna pomohla tobě.",
                    "Pro soupeře bylo lepší vzít mimochodem (exf6): jeho pěšec z e5 skočí na f6 a sebere pěšce z f5."], []),
    ("P05A", "en", ["The trade helped you.", "Better for your opponent was to take en passant (exf6)"], []),
    # A pawn heading for promotion does not "retreat"; no empty "could create a threat".
    ("P05B", "cs", ["Ve variantě pak pěšec postoupí na e2."], ["ústup", "Šlo ale vytvořit hrozbu"]),
    ("P05B", "en", ["In that line the pawn advances to e2."], ["retreat", "create a threat"]),
    # Captures are captures, also for the king.
    ("G44", "cs", ["Tvoje dáma z c2 bere jezdce na c5.", "Tvoje dáma z c2 vzala jezdce na c5"], ["táhne na c5", "táhla na c5"]),
    ("G44", "en", ["Your queen from c2 takes the knight on c5.", "Your queen from c2 took the knight on c5"],
     ["moves to c5", "went to c5"]),
    ("G03", "cs", ["V partii soupeřův král z c8 bere střelce na c7 a napadá jezdce na b6."], ["uniká na"]),
    ("G03", "en", ["In the game your opponent’s king from c8 takes the bishop on c7 and attacks the knight on b6."],
     ["escapes to"]),
    # No filler about squares the piece no longer reaches when nobody uses them.
    ("F01A", "cs", ["Pěšec na d5 napadá střelce na c4, střelec proto ustupuje na b3."], ["už nedosáhne"]),
    ("F01A", "en", ["The pawn on d5 attacked the bishop on c4, so it steps back to b3."], ["no longer reach"]),
    ("F01B", "cs", ["Pěšec na c3 teď hlídá b4 a d4."], ["původních polí"]),
    ("F01B", "en", ["The pawn on c3 now controls b4 and d4."], ["original squares"]),
]


@pytest.mark.parametrize("name, lang, said, unsaid", CARDS, ids=[f"{c[0]}-{c[1]}" for c in CARDS])
def test_corpus_cards(name, lang, said, unsaid):
    analysis, index = window(name)
    point, _, decision = texts(analysis, index, lang)
    text = f"{point} {decision}"
    at = -1
    for phrase in said:
        found = text.find(phrase, at + 1)
        assert found > at, (phrase, text)
        at = found
    for phrase in unsaid:
        assert phrase not in text, (phrase, text)


@pytest.mark.parametrize("name, lang, habit", [
    ("N01", "cs", "Než vezmeš figuru u krále, hledej šach, který mu zavře poslední cestu ven: na a6 jsi mohl dát mat braním."),
    ("N01", "en", "Before taking a piece near the king, look for a check that cuts off the last escape: taking on a6 was mate."),
    ("M52", "cs", "Než táhneš, projdi nejdřív všechny šachy: tady k matu vedl tah Vf1#."),
    ("M52", "en", "Before you move, go through every check first: here Rf1# led to mate."),
])
def test_missed_mate_in_a_won_game_is_the_lesson(name, lang, habit):
    analysis, index = window(name)
    assert analysis["moves"][index]["cls"] == "more" and analysis["moves"][index]["loss"] < 0.05
    assert teaching._plan(analysis, lang) == {index: ("missed_mate", habit)}


@pytest.mark.parametrize("lang, again, lately", [
    ("cs", " Tohle se ti stalo i minule.", " Tohle se ti stalo i nedávno."),
    ("en", " This happened last time too.", " This happened recently too."),
])
def test_recent_tips_are_not_repeated_unless_they_are_the_main_cause(lang, again, lately):
    main, index = window("B08")
    theme, habit = teaching._plan(main, lang)[2]
    assert theme == "exchange_count" and "d3" in habit
    main["recentTips"] = [[theme]]
    assert teaching._plan(main, lang)[2] == (theme, habit + again)
    main["recentTips"] = [[], ["fork"], [theme]]
    assert teaching._plan(main, lang)[2] == (theme, habit + lately)
    main["recentTips"] = [[], [], [], [theme]]
    assert teaching._plan(main, lang)[2] == (theme, habit)
    minor, index = window("T37")
    theme, habit = teaching._plan(minor, lang)[index]
    assert minor["moves"][index]["loss"] < teaching.EXTRA_LESSON_WEIGHT
    minor["recentTips"] = [["fork"], [theme]]
    assert teaching._plan(minor, lang) == {}
    won, index = window("N01")
    assert teaching._plan(won, lang)[index][0] == "missed_mate"
    won["recentTips"] = [["missed_mate"]]
    assert teaching._plan(won, lang) == {}


ITALIAN_B5 = "r1bqkbnr/p1pp1ppp/2n5/1p2p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq b6 0 4"


def trade_window(fen: str, ucis: list[str], evals: list[tuple]) -> tuple[list[dict], list[dict]]:
    board, positions, moves = chess.Board(fen), [], []
    for i, (cp, wdl) in enumerate(evals):
        positions.append({"fen": board.fen(), "eval": {"cp": cp, "mate": None, "wdl": wdl}})
        if i < len(ucis):
            moves.append({"uci": ucis[i]})
            board.push_uci(ucis[i])
    return positions, moves


@pytest.mark.parametrize("lang,said", [
    ("cs", ["přijdeš o 2 body materiálu, Stockfish ale hodnotí pozici zhruba stejně",
            "Tvůj střelec na c4 byl totiž napadený pěšcem."]),
    ("en", ["you give up 2 points of material, yet Stockfish rates the position about the same",
            "Your bishop on c4 was already attacked by a pawn."]),
])
def test_played_trade_that_costs_material_but_not_the_evaluation_says_so(lang, said):
    positions, moves = trade_window(ITALIAN_B5, ["c4f7", "e8f7"],
                                    [(30, [120, 840, 40]), (20, [110, 840, 50]), (10, [100, 840, 60])])
    text = teaching._settled_trade(positions, moves, 0, 1, -2, chess.WHITE, lang == "en")
    for phrase in said:
        assert phrase in text


def test_played_trade_keeps_its_count_when_the_engine_agrees_or_the_game_is_decided():
    open_loss = trade_window(ITALIAN_B5, ["c4f7", "e8f7"],
                             [(30, [120, 840, 40]), (-150, [10, 600, 390]), (-180, [5, 560, 435])])
    assert teaching._settled_trade(*open_loss, 0, 1, -2, chess.WHITE, False) == ""
    # A lost game: the win chance cannot move, so the centipawn score decides (game 19, 18…Bxf3 Nxf3).
    decided = trade_window(ITALIAN_B5, ["c4f7", "e8f7"],
                           [(-729, [0, 0, 1000]), (-800, [0, 0, 1000]), (-898, [0, 0, 1000])])
    assert teaching._settled_trade(*decided, 0, 1, -2, chess.WHITE, False) == ""

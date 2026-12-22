"""Render report charts from the aggregated JSON results (no private data needed)."""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from common import RESULTS  # noqa: E402

plt.rcParams.update({"figure.dpi": 130, "font.size": 9, "axes.grid": True, "grid.alpha": 0.3})


def load(name):
    with open(RESULTS / name, encoding="utf-8") as f:
        return json.load(f)


CHART_PROFILES = (("A·chesscom", "tab:red", "hráč A"), ("B·chesscom·2026", "tab:purple", "hráč B, 2026"),
                  ("B·chesscom·do 2025", "tab:olive", "hráč B, 2022–2025"))


def chart_blunders(bp, hp):
    s = bp["settings"]
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(10.5, 4.2))
    for oppo, style, label in (("800", "-o", "Maia-3 5M, OppoElo 800"), ("same", "--s", "Maia-3 5M, OppoElo = SelfElo")):
        pts = sorted((v["self_elo"], v["stats"]["all"]["blunder_per_100"]) for v in s.values()
                     if v["family"] == "maia3" and v["size"] == "5m" and v["oppo_mode"] == oppo
                     and v["temperature"] == 1.0 and v["top_p"] == 1.0)
        ax.plot([p[0] for p in pts], [p[1] for p in pts], style, ms=3.5, label=label)
    pts = sorted((v["self_elo"], v["stats"]["all"]["blunder_per_100"]) for v in s.values()
                 if v["family"] == "maia3" and v["size"] == "23m")
    if pts:
        ax.plot([p[0] for p in pts], [p[1] for p in pts], ":^", ms=4, label="Maia-3 23M, OppoElo 800")
    ax.axhline(s["human"]["stats"]["all"]["blunder_per_100"], color="tab:red", lw=1.4,
               label=f"lidé (oba hráči): {s['human']['stats']['all']['blunder_per_100']}")
    for key, color in (("sf_elo1320_n2000", "black"), ("sf_full_d1", "gray")):
        if key in s:
            ax.axhline(s[key]["stats"]["all"]["blunder_per_100"], color=color, ls="-.", lw=1,
                       label=f"{s[key]['label']}: {s[key]['stats']['all']['blunder_per_100']}")
    ax.set_xlabel("Maia-3 SelfElo")
    ax.set_ylabel("hrubé chyby na 100 tahů (prahy Lichess)")
    ax.set_title("Všech 756 pozic z partií hráčů")
    ax.legend(fontsize=7, loc="upper right")

    # Per profile: Maia on that profile's positions vs the human on the same positions.
    for key, color, label in CHART_PROFILES:
        pts = sorted((v["self_elo"], v["stats"][key]["blunder_per_100"]) for v in s.values()
                     if v["family"] == "maia3" and v["size"] == "5m" and v["oppo_mode"] == "800"
                     and v["temperature"] == 1.0 and v["top_p"] == 1.0 and key in v["stats"])
        if not pts:
            continue
        ax2.plot([p[0] for p in pts], [p[1] for p in pts], "-o", ms=3, color=color, label=f"Maia na pozicích: {label}")
        h = s["human"]["stats"][key]["blunder_per_100"]
        ax2.axhline(h, color=color, ls="--", lw=1.2, label=f"{label} sám: {h}")
    ax2.set_xlabel("Maia-3 5M SelfElo (OppoElo 800, T = 1)")
    ax2.set_title("Podle profilu, každý na svých pozicích")
    ax2.legend(fontsize=7, loc="upper right")
    fig.tight_layout()
    fig.savefig(RESULTS / "blunders_vs_elo.png")
    plt.close(fig)


def chart_likelihood(lik):
    m = lik["models"]["5m_oppo_same"]
    grid = lik["grid"]
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.6))
    for name, color, label in CHART_PROFILES + (("B·lichess", "tab:gray", "hráč B, Lichess"),):
        r = m.get(name)
        if not r:
            continue
        ll = [r["curve"][str(e)]["loglik"] for e in grid]
        t1 = [100 * r["curve"][str(e)]["top1"] for e in grid]
        axes[0].plot(grid, ll, color=color, label=f"{label} (max {r['mle_elo']})")
        axes[1].plot(grid, t1, color=color, label=label)
    axes[0].set_xlabel("Maia-3 5M Elo (SelfElo = OppoElo)")
    axes[0].set_ylabel("průměrný log P(skutečný tah)")
    axes[0].set_title("Věrohodnost tahů hráčů")
    axes[1].set_xlabel("Maia-3 5M Elo")
    axes[1].set_ylabel("shoda nejpravděpodobnějšího tahu [%]")
    axes[1].set_title("Shoda s tahem hráče")
    for a in axes:
        a.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(RESULTS / "maia_likelihood.png")
    plt.close(fig)


def chart_games(bg):
    players = bg["players"]
    names = list(players)
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    ys = range(len(names))
    vals = [players[n]["elo_vs_anchor"] for n in names]
    lo = [players[n]["elo_vs_anchor"] - players[n]["ci90"][0] for n in names]
    hi = [players[n]["ci90"][1] - players[n]["elo_vs_anchor"] for n in names]
    colors = ["tab:gray" if n == "random" else "black" if n.startswith("sf") else "tab:blue" for n in names]
    ax.barh(list(ys), vals, xerr=[lo, hi], color=colors, alpha=0.75, capsize=2)
    ax.set_yticks(list(ys), [players[n]["label"] for n in names], fontsize=7)
    ax.axvline(0, color="k", lw=0.8)
    ax.set_xlabel(f"relativní Elo proti {players[bg['anchor']]['label']} (90% interval)")
    ax.set_title(f"Turnaj botů: {bg['games']} partií, {bg['openings']} zahájení × 2 barvy na dvojici")
    fig.tight_layout()
    fig.savefig(RESULTS / "bot_tournament.png")
    plt.close(fig)


def chart_temperature(bp):
    s = bp["settings"]
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.4))
    elos = sorted({v["self_elo"] for v in s.values() if v["family"] == "maia3" and v["size"] == "5m" and v["temperature"] != 1.0})
    for elo in elos:
        pts = sorted((v["temperature"], v["stats"]["all"]["blunder_per_100"]) for v in s.values()
                     if v["family"] == "maia3" and v["size"] == "5m" and v["self_elo"] == elo and v["oppo_mode"] == "800" and v["top_p"] == 1.0)
        axes[0].plot([p[0] for p in pts], [p[1] for p in pts], "-o", ms=3, label=f"SelfElo {elo}")
        pts = sorted((v["top_p"], v["stats"]["all"]["blunder_per_100"]) for v in s.values()
                     if v["family"] == "maia3" and v["size"] == "5m" and v["self_elo"] == elo and v["oppo_mode"] == "800" and v["temperature"] == 1.0)
        axes[1].plot([p[0] for p in pts], [p[1] for p in pts], "-o", ms=3, label=f"SelfElo {elo}")
    axes[0].set_xlabel("Temperature (0 = vždy nejčastější tah)")
    axes[1].set_xlabel("TopP")
    for a in axes:
        a.set_ylabel("hrubé chyby na 100 tahů")
    axes[0].set_title("Vliv teploty")
    axes[1].set_title("Vliv TopP (T = 1)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=len(labels), fontsize=7, frameon=False)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(RESULTS / "maia_temperature_topp.png")
    plt.close(fig)


def main():
    bp = load("bot_positions.json")
    chart_blunders(bp, load("human_profiles.json"))
    chart_temperature(bp)
    chart_likelihood(load("maia_likelihood.json"))
    if (RESULTS / "bot_games.json").exists():
        chart_games(load("bot_games.json"))
    print("charts written to", RESULTS)


if __name__ == "__main__":
    main()

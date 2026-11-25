# -*- coding: utf-8 -*-
"""生成论文第 6 章实验图表（从 output/exp/*.json 读取）。"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
EXP = ROOT / "output" / "exp"
FIG = ROOT / "output" / "thesis-figures"
FIG.mkdir(exist_ok=True)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

C1, C2, C3, C4 = "#1f3a5f", "#c05621", "#2f855a", "#805ad5"


def load(name):
    return json.loads((EXP / name).read_text(encoding="utf-8"))


# ---------- 图 6-1 E1 切分策略 ----------
e1 = load("E1_chunk_strategy.json")["result"]
strategies = ["semantic", "fixed"]
labels = ["语义切分", "固定切分"]
metrics = ["Hit@1", "Hit@3", "Hit@5", "MRR", "NDCG@5"]
x = range(len(metrics))
w = 0.35
fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
for ax, ds in zip(axes, ["A原词", "B改写"]):
    for i, s in enumerate(strategies):
        vals = [e1[s][ds][m] for m in metrics]
        bars = ax.bar([j + (i - 0.5) * w for j in x], vals, w,
                      color=[C1, C2][i], label=labels[i])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.012, f"{v:.3f}",
                    ha="center", va="bottom", fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(metrics, fontsize=10)
    ax.set_ylim(0, 1.12)
    ax.set_title(f"{ds}查询（{e1['semantic'][ds]['样本数']} 题）", fontsize=12)
    ax.legend(fontsize=10)
    ax.grid(axis="y", alpha=.3)
fig.suptitle("图6-1 切分策略检索效果对比", fontsize=13, y=1.0)
fig.tight_layout()
fig.savefig(FIG / "fig6-1_chunk_strategy.png", dpi=200, bbox_inches="tight")
plt.close(fig)

# ---------- 图 6-2 E2 检索模式 ----------
e2 = load("E2_retrieve_modes.json")["result"]
modes = ["vector_only", "bm25_only", "hybrid", "hybrid_rerank"]
mode_labels = ["纯向量", "纯BM25", "混合检索", "混合+重排"]
colors = [C3, "#a0aec0", C1, C2]
fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
for ax, ds in zip(axes, ["A原词", "B改写"]):
    hit1 = [e2[ds][m]["Hit@1"] for m in modes]
    mrr = [e2[ds][m]["MRR"] for m in modes]
    xx = range(len(modes))
    for i, (vals, name, mk) in enumerate([(hit1, "Hit@1", "o"), (mrr, "MRR", "s")]):
        ax.plot(xx, vals, marker=mk, color=[C1, C2][i], label=name, linewidth=2)
        for j, v in enumerate(vals):
            ax.annotate(f"{v:.3f}", (j, v), textcoords="offset points",
                        xytext=(0, 7), ha="center", fontsize=8)
    ax.set_xticks(list(xx))
    ax.set_xticklabels(mode_labels, fontsize=10)
    ax.set_ylim(0.3, 0.92)
    ax.set_title(f"{ds}查询", fontsize=12)
    ax.legend(fontsize=10)
    ax.grid(axis="y", alpha=.3)
fig.suptitle("图6-2 不同检索模式的 Hit@1 与 MRR", fontsize=13, y=1.0)
fig.tight_layout()
fig.savefig(FIG / "fig6-2_retrieve_modes.png", dpi=200, bbox_inches="tight")
plt.close(fig)

# ---------- 图 6-3 E3 融合权重 α ----------
e3 = load("E3_alpha_sweep.json")["result"]
alphas = sorted(e3, key=float)
fig, ax = plt.subplots(figsize=(7.2, 4.4))
for ds, color, mk in [("A原词", C1, "o"), ("B改写", C2, "s")]:
    h1 = [e3[a][ds]["Hit@1"] for a in alphas]
    ax.plot([float(a) for a in alphas], h1, marker=mk, color=color, label=f"{ds} Hit@1", linewidth=2)
    for xv, v in zip([float(a) for a in alphas], h1):
        ax.annotate(f"{v:.3f}", (xv, v), textcoords="offset points", xytext=(0, 7),
                    ha="center", fontsize=8)
ax.axvline(0.5, color="#888", linestyle="--", alpha=.7)
ax.text(0.51, 0.36, "α=0.5（系统默认）", fontsize=9, color="#555")
ax.set_xlabel("向量权重 α（BM25 权重 = 1-α）", fontsize=11)
ax.set_ylabel("Hit@1", fontsize=11)
ax.set_ylim(0.3, 0.8)
ax.set_title("图6-3 混合检索融合权重 α 扫描", fontsize=13)
ax.legend(fontsize=10)
ax.grid(alpha=.3)
fig.tight_layout()
fig.savefig(FIG / "fig6-3_alpha_sweep.png", dpi=200, bbox_inches="tight")
plt.close(fig)

# ---------- 图 6-4 E4 拒答阈值 ----------
e4 = load("E4_refuse_threshold.json")
fig, ax = plt.subplots(figsize=(7.2, 4.4))
for key, color, label in [("inside", C1, "库内问题（150 题）"), ("outside", C2, "库外问题（10 题）")]:
    vals = e4[key]
    x0 = 1 if key == "inside" else 2
    ax.errorbar([x0], [vals["median"]],
                yerr=[[vals["median"] - vals["min"]], [vals["max"] - vals["median"]]],
                fmt="o", color=color, capsize=6, markersize=8, linewidth=2, label=label)
    dy = -12 if key == "inside" else 10
    ax.annotate(f"中位数 {vals['median']:.3f}", (x0, vals["median"]),
                textcoords="offset points", xytext=(-86, dy), fontsize=9, color=color)
ax.axhline(e4["configured"], color="#c53030", linestyle="--", linewidth=1.6)
ax.text(0.63, e4["configured"] + 0.015, f"系统阈值 θ = {e4['configured']}",
        fontsize=10, color="#c53030")
ax.axhspan(e4["plateau"][0], e4["plateau"][1], color="#2f855a", alpha=.10)
ax.text(1.42, 0.52,
        f"最优平台期 [{e4['plateau'][0]:.2f}, {e4['plateau'][1]:.2f}]\n拒答准确率 {e4['accuracy']:.1%}",
        fontsize=9, color="#2f855a")
ax.set_xlim(0.6, 2.4)
ax.set_ylim(-0.04, 1.06)
ax.set_xticks([1, 2])
ax.set_xticklabels(["库内问题", "库外问题"], fontsize=11)
ax.set_ylabel("最高重排得分（rerank_score）", fontsize=11)
ax.set_title("图6-4 库内/库外问题重排得分分布与拒答阈值", fontsize=13)
ax.legend(loc="center left", fontsize=10, framealpha=.95)
ax.grid(axis="y", alpha=.3)
fig.tight_layout()
fig.savefig(FIG / "fig6-4_refuse_threshold.png", dpi=200, bbox_inches="tight")
plt.close(fig)

print("figures ->", FIG)

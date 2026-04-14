import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import json
from pathlib import Path

# 设置绘图风格
sns.set_theme(style="whitegrid")
plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]  # 防止中文乱码兼容性问题

current_dir = Path(__file__).resolve().parent
jsonl_path = current_dir / "tuning_history.jsonl"


def load_data(filepath):
    data = []
    if not filepath.exists():
        print(f"File not found: {filepath}")
        return pd.DataFrame()

    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            try:
                record = json.loads(line)
                # 展平 params 字典，方便后续分析
                params = record.pop("params", {})
                for k, v in params.items():
                    record[k] = v
                data.append(record)
            except json.JSONDecodeError:
                continue

    df = pd.DataFrame(data)
    if not df.empty and "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp").reset_index(drop=True)
        df["trial_id"] = df.index + 1
    return df


def plot_optimization_history(df):
    plt.figure(figsize=(10, 6))
    sns.lineplot(data=df, x="trial_id", y="score", marker="o", label="Current Score")

    # 计算此时为止的最佳分数 (Cummax)
    df["best_so_far"] = df["score"].cummax()
    sns.lineplot(
        data=df,
        x="trial_id",
        y="best_so_far",
        color="red",
        linestyle="--",
        label="Best Score So Far",
    )

    plt.title("Optimization History (Apache Bench RPS)")
    plt.xlabel("Trial ID")
    plt.ylabel("Score (RPS)")
    plt.legend()
    plt.tight_layout()
    plt.savefig(current_dir / "opt_history.png")
    print(f"Saved optimization history to {current_dir / 'opt_history.png'}")


def plot_param_importance(df):
    # 找出所有是 object (字符串/类别) 或 bool 类型的列作为参数列
    # 排除掉非参数列
    exclude_cols = {"timestamp", "benchmark", "score", "trial_id", "best_so_far"}
    param_cols = [c for c in df.columns if c not in exclude_cols]

    if not param_cols:
        return

    # 只画前 4 个变化最多的参数，防止图太乱
    # 计算每个参数的唯一值数量
    nunique = df[param_cols].nunique()
    top_params = (
        nunique[nunique > 1].sort_values(ascending=False).head(4).index.tolist()
    )

    if not top_params:
        print("No parameters varied in the history.")
        return

    fig, axes = plt.subplots(
        1, len(top_params), figsize=(5 * len(top_params), 5), sharey=True
    )
    if len(top_params) == 1:
        axes = [axes]

    for ax, param in zip(axes, top_params):
        sns.boxplot(data=df, x=param, y="score", ax=ax)
        ax.set_title(f"Impact of {param}")
        ax.set_ylabel("Score (RPS)")
        ax.tick_params(axis="x", rotation=45)

    plt.tight_layout()
    plt.savefig(current_dir / "param_impact.png")
    print(f"Saved parameter impact analysis to {current_dir / 'param_impact.png'}")


def main():
    df = load_data(jsonl_path)
    if df.empty:
        print("No data to visualize.")
        return

    print(f"Loaded {len(df)} records.")
    print(f"Best Score: {df['score'].max()}")

    plot_optimization_history(df)
    plot_param_importance(df)


if __name__ == "__main__":
    main()

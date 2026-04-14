from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any, Dict, List


DEFAULT_TOP_K = 10


def load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_text(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def format_number(value: Any, digits: int = 4) -> str:
    if value is None:
        return "-"
    try:
        numeric = float(value)
    except Exception:
        return str(value)
    if abs(numeric) >= 1000:
        return f"{numeric:,.2f}"
    if abs(numeric) >= 1:
        return f"{numeric:.{digits}f}"
    return f"{numeric:.{digits}g}"


def format_percent(value: Any) -> str:
    if value is None:
        return "-"
    try:
        numeric = float(value)
    except Exception:
        return str(value)
    return f"{numeric * 100:.1f}%"


def spark_bar(value: float, max_value: float, width: int = 10) -> str:
    if max_value <= 0 or value <= 0:
        return ""
    filled = max(1, int(round((value / max_value) * width)))
    filled = min(width, filled)
    return "#" * filled


def trim_rows(rows: List[Dict[str, Any]], top_k: int) -> List[Dict[str, Any]]:
    positive = [row for row in rows if float(row.get("importance", 0.0) or 0.0) > 0.0]
    return positive[: max(1, top_k)]


def render_markdown_table(headers: List[str], rows: List[List[str]]) -> str:
    if not rows:
        return "_No data._\n"
    out = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        out.append("| " + " | ".join(row) + " |")
    return "\n".join(out) + "\n"


def markdown_rows_for_parameter_table(rows: List[Dict[str, Any]]) -> List[List[str]]:
    max_importance = max((float(row.get("importance", 0.0) or 0.0) for row in rows), default=0.0)
    out: List[List[str]] = []
    for idx, row in enumerate(rows, start=1):
        out.append(
            [
                str(idx),
                str(row.get("name", "-")),
                format_number(row.get("importance"), digits=6),
                format_number(row.get("active_importance"), digits=6),
                format_number(row.get("value_importance"), digits=6),
                str(row.get("sample_count", "-")),
                format_number(row.get("mean_standardized_improvement")),
                format_percent(row.get("bad_rate")),
                format_percent(row.get("good_rate")),
                spark_bar(float(row.get("importance", 0.0) or 0.0), max_importance),
            ]
        )
    return out


def markdown_rows_for_value_table(rows: List[Dict[str, Any]]) -> List[List[str]]:
    max_importance = max((float(row.get("importance", 0.0) or 0.0) for row in rows), default=0.0)
    out: List[List[str]] = []
    for idx, row in enumerate(rows, start=1):
        out.append(
            [
                str(idx),
                str(row.get("name", "-")),
                str(row.get("value", "-")),
                format_number(row.get("importance"), digits=6),
                str(row.get("sample_count", "-")),
                format_number(row.get("mean_standardized_improvement")),
                format_percent(row.get("bad_rate")),
                format_percent(row.get("good_rate")),
                spark_bar(float(row.get("importance", 0.0) or 0.0), max_importance),
            ]
        )
    return out


def render_markdown(report: Dict[str, Any], top_k: int) -> str:
    lines: List[str] = []
    lines.append("# Boot Sparse Importance Summary")
    lines.append("")
    lines.append(f"- history_path: {report.get('history_path', '-')}")
    lines.append(f"- baseline_path: {report.get('baseline_path', '-')}")
    lines.append(f"- num_success_trials: {report.get('num_success_trials', '-')}")
    lines.append(f"- num_params: {report.get('num_params', '-')}")
    lines.append(f"- num_features: {report.get('num_features', '-')}")
    lines.append("")

    metrics = report.get("metrics", {}) if isinstance(report.get("metrics"), dict) else {}
    for metric_name, section in metrics.items():
        regression = section.get("regression", {}) if isinstance(section.get("regression"), dict) else {}
        bad = section.get("bad_config_detection", {}) if isinstance(section.get("bad_config_detection"), dict) else {}
        baseline = section.get("baseline", {}) if isinstance(section.get("baseline"), dict) else {}

        lines.append(f"## {metric_name}")
        lines.append("")
        lines.append(f"- direction: {section.get('direction', '-')}")
        lines.append(f"- baseline_mean: {format_number(baseline.get('mean'))}")
        lines.append(f"- baseline_ci95: [{format_number(baseline.get('ci95_lower'))}, {format_number(baseline.get('ci95_upper'))}]")
        lines.append(f"- regression_oob_score: {format_number(regression.get('oob_score'))}")
        lines.append(f"- bad_detection_enabled: {bad.get('enabled', False)}")
        lines.append("")

        top_params = trim_rows(regression.get("top_parameter_importance", []), top_k)
        lines.append("### Top Parameters")
        lines.append("")
        lines.append(
            render_markdown_table(
                ["#", "parameter", "importance", "active", "value", "samples", "mean_z", "bad", "good", "bar"],
                markdown_rows_for_parameter_table(top_params),
            ).rstrip()
        )
        lines.append("")

        top_values = trim_rows(regression.get("top_enum_value_importance", []), top_k)
        lines.append("### Top Enum Values")
        lines.append("")
        lines.append(
            render_markdown_table(
                ["#", "parameter", "value", "importance", "samples", "mean_z", "bad", "good", "bar"],
                markdown_rows_for_value_table(top_values),
            ).rstrip()
        )
        lines.append("")

        bad_params = trim_rows(bad.get("top_bad_parameters", []), top_k)
        lines.append("### Top Bad Signals By Parameter")
        lines.append("")
        lines.append(
            render_markdown_table(
                ["#", "parameter", "importance", "active", "value", "samples", "mean_z", "bad", "good", "bar"],
                markdown_rows_for_parameter_table(bad_params),
            ).rstrip()
        )
        lines.append("")

        bad_values = trim_rows(bad.get("top_bad_enum_values", []), top_k)
        lines.append("### Top Bad Signals By Enum Value")
        lines.append("")
        lines.append(
            render_markdown_table(
                ["#", "parameter", "value", "importance", "samples", "mean_z", "bad", "good", "bar"],
                markdown_rows_for_value_table(bad_values),
            ).rstrip()
        )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_bar_cell(value: float, max_value: float) -> str:
    width = 0.0 if max_value <= 0 else (value / max_value) * 100.0
    width = max(0.0, min(100.0, width))
    return (
        '<div class="bar-track"><div class="bar-fill" style="width:'
        + f"{width:.2f}%"
        + '"></div></div>'
    )


def render_html_table(rows: List[Dict[str, Any]], mode: str) -> str:
    if not rows:
        return '<p class="empty">No data.</p>'
    max_importance = max((float(row.get("importance", 0.0) or 0.0) for row in rows), default=0.0)
    if mode == "parameter":
        header = "<tr><th>#</th><th>Parameter</th><th>Importance</th><th>Active</th><th>Value</th><th>Samples</th><th>Mean z</th><th>Bad</th><th>Good</th><th>Chart</th></tr>"
        body = []
        for idx, row in enumerate(rows, start=1):
            body.append(
                "<tr>"
                f"<td>{idx}</td>"
                f"<td>{html.escape(str(row.get('name', '-')))}</td>"
                f"<td>{html.escape(format_number(row.get('importance'), 6))}</td>"
                f"<td>{html.escape(format_number(row.get('active_importance'), 6))}</td>"
                f"<td>{html.escape(format_number(row.get('value_importance'), 6))}</td>"
                f"<td>{html.escape(str(row.get('sample_count', '-')))}</td>"
                f"<td>{html.escape(format_number(row.get('mean_standardized_improvement')))}</td>"
                f"<td>{html.escape(format_percent(row.get('bad_rate')))}</td>"
                f"<td>{html.escape(format_percent(row.get('good_rate')))}</td>"
                f"<td>{render_bar_cell(float(row.get('importance', 0.0) or 0.0), max_importance)}</td>"
                "</tr>"
            )
    else:
        header = "<tr><th>#</th><th>Parameter</th><th>Value</th><th>Importance</th><th>Samples</th><th>Mean z</th><th>Bad</th><th>Good</th><th>Chart</th></tr>"
        body = []
        for idx, row in enumerate(rows, start=1):
            body.append(
                "<tr>"
                f"<td>{idx}</td>"
                f"<td>{html.escape(str(row.get('name', '-')))}</td>"
                f"<td>{html.escape(str(row.get('value', '-')))}</td>"
                f"<td>{html.escape(format_number(row.get('importance'), 6))}</td>"
                f"<td>{html.escape(str(row.get('sample_count', '-')))}</td>"
                f"<td>{html.escape(format_number(row.get('mean_standardized_improvement')))}</td>"
                f"<td>{html.escape(format_percent(row.get('bad_rate')))}</td>"
                f"<td>{html.escape(format_percent(row.get('good_rate')))}</td>"
                f"<td>{render_bar_cell(float(row.get('importance', 0.0) or 0.0), max_importance)}</td>"
                "</tr>"
            )
    return "<table>" + header + "".join(body) + "</table>"


def render_metric_card(metric_name: str, section: Dict[str, Any], top_k: int) -> str:
    regression = section.get("regression", {}) if isinstance(section.get("regression"), dict) else {}
    bad = section.get("bad_config_detection", {}) if isinstance(section.get("bad_config_detection"), dict) else {}
    baseline = section.get("baseline", {}) if isinstance(section.get("baseline"), dict) else {}

    top_params = trim_rows(regression.get("top_parameter_importance", []), top_k)
    top_values = trim_rows(regression.get("top_enum_value_importance", []), top_k)
    bad_params = trim_rows(bad.get("top_bad_parameters", []), top_k)
    bad_values = trim_rows(bad.get("top_bad_enum_values", []), top_k)

    stats = (
        '<div class="stats">'
        f'<div class="stat"><span class="label">Direction</span><span class="value">{html.escape(str(section.get("direction", "-")))}</span></div>'
        f'<div class="stat"><span class="label">Baseline mean</span><span class="value">{html.escape(format_number(baseline.get("mean")))}</span></div>'
        f'<div class="stat"><span class="label">Baseline CI95</span><span class="value">[{html.escape(format_number(baseline.get("ci95_lower")))}, {html.escape(format_number(baseline.get("ci95_upper")))}]</span></div>'
        f'<div class="stat"><span class="label">Regression OOB</span><span class="value">{html.escape(format_number(regression.get("oob_score")))}</span></div>'
        f'<div class="stat"><span class="label">Bad detection</span><span class="value">{html.escape(str(bad.get("enabled", False)))}</span></div>'
        '</div>'
    )

    return (
        '<section class="metric-card">'
        f'<h2>{html.escape(metric_name)}</h2>'
        f'{stats}'
        '<div class="panel-grid">'
        '<div class="panel"><h3>Top Parameters</h3>'
        f'{render_html_table(top_params, "parameter")}'
        '</div>'
        '<div class="panel"><h3>Top Enum Values</h3>'
        f'{render_html_table(top_values, "value")}'
        '</div>'
        '<div class="panel"><h3>Top Bad Signals By Parameter</h3>'
        f'{render_html_table(bad_params, "parameter")}'
        '</div>'
        '<div class="panel"><h3>Top Bad Signals By Enum Value</h3>'
        f'{render_html_table(bad_values, "value")}'
        '</div>'
        '</div>'
        '</section>'
    )


def render_html(report: Dict[str, Any], top_k: int) -> str:
    metrics = report.get("metrics", {}) if isinstance(report.get("metrics"), dict) else {}
    metric_cards = "".join(render_metric_card(metric_name, section, top_k) for metric_name, section in metrics.items())
    summary_cards = (
        '<div class="summary-grid">'
        f'<div class="summary-card"><span class="summary-label">History</span><span class="summary-value">{html.escape(str(report.get("history_path", "-")))}</span></div>'
        f'<div class="summary-card"><span class="summary-label">Baseline</span><span class="summary-value">{html.escape(str(report.get("baseline_path", "-")))}</span></div>'
        f'<div class="summary-card"><span class="summary-label">Success trials</span><span class="summary-value">{html.escape(str(report.get("num_success_trials", "-")))}</span></div>'
        f'<div class="summary-card"><span class="summary-label">Parameters</span><span class="summary-value">{html.escape(str(report.get("num_params", "-")))}</span></div>'
        f'<div class="summary-card"><span class="summary-label">Features</span><span class="summary-value">{html.escape(str(report.get("num_features", "-")))}</span></div>'
        '</div>'
    )
    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Boot Sparse Importance Summary</title>
  <style>
    :root {{
      --bg: #f5f1e8;
      --paper: #fffdf8;
      --ink: #1e2a2f;
      --muted: #5e6b70;
      --accent: #0e7490;
      --accent-soft: #d7eef3;
      --danger: #b42318;
      --border: #d8d1c2;
      --bar: linear-gradient(90deg, #0e7490, #1d9ab5);
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: "IBM Plex Sans", "Segoe UI", sans-serif; background: radial-gradient(circle at top, #fff9ef 0%, var(--bg) 60%); color: var(--ink); }}
    .page {{ max-width: 1600px; margin: 0 auto; padding: 32px 24px 64px; }}
    h1 {{ margin: 0 0 16px; font-size: 2.4rem; letter-spacing: -0.03em; }}
    h2 {{ margin: 0 0 16px; font-size: 1.7rem; }}
    h3 {{ margin: 0 0 12px; font-size: 1.05rem; color: var(--ink); }}
    p {{ color: var(--muted); margin: 0 0 16px; }}
    .summary-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 28px; }}
    .summary-card, .metric-card, .panel {{ background: var(--paper); border: 1px solid var(--border); border-radius: 18px; box-shadow: 0 10px 30px rgba(30, 42, 47, 0.06); }}
    .summary-card {{ padding: 14px 16px; }}
    .summary-label {{ display: block; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin-bottom: 6px; }}
    .summary-value {{ font-size: 0.96rem; line-height: 1.4; word-break: break-word; }}
    .metric-card {{ padding: 22px; margin-bottom: 24px; }}
    .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-bottom: 18px; }}
    .stat {{ background: var(--accent-soft); border-radius: 12px; padding: 10px 12px; }}
    .label {{ display: block; font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin-bottom: 4px; }}
    .value {{ font-weight: 600; }}
    .panel-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; }}
    .panel {{ padding: 16px; overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #ece6da; white-space: nowrap; vertical-align: middle; }}
    th {{ color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.06em; }}
    .bar-track {{ width: 140px; height: 10px; background: #e7edf0; border-radius: 999px; overflow: hidden; }}
    .bar-fill {{ height: 100%; background: var(--bar); border-radius: 999px; }}
    .empty {{ color: var(--muted); font-style: italic; }}
    @media (max-width: 900px) {{
      .page {{ padding: 20px 14px 40px; }}
      .panel-grid {{ grid-template-columns: 1fr; }}
      .panel {{ padding: 12px; }}
      table {{ font-size: 0.85rem; }}
    }}
  </style>
</head>
<body>
  <div class="page">
    <h1>Boot Sparse Importance Summary</h1>
    <p>Human-readable summary for per-metric parameter importance, enum-value importance, and bad-configuration signals.</p>
    {summary_cards}
    {metric_cards}
  </div>
</body>
</html>
'''


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Render human-readable summaries for boot sparse importance analysis")
    parser.add_argument(
        "--input",
        default="data/experiments/boot_sparse/importance_report.json",
        help="importance report json path",
    )
    parser.add_argument(
        "--output-md",
        default="data/experiments/boot_sparse/importance_summary.md",
        help="markdown summary output path",
    )
    parser.add_argument(
        "--output-html",
        default="data/experiments/boot_sparse/importance_summary.html",
        help="html summary output path",
    )
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    return parser


def main(argv: List[str] | None = None):
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    project_root = Path(__file__).resolve().parents[4]
    input_path = (project_root / args.input).resolve()
    output_md = (project_root / args.output_md).resolve()
    output_html = (project_root / args.output_html).resolve()

    report = load_json(input_path)
    markdown = render_markdown(report, max(1, int(args.top_k)))
    html_text = render_html(report, max(1, int(args.top_k)))

    save_text(output_md, markdown)
    save_text(output_html, html_text)

    print(json.dumps({
        "input": str(input_path),
        "output_md": str(output_md),
        "output_html": str(output_html),
        "top_k": max(1, int(args.top_k)),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
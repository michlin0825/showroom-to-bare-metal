"""Reusable 4:5 (1080x1350 @ 2x) LinkedIn Cheat-Sheet Card Generator.

Renders a JSON card spec into a clean HTML file ready for Headless Edge/Chrome
capture (`--window-size=1080,1350 --force-device-scale-factor=2`).
Supports both English and Traditional Chinese (zh-TW) seamlessly.
"""
import html
import json
import os
import sys

THEMES = {
    "redhat-slate": {
        "top_bar": "#EE0000",
        "header_bg": "#0F172A",
        "glow": "rgba(238, 0, 0, 0.22)",
        "pill_bg": "#EE0000",
        "pill_fg": "#FFFFFF",
        "sub_fg": "#F59E0B",
        "num_bg": "#0F172A",
        "left_bar": "#D97706",
        "right_bar": "#EE0000",
        "check_bg": "#0F172A",
        "canvas": "#F1F5F9",
    },
    "sovereign-indigo": {
        "top_bar": "#F59E0B",
        "header_bg": "#1E1B4B",
        "glow": "rgba(245, 158, 11, 0.20)",
        "pill_bg": "#F59E0B",
        "pill_fg": "#0F172A",
        "sub_fg": "#FCD34D",
        "num_bg": "#1E1B4B",
        "left_bar": "#64748B",
        "right_bar": "#4F46E5",
        "check_bg": "#312E81",
        "canvas": "#F1F5F9",
    },
    "pdpa-pine": {
        "top_bar": "#EE0000",
        "header_bg": "#0B3B36",
        "glow": "rgba(238, 0, 0, 0.18)",
        "pill_bg": "#EE0000",
        "pill_fg": "#FFFFFF",
        "sub_fg": "#FDBA74",
        "num_bg": "#0B3B36",
        "left_bar": "#D97706",
        "right_bar": "#0D9488",
        "check_bg": "#0B3B36",
        "canvas": "#ECF4F3",
    },
}

CHECK_SVG = (
    '<svg viewBox="0 0 16 16" width="16" height="16" fill="none">'
    '<path d="M3.2 8.4L6.4 11.6L12.8 4.8" stroke="#FFFFFF" stroke-width="2.4" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)

HTML_TPL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1080px;
    height: 1350px;
    overflow: hidden;
    background: {canvas};
    font-family: "Segoe UI", "Microsoft JhengHei", "Noto Sans TC", -apple-system, sans-serif;
    color: #0F172A;
    -webkit-font-smoothing: antialiased;
  }}
  .top-stripe {{
    height: 8px;
    width: 100%;
    background: {top_bar};
  }}
  .header {{
    background: radial-gradient(circle at 86% 24%, {glow}, transparent 54%), {header_bg};
    padding: 42px 56px 64px 56px;
    color: #FFFFFF;
  }}
  .header-meta {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 22px;
  }}
  .eyebrow {{
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 1.4px;
    color: #CBD5E1;
    text-transform: uppercase;
  }}
  .pill {{
    background: {pill_bg};
    color: {pill_fg};
    font-size: 17px;
    font-weight: 800;
    letter-spacing: 0.8px;
    padding: 8px 20px;
    border-radius: 999px;
  }}
  .headline {{
    font-size: 46px;
    font-weight: 800;
    line-height: 1.18;
    letter-spacing: -0.6px;
    color: #FFFFFF;
    margin-bottom: 16px;
  }}
  .subtitle {{
    font-size: 21px;
    font-weight: 600;
    color: {sub_fg};
    line-height: 1.35;
  }}
  .card {{
    background: #FFFFFF;
    margin: -28px 44px 0 44px;
    border-radius: 22px;
    padding: 42px 42px 42px 42px;
    box-shadow: 0 12px 32px rgba(15, 23, 42, 0.08);
  }}
  .points {{
    display: flex;
    flex-direction: column;
    gap: 28px;
    margin-bottom: 34px;
  }}
  .pt {{
    display: flex;
    align-items: flex-start;
    gap: 18px;
  }}
  .num {{
    flex: 0 0 38px;
    height: 38px;
    border-radius: 50%;
    background: {num_bg};
    color: #FFFFFF;
    font-size: 20px;
    font-weight: 800;
    display: flex;
    align-items: center;
    justify-content: center;
    margin-top: 2px;
  }}
  .pt-title {{
    font-size: 23px;
    font-weight: 800;
    color: #0F172A;
    line-height: 1.25;
    margin-bottom: 4px;
  }}
  .pt-desc {{
    font-size: 18.5px;
    color: #475569;
    line-height: 1.42;
  }}
  .section-kicker {{
    font-size: 21px;
    font-weight: 800;
    color: #0F172A;
    margin-bottom: 14px;
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .kicker-dot {{
    width: 10px;
    height: 10px;
    border-radius: 3px;
    background: {top_bar};
    display: inline-block;
  }}
  .compare {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
    margin-bottom: 34px;
  }}
  .cbox {{
    background: #F8FAFC;
    border-radius: 14px;
    padding: 22px 22px;
    border-left: 5px solid {left_bar};
  }}
  .cbox.right {{
    border-left-color: {right_bar};
    background: #FFF9F9;
  }}
  .cbox-title {{
    font-size: 19px;
    font-weight: 800;
    color: #0F172A;
    margin-bottom: 10px;
  }}
  .cbox ul {{
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }}
  .cbox li {{
    font-size: 17px;
    color: #334155;
    line-height: 1.38;
    padding-left: 14px;
    position: relative;
  }}
  .cbox li::before {{
    content: "•";
    position: absolute;
    left: 0;
    color: #64748B;
    font-weight: 800;
  }}
  .checks {{
    display: flex;
    flex-direction: column;
    gap: 17px;
  }}
  .chk {{
    display: flex;
    align-items: center;
    gap: 14px;
    font-size: 18.5px;
    color: #1E293B;
    font-weight: 600;
    line-height: 1.35;
  }}
  .chk-box {{
    flex: 0 0 26px;
    height: 26px;
    border-radius: 7px;
    background: {check_bg};
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .footer {{
    margin: 26px 52px 0 52px;
    font-size: 15.5px;
    color: #64748B;
    line-height: 1.4;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  .footer strong {{
    color: #334155;
  }}
</style>
</head>
<body>
  <div class="top-stripe"></div>
  <div class="header">
    <div class="header-meta">
      <div class="eyebrow">{eyebrow}</div>
      <div class="pill">{badge}</div>
    </div>
    <div class="headline">{headline_l1}<br>{headline_l2}</div>
    <div class="subtitle">{subtitle}</div>
  </div>

  <div class="card">
    <div class="points">
      {points_html}
    </div>

    <div class="section-kicker"><span class="kicker-dot"></span>{compare_title}</div>
    <div class="compare">
      <div class="cbox left">
        <div class="cbox-title">{left_title}</div>
        <ul>{left_items}</ul>
      </div>
      <div class="cbox right">
        <div class="cbox-title">{right_title}</div>
        <ul>{right_items}</ul>
      </div>
    </div>

    <div class="section-kicker"><span class="kicker-dot"></span>{checklist_title}</div>
    <div class="checks">
      {checks_html}
    </div>
  </div>

  <div class="footer">
    <div><strong>Proof:</strong> {footer_left}</div>
    <div><strong>{footer_right}</strong></div>
  </div>
</body>
</html>
"""


def build_html(spec_path: str, out_html: str) -> None:
    with open(spec_path, encoding="utf-8") as f:
        d = json.load(f)
    theme = THEMES.get(d.get("theme", "redhat-slate"), THEMES["redhat-slate"])
    esc = html.escape

    points_html = "\n".join(
        f'<div class="pt"><div class="num">{i}</div><div>'
        f'<div class="pt-title">{esc(p["title"])}</div>'
        f'<div class="pt-desc">{esc(p["detail"])}</div></div></div>'
        for i, p in enumerate(d["points"], 1)
    )
    left_items = "".join(f"<li>{esc(x)}</li>" for x in d["compare"]["left"]["items"])
    right_items = "".join(f"<li>{esc(x)}</li>" for x in d["compare"]["right"]["items"])
    checks_html = "\n".join(
        f'<div class="chk"><span class="chk-box">{CHECK_SVG}</span><span>{esc(c)}</span></div>'
        for c in d["checklist"]
    )

    rendered = HTML_TPL.format(
        **theme,
        eyebrow=esc(d["eyebrow"]),
        badge=esc(d["badge"]),
        headline_l1=esc(d["headline"][0]),
        headline_l2=esc(d["headline"][1]),
        subtitle=esc(d["subtitle"]),
        points_html=points_html,
        compare_title=esc(d["compare"]["title"]),
        left_title=esc(d["compare"]["left"]["title"]),
        left_items=left_items,
        right_title=esc(d["compare"]["right"]["title"]),
        right_items=right_items,
        checklist_title=esc(d["checklist_title"]),
        checks_html=checks_html,
        footer_left=esc(d["footer_left"]),
        footer_right=esc(d["footer_right"]),
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_html)), exist_ok=True)
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(rendered)
    print(f"HTML_OK -> {out_html}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: render_linkedin_card.py <spec.json> <out.html>")
    build_html(sys.argv[1], sys.argv[2])

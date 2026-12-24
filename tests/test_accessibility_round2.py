"""Accessibility pass 2: World View's market table used fixed greys (headers 4.31:1, 'closed' 2.76:1 on the card),
below WCAG AA's 4.5:1. They now use the theme's quiet colour, which passes on every panel in both themes."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def _lum(h: str) -> float:
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a: str, b: str) -> float:
    la, lb = _lum(a.lstrip("#")), _lum(b.lstrip("#"))
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def test_quiet_text_passes_on_every_panel_in_both_themes():
    css = (WEB / "theme.css").read_text(encoding="utf-8")
    blocks = re.split(r'\[data-theme="light"\]', css)
    for block in blocks[:2]:
        tok = dict(re.findall(r"--([a-z0-9]+):\s*(#[0-9A-Fa-f]{6})", block))
        for panel in ("bg", "panel", "panel2"):
            assert _ratio(tok["muted"], tok[panel]) >= 4.5, (panel, tok["muted"], tok[panel])


def test_world_table_has_no_fixed_low_contrast_greys():
    css = (WEB / "style.css").read_text(encoding="utf-8")
    rules = " ".join(l for l in css.splitlines() if "wtable" in l or ".intro-more span" in l)
    assert "#8a94a3" not in rules.lower() and "#6b7380" not in rules.lower()
    assert "○ closed" in (WEB / "app.js").read_text(encoding="utf-8")       # open/closed differ without colour too


def test_every_input_that_hides_the_outline_shows_a_focus_ring():
    """Accessibility pass 3: the company box and five other inputs turned the browser outline off and showed only a
    1 px border colour (or nothing) when reached by keyboard."""
    import re
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "web"
    for css in ("ib.css", "style.css", "me.css"):
        s = re.sub(r"/\*.*?\*/", "", (web / css).read_text(encoding="utf-8"), flags=re.S)
        rules = re.findall(r"([^{}]+)\{([^{}]*)\}", s)
        focus_rules = [(sel, body) for sel, body in rules if ":focus" in sel]
        for sel, body in rules:
            if not re.search(r"outline:\s*(none|0)\b", body):
                continue
            for one in (x.strip() for x in sel.split(",")):
                base = one.replace(":focus-visible", "").replace(":focus", "")
                ringed = any(base in fs.replace(":focus-visible", "").replace(":focus", "") and "box-shadow" in fb
                             for fs, fb in focus_rules)
                assert ringed, f"{css}: '{one}' removes the outline but has no :focus box-shadow ring"

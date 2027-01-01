"""Page shell for the HTML reports. Everything is inlined so a report is one portable file."""

from __future__ import annotations

from html import escape

CSS = """
:root{color-scheme:light;--band:BAND;--page:#f4f6f8;--surface:#fff;--ink:#191919;--ink2:#5c6066;
--line:#e2e5e9;--axis:#c2c6cb;--track:#eceff2;--code:#f0f3f6;
--s1:#257de0;--s2:#f47230;--s3:#00b894;
--good:#0aac23;--warn:#fbb315;--serious:#f18a59;--bad:#dc3c3d;
--goodbg:#e4f5e6;--warnbg:#fff3d6;--badbg:#fbe5e5;--headbg:#fafbfc}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--page:#101214;--surface:#191919;
--ink:#efefef;--ink2:#a3a6ab;--line:#303030;--axis:#474747;--track:#2a2a2a;--code:#242628;
--s1:#338ced;--s2:#e76624;--s3:#00a888;
--goodbg:#15301a;--warnbg:#3a2e10;--badbg:#3d1c1c;--headbg:#1e1f20}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);
font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
h1,h2,h3{font-family:Bahnschrift,"DIN Alternate","Roboto Condensed","Segoe UI",sans-serif;
font-weight:600;line-height:1.15;text-wrap:balance;margin:0}
.band{background:var(--band);color:#fff;padding:40px 0 36px}
.wrap{max-width:1120px;margin:0 auto;padding:0 28px}
.band h1{font-size:clamp(28px,4.2vw,46px);max-width:22em}
.band p{margin:14px 0 0;max-width:70ch;color:rgba(255,255,255,.84);font-size:16px}
.facts{display:flex;flex-wrap:wrap;gap:10px 40px;margin:28px 0 0;padding:0}
.facts div{min-width:90px}.facts dt{color:rgba(255,255,255,.72);font-size:13px}
.facts dd{margin:2px 0 0;font-size:19px;font-weight:600}
main.wrap{padding-top:36px;padding-bottom:72px}section{margin-bottom:44px}
h2{font-size:25px;margin-bottom:6px}h3{font-size:18px;overflow-wrap:anywhere}
.lede{color:var(--ink2);margin:0 0 18px;max-width:75ch}
.panel{background:var(--surface);border:1px solid var(--line);border-radius:6px;margin-bottom:16px}
.panel>header{padding:14px 18px;border-bottom:1px solid var(--line);background:var(--headbg);
border-radius:6px 6px 0 0;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.pad{padding:18px}.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%}
th{font-weight:600;color:var(--ink2);font-size:13px;text-align:left}
th,td{padding:10px 18px;border-bottom:1px solid var(--line);vertical-align:top}
tr:last-child>td{border-bottom:0}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
code,pre{font-family:Consolas,"Cascadia Mono",Menlo,monospace;font-size:13.5px}
code{overflow-wrap:anywhere}
pre{background:var(--code);padding:14px 16px;border-radius:4px;overflow-x:auto;margin:0;line-height:1.5}
.chip{display:inline-flex;align-items:center;gap:6px;padding:2px 9px 2px 7px;border-radius:3px;
font-size:13px;font-weight:600;white-space:nowrap}
.chip svg{width:12px;height:12px;flex:none}
.chip.bad{background:var(--badbg)}.chip.bad svg{color:var(--bad)}
.chip.warn{background:var(--warnbg)}.chip.warn svg{color:var(--warn)}
.chip.good{background:var(--goodbg)}.chip.good svg{color:var(--good)}
.chip.mute{background:var(--track)}.chip.mute svg{color:var(--ink2)}
.sub{color:var(--ink2);font-size:13.5px}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 16px}
button{font:inherit;font-size:14px;padding:6px 13px;border:1px solid var(--axis);border-radius:4px;
background:var(--surface);color:var(--ink);cursor:pointer}
button[aria-pressed=true]{background:var(--ink);color:var(--surface);border-color:var(--ink)}
:focus-visible{outline:3px solid var(--s1);outline-offset:2px}
a{color:var(--s1)}footer{color:var(--ink2);font-size:13.5px}
@media (max-width:640px){.wrap{padding:0 16px}th,td{padding:9px 12px}}
"""

_ICONS = {
    "bad": '<path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" stroke-width="2.4" fill="none"/>',
    "warn": '<path d="M6 .8L11.6 11H.4z" fill="currentColor"/>',
    "good": '<path d="M1.5 6.5l3 3 6-7" stroke="currentColor" stroke-width="2.4" fill="none"/>',
    "mute": '<path d="M2 6h8" stroke="currentColor" stroke-width="2.4"/>',
}


def chip(kind: str, text: str) -> str:
    """A status label. The icon carries the meaning too, so it never relies on colour alone."""
    icon = f'<svg viewBox="0 0 12 12" aria-hidden="true">{_ICONS[kind]}</svg>'
    return f'<span class="chip {kind}">{icon}{escape(text)}</span>'


def facts(items: dict[str, object]) -> str:
    cells = "".join(
        f"<div><dt>{escape(k)}</dt><dd>{escape(str(v))}</dd></div>" for k, v in items.items()
    )
    return f'<dl class="facts">{cells}</dl>'


def page(
    *, title: str, headline: str, intro: str, stats: dict[str, object], body: str,
    footer: str, band: str, css: str = "", script: str = "",
) -> str:  # fmt: skip
    code = f"<script>{script}</script>" if script else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title><style>{CSS.replace('BAND', band)}{css}</style></head>"
        f'<body><header class="band"><div class="wrap"><h1>{escape(headline)}</h1>'
        f"<p>{escape(intro)}</p>{facts(stats)}</div></header>"
        f'<main class="wrap">{body}<footer>{footer}</footer></main>{code}</body></html>'
    )

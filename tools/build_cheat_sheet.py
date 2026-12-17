"""Builds the Starling test cheat sheet: ONE phrase for everything she can do, with tick boxes for testers.

Run:  python3 tools/build_cheat_sheet.py        (tools/build_guide.py runs it too)
Writes:
  config/cheat_sheet.json         every row (section, what it does, the phrase, the command id for key presses). Shadow mode reads it.
  site/Starling_Cheat_Sheet.pdf   the PDF on the website (needs the reportlab package: pip install reportlab; skipped if it is missing)

The key-press rows come from control/catalog.py by themselves, so a new command appears here without any extra work.
Everything else is a row in tools/cheat_sheet_rows.py. tests/test_cheat_sheet.py makes every phrase prove it works.
"""
import importlib.util
import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

CATALOG_GROUPS = ['ship', 'screens', 'panels', 'more', 'big', 'role', 'subtarget', 'combat', 'fighter', 'foot', 'overlays']


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def version():
    return (REPO / "core" / "version.py").read_text(encoding="utf-8").split('"')[-2]


def sections():
    """[(title, intro, [dict(what, say, id, careful, check)])]: key presses first, then everything else."""
    guide = _load("build_guide_for_cheat", REPO / "tools" / "build_guide.py")
    rows_module = _load("cheat_sheet_rows", REPO / "tools" / "cheat_sheet_rows.py")
    groups = {g[0]: g for g in guide.GROUPS}
    out, used = [], set()
    for gid in CATALOG_GROUPS:
        group = groups[gid]
        rows = []
        for cid in group[3]:
            if cid not in guide.C:
                continue
            used.add(cid)
            phrases = guide.examples(guide.C[cid])
            label = guide.name(guide.C[cid])
            if label in [r["what"] for r in rows]:
                label = phrases[0]
            rows.append({"what": label, "say": " / ".join(phrases), "id": cid, "careful": cid in guide.CAREFUL, "check": ("catalog", cid, phrases)})
        out.append((group[1].upper() + " (presses your own Elite keys)", group[2], rows))
    missing = set(guide.C) - used
    assert not missing, "These commands are not in any cheat sheet group (add them to CATALOG_GROUPS / build_guide GROUPS): %s" % sorted(missing)
    for title, intro, rows in rows_module.SECTIONS:
        out.append((title, intro, [{"what": w, "say": p, "id": "", "careful": False, "check": chk} for w, p, chk in rows]))
    return out


def write_json(data=None):
    data = data or sections()
    flat = [{"section": t.split(" (")[0].title(), "what": r["what"], "say": r["say"], "id": r["id"]} for t, _i, rows in data for r in rows]
    target = REPO / "config" / "cheat_sheet.json"
    text = json.dumps({"_help": "Made by tools/build_cheat_sheet.py: every thing she can do, with one phrase. Do not edit by hand. Shadow mode (control/freeform.py) reads the key-press rows to know what each command is for.",
                       "version": version(), "rows": flat}, indent=1, ensure_ascii=False) + "\n"
    target.write_text(text, encoding="utf-8")
    return len(flat)


def write_pdf(data=None):
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, Table, TableStyle, KeepTogether, PageBreak, Flowable
    except ImportError:
        print("reportlab is not installed, so the PDF was not rebuilt (pip install reportlab).")
        return None
    data = data or sections()
    total = sum(len(r) for _t, _i, r in data)
    ver = version()
    INK = colors.HexColor("#1b2330"); ACC = colors.HexColor("#1f5fa8"); SOFT = colors.HexColor("#eef3f9"); LINE = colors.HexColor("#c8d3e0")
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=11.5, textColor=INK)
    small = ParagraphStyle("s", parent=body, fontSize=8, leading=10, textColor=colors.HexColor("#4a5668"))
    say = ParagraphStyle("say", parent=body, fontName="Helvetica-Bold", fontSize=9.2, textColor=colors.HexColor("#0d3b73"))
    h1 = ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=ACC)
    h2 = ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=11.5, leading=14, textColor=colors.white)
    note = ParagraphStyle("n", parent=body, fontSize=8.4, leading=10.4, textColor=colors.HexColor("#4a5668"), fontName="Helvetica-Oblique")

    class Box(Flowable):
        def __init__(self, size=3.6 * mm):
            super().__init__(); self.size = size
        def wrap(self, aw, ah):
            return self.size, self.size
        def draw(self):
            self.canv.setStrokeColor(colors.HexColor("#5b6b80")); self.canv.setLineWidth(0.8); self.canv.rect(0, 0, self.size, self.size)

    def P(t, s=body):
        return Paragraph(t, s)
    W = A4[0] - 24 * mm
    COLS = [7 * mm, W * 0.30, W * 0.43, W - 7 * mm - W * 0.30 - W * 0.43]

    def footer(canv, doc):
        canv.saveState(); canv.setFont("Helvetica", 7.5); canv.setFillColor(colors.HexColor("#6b778a"))
        canv.drawString(12 * mm, 8 * mm, "Starling %s test cheat sheet - one phrase per thing. Not yet tested in the real game." % ver)
        canv.drawRightString(A4[0] - 12 * mm, 8 * mm, "Page %d" % doc.page); canv.restoreState()

    target = REPO / "site" / "Starling_Cheat_Sheet.pdf"
    target.parent.mkdir(exist_ok=True)
    doc = BaseDocTemplate(str(target), pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=14 * mm,
                          title="Starling %s test cheat sheet" % ver, author="Starling")
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=footer)])
    S = [P("STARLING", h1), P("Test cheat sheet &middot; version %s" % ver, ParagraphStyle("t", parent=body, fontSize=12, leading=15, textColor=INK)), Spacer(1, 4 * mm)]
    intro = [
        "<b>One phrase for everything she can do.</b> There are other ways to ask for most of these; she understands many wordings. If the phrase on this sheet works, tick the box. If it does not, write down what you said, what she did, and what you expected.",
        "<b>1. Say her name first.</b> Start every sentence with <b>&quot;Starling, ...&quot;</b> (unless you use push-to-talk, which skips the name). The only exceptions: during a quiz, a stand-by or when she has just asked you a question you can simply answer.",
        "<b>2. She presses YOUR keys.</b> Every action in the first sections presses the keyboard key you have set in Elite. If a key is missing she says so. She never changes your key bindings. Run <i>Check my Elite keys</i> first.",
        "<b>3. Some things only work in the right place.</b> SRV commands in the SRV, on-foot commands on foot, drop out of supercruise only in supercruise, fighter commands with a fighter bay. If you are in the wrong place she should say so and press nothing: that is also a pass.",
        "<b>4. Items marked CAREFUL</b> press a whole run of keys. Say them clearly, once, and keep your hands off the keyboard while she works.",
        "<b>5. Internet needed</b> for neutron routes, finding services, and trade or merit lookups. Everything else works offline.",
        "<b>6. Answers depend on the game.</b> For example, she can only tell you your fuel or rank after the game has told her. If she says she does not know yet, fly a little and try again.",
        "<b>7. Please tell us</b> about: wrong actions, no reaction, a reply that makes no sense, a long delay, or her talking over herself.",
    ]
    for t in intro:
        S += [P(t), Spacer(1, 1.6 * mm)]
    S += [Spacer(1, 2 * mm), P("Contents: %d things to test." % total, small), Spacer(1, 2 * mm)]
    toc = [[P("%d" % (n + 1), small), P(escape(t.split(" (")[0].title()), small), P("%d" % len(r), small)] for n, (t, _i, r) in enumerate(data)]
    tt = Table(toc, colWidths=[8 * mm, 100 * mm, 12 * mm])
    tt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2)]))
    S += [tt, PageBreak()]
    for n, (title, intro_text, rows) in enumerate(data):
        head = Table([[P(escape("%d. %s" % (n + 1, title)), h2)]], colWidths=[W])
        head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), ACC), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        table = [[P("", small), P("<b>What it does</b>", small), P("<b>Say (after &quot;Starling&quot;)</b>", small), P("<b>Result / notes</b>", small)]]
        for r in rows:
            extra = ' <font color="#b3261e" size="7"><b>CAREFUL</b></font>' if r["careful"] else ""
            table.append([Box(), P(escape(r["what"]) + extra), P("&quot;" + escape(r["say"]) + "&quot;", say), P("", small)])
        t = Table(table, colWidths=COLS, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), SOFT), ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("TOPPADDING", (0, 0), (-1, -1), 2.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
        S += [KeepTogether([head, P(escape(intro_text), note), Spacer(1, 1 * mm)]), t, Spacer(1, 5 * mm)]
    doc.build(S)
    return target


def main():
    data = sections()
    print("Wrote config/cheat_sheet.json (%d rows)" % write_json(data))
    pdf = write_pdf(data)
    if pdf:
        print("Wrote %s" % pdf)


if __name__ == "__main__":
    main()

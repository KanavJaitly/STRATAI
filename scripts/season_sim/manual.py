"""The FAKE game manual as a PDF, laid out like a FIRST manual: title page, contents, blue boxes, a field drawing, rules
and a points table. Every rule is invented. Needs reportlab, which is not an app dependency (`pip install reportlab`).

    python -m scripts.season_sim.manual out.pdf [version]
"""

from __future__ import annotations

import io
import sys
from typing import Any

from scripts.season_sim.game import BLOOM_SPORES, LABEL, NURSERY_SEEDS, POINTS, TRELLIS, TRELLIS_POINTS

FAKE = f"{LABEL} - not a FIRST document"
# The points table: (label, AUTO, TELEOP, ranking points). ENDGAME rows are printed under TELEOP, as FIRST does.
TABLE: list[tuple[str, str, str, str]] = [
    ("LEAVE", str(POINTS["leave"]), "", ""),
    ("SPORE in the CANOPY", str(POINTS["spore_auto"]), str(POINTS["spore"]), ""),
    ("SEED in the NURSERY", str(POINTS["seed_auto"]), str(POINTS["seed"]), ""),
    *[(f"TRELLIS {level.upper()}", "", str(value), "") for level, value in TRELLIS.items() if value],
    (f"BLOOM RP {BLOOM_SPORES} or more SPORES in the CANOPY", "", "", "1"),
    (f"NURSERY RP {NURSERY_SEEDS} or more SEEDS in the NURSERY", "", "", "1"),
    (f"TRELLIS RP {TRELLIS_POINTS} or more TRELLIS points", "", "", "1"),
    ("WIN", "", "", "3"), ("TIE", "", "", "1"),
]

SECTIONS: list[tuple[str, list[str]]] = [
    ("1 Introduction", [
        "This document describes BIOCORE, a pretend game written to test software. No rule in it is real.",
        "1.1 About Blue Boxes", "Text in a blue box explains a rule. It does not carry the weight of the rule."]),
    ("2 Game Overview", [
        "In BIOCORE, two ALLIANCES restore a living reef dome. ROBOTS collect SPORES from the VENTS and SEEDS from the "
        "SILO, and place them in the CANOPY and the NURSERY. As the light fades, ROBOTS climb the TRELLIS.",
        "During the first 20 seconds of the MATCH, ROBOTS work without DRIVE TEAM control. ROBOTS score by leaving the "
        "GREENHOUSE LINE and by placing SPORES and SEEDS.",
        "During the rest of the MATCH, DRIVE TEAMS control their ROBOTS. A ROBOT may pass SPORES to a partner."]),
    ("5 ARENA", [
        "5.1 FIELD", "The FIELD is 26 ft. 5 in. by 57 ft. 6 in. Each ALLIANCE has one CANOPY, one NURSERY and one TRELLIS.",
        "[figure]",
        "5.2 CANOPY", "The CANOPY is a round basin 6 ft. above the carpet. There is one CANOPY for each ALLIANCE.",
        "5.3 NURSERY", "The NURSERY has two rows of planters. The first row holds 4 SEEDS.",
        "5.4 TRELLIS", "The TRELLIS has four levels: ROOT, LOW, MID and HIGH. The HIGH rung is 6 ft. 2 in. above the carpet.",
        "5.5 SCORING ELEMENTS", "A SPORE is a green foam ball, 5 in. across. A SEED is a brown foam pod, 11 in. long."]),
    ("6 Game Details", [
        "6.1 MATCH Overview", "A MATCH is 2 minutes and 40 seconds long and has two periods.",
        "6.2 MATCH Periods", "The AUTO period is 20 seconds long.", "The TELEOP period is 2 minutes and 20 seconds long.",
        "The ENDGAME is the last 30 seconds of the TELEOP period.",
        "6.3 Scoring",
        "A SPORE counts when it passes fully into the CANOPY. A SEED counts when it stands in a planter by itself.",
        "A ROBOT earns TRELLIS points for the highest level it hangs from when the MATCH ends, once per MATCH.",
        "6.4 Point Values", "Point values for the actions of BIOCORE are in the table below.", "[table]",
        "6.5 Violations", "[violations]"]),
    ("7 Game Rules", [
        "7.1 Personal Safety",
        "G101 *Dress for the reef. DRIVE TEAM members must wear safety glasses and closed-toed shoes in the ARENA.",
        "Violation: Verbal warning. YELLOW CARD if REPEATED.",
        "G102 *Stay out of the dome. A person must not enter the FIELD unless a FIELD STAFF member allows it.",
        "Violation: YELLOW CARD.",
        "7.2 AUTO",
        "G201 Hands off. DRIVE TEAM members may not touch the OPERATOR CONSOLE during AUTO, except to press an E-Stop.",
        "Violation: MAJOR FOUL.",
        "G202 Stay on your side. A ROBOT whose BUMPERS are fully past the CENTER LINE during AUTO may not contact an "
        "opponent ROBOT.", "Violation: MAJOR FOUL.",
        "7.3 SCORING ELEMENTS",
        "G301 Use SPORES as intended. A ROBOT may not damage a SPORE or a SEED on purpose.", "Violation: MINOR FOUL. MAJOR "
        "FOUL if REPEATED.",
        "G302 Carry a handful. A ROBOT may not control more than 1 SEED at a time.",
        "Violation: MINOR FOUL per extra SEED.",
        "G303 Keep them in the dome. A ROBOT must not send a SPORE out of the FIELD on purpose. See G301.",
        "Violation: MINOR FOUL per SPORE.",
        "7.4 ROBOT to ROBOT",
        "G401 Do not pin for long. A ROBOT may not PIN an opponent ROBOT for more than 3 seconds.",
        "[box] A ROBOT is pinned when it cannot get away from the opponent, whether or not they touch a FIELD element.",
        "Violation: MINOR FOUL, plus a MAJOR FOUL for every 3 more seconds.",
        "G402 The NURSERY is protected. A ROBOT may not contact an opponent ROBOT that touches the opponent's NURSERY ZONE.",
        "Violation: MAJOR FOUL. The opponent keeps the SEED.",
        "G403 The TRELLIS is safe. A ROBOT may not contact an opponent ROBOT that is on the TRELLIS during the ENDGAME.",
        "Violation: MAJOR FOUL and the opponent ROBOT is awarded the HIGH level.",
        "G404 Tipping is not a strategy. A ROBOT must not tip, damage or attach to an opponent ROBOT on purpose.",
        "Violation: MAJOR FOUL and YELLOW CARD.",
        "7.5 HUMAN PLAYERS",
        "G501 One SPORE at a time. A HUMAN PLAYER may put only 1 SPORE into the VENT at a time.", "Violation: MINOR FOUL."]),
    ("8 ROBOT Rules", [
        "8.1 Size and Weight",
        "R101 Fit in the airlock. A ROBOT may not be taller than 4 ft. 6 in. in its starting position.",
        "R102 Keep it light. A ROBOT must weigh no more than 115 lb. without BUMPERS and battery.",
        "R103 Do not reach far. A ROBOT may not extend more than 1 ft. 6 in. past its FRAME PERIMETER.",
        "8.2 BUMPERS", "R401 Wear a ring. A ROBOT must have BUMPERS on every side of its FRAME PERIMETER.",
        "R402 Show your colors. BUMPERS must be red or blue to match the ROBOT's ALLIANCE."]),
    ("10 Tournaments", [
        "10.1 MATCH Schedules", "A team plays 10 to 12 Qualification MATCHES at a district event.",
        "10.5 Qualification MATCHES",
        "Teams are ranked by RANKING SCORE, the average number of Ranking Points per MATCH. A tie in rank is broken by the "
        "average MATCH score.",
        "10.6 Playoff MATCHES",
        "10.6.1 ALLIANCE Selection Process",
        "The top eight (8) ALLIANCES play in the Playoffs. The top 8 ranked teams are the ALLIANCE CAPTAINS. In round 1, "
        "captains invite from seed 1 to seed 8. In round 2, the order is reversed, from seed 8 to seed 1. Each ALLIANCE has "
        "3 teams.",
        "T601 A no is a no. A team that declines an invitation may not be picked by another ALLIANCE. It may still become an "
        "ALLIANCE CAPTAIN if its rank allows.",
        "T602 Move up. If an ALLIANCE CAPTAIN accepts an invitation from a higher seed, each lower captain moves up one seed "
        "and the next highest ranked team becomes a captain.",
        "T603 Be there. A team that is not present when it is picked is removed from the selection.",
        "10.6.2 Playoff MATCH Bracket",
        "The Playoffs are a double-elimination bracket of eight ALLIANCES, followed by a best-of-three Finals. The higher seed "
        "is the red ALLIANCE.",
        "10.6.3 BACKUP TEAMS", "The highest ranked team that was not picked may be called as a BACKUP TEAM, once per ALLIANCE.",
        "10.6.4 Playoff Ties",
        "If a Playoff MATCH is tied, the ALLIANCE with more AUTO points wins. Ranking Points are not given in the Playoffs."]),
]
GLOSSARY = [
    ("ALLIANCE", "a group of 3 teams that play together"), ("BLOOM", "what the CANOPY does when enough SPORES are in it"),
    ("CANOPY", "the round basin that holds SPORES"), ("GREENHOUSE LINE", "the line a ROBOT starts behind"),
    ("NURSERY", "the planters that hold SEEDS"), ("PIN", "to stop an opponent ROBOT from moving away"),
    ("SEED", "the brown foam pod"), ("SPORE", "the green foam ball"), ("TRELLIS", "the climbing frame")]


def build(version: str = "1") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (Flowable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontName="Helvetica", fontSize=10.5, leading=15, spaceAfter=7)
    heads = {n: ParagraphStyle(f"h{n}", parent=body, fontName="Helvetica-Bold", fontSize=size, leading=size + 5, spaceBefore=10)
             for n, size in ((1, 20), (2, 14), (3, 12))}
    blue = [("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#dce9f7")), ("LEFTPADDING", (0, 0), (-1, -1), 8)]
    grid = [("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d4f91")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9.5),
            ("FONT", (0, 1), (-1, -1), "Helvetica", 9.5), ("ALIGN", (1, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]

    class Field(Flowable):
        """A drawing of the field with no readable text beyond its labels."""

        def wrap(self, *_: Any) -> tuple[float, float]:
            return 6 * inch, 2.7 * inch

        def draw(self) -> None:
            c = self.canv
            c.rect(0, 0, 6 * inch, 2.6 * inch)
            c.line(3 * inch, 0, 3 * inch, 2.6 * inch)
            for x, fill in ((0.9, colors.HexColor("#c0392b")), (5.1, colors.HexColor("#2c6fbb"))):
                c.setFillColor(fill)
                c.circle(x * inch, 1.3 * inch, 0.35 * inch, fill=1)
                c.rect((x - 0.5) * inch, 0.15 * inch, inch, 0.3 * inch, fill=1)
                c.rect((x - 0.5) * inch, 2.15 * inch, inch, 0.25 * inch, fill=1)
            c.setFillColor(colors.black)

    def heading(text: str) -> Any:
        depth = min(3, text.split()[0].count(".") + 1)
        return Paragraph(text, heads[depth])

    story: list[Any] = [
        Spacer(1, 2.2 * inch), Paragraph("2027 FIRST Robotics Competition BIOCORE", heads[1]),
        Paragraph("Game Manual", heads[1]), Spacer(1, 0.4 * inch), Paragraph(f"<b>{FAKE}</b>", heads[2]),
        Paragraph("Invented to test StratAI. The real 2027 manual comes from FIRST on January 9, 2027.", body), PageBreak(),
        Paragraph("Contents", heads[1])]
    page = 3
    for title, blocks in SECTIONS:
        for line in [title, *(b for b in blocks if b[0].isdigit() and "." in b.split()[0])]:
            story.append(Paragraph(f"{line} {'.' * max(6, 80 - len(line))} {page}", body))
        page += 1
    story.append(PageBreak())
    for title, blocks in SECTIONS:
        story.append(heading(title))
        for block in blocks:
            if block == "[figure]":
                story += [Field(), Paragraph("Figure 5-1 The FIELD", body)]
            elif block == "[table]":
                rows = [["", "AUTO", "TELEOP", "Ranking Points"], *[list(r) for r in TABLE]]
                story += [Paragraph("Table 6-2 BIOCORE point values", heads[3]),
                          Table(rows, colWidths=[3.4 * inch, 0.8 * inch, 0.9 * inch, 1.2 * inch], style=TableStyle(grid))]
            elif block == "[violations]":
                rows = [["Violation", "What it means"],
                        ["MINOR FOUL", f"a credit of {POINTS['foul']} points towards the opponent's MATCH score"],
                        ["YELLOW CARD", "a warning; a second one in the same phase is a RED CARD"]]
                story += [Paragraph("Table 6-3 Violation descriptions", heads[3]),
                          Table(rows, colWidths=[1.6 * inch, 4.4 * inch], style=TableStyle(grid))]
            elif block.startswith("[box]"):
                story += [Table([[Paragraph(block[6:], body)]], colWidths=[6.2 * inch], style=TableStyle(blue)), Spacer(1, 6)]
            elif block[0].isdigit() and "." in block.split()[0]:
                story.append(heading(block))
            elif block[1:4].isdigit():
                rule, rest = block.split(". ", 1)
                story.append(Paragraph(f"<b>{rule}.</b> {rest}", body))
            else:
                story.append(Paragraph(block, body))
        story.append(PageBreak())
    story.append(heading("14 Glossary"))
    story.append(Table([["Term", "Definition"], *map(list, GLOSSARY)], colWidths=[1.6 * inch, 4.4 * inch], style=TableStyle(grid)))

    def footer(canvas: Any, document: Any) -> None:
        canvas.setFont("Helvetica", 8)
        canvas.drawString(inch, 0.6 * inch, f"Version: {version}")
        canvas.drawCentredString(4.25 * inch, 0.6 * inch, FAKE)
        canvas.drawRightString(7.5 * inch, 0.6 * inch, f"{document.page}")

    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=letter, title="FAKE 2027 game manual", author=LABEL, invariant=1).build(
        story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


if __name__ == "__main__":
    with open(sys.argv[1], "wb") as file:
        file.write(build(*sys.argv[2:3]))

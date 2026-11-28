"""Approved Item 57 v3 anchors (1024px source, 180x240 visible card)."""
from __future__ import annotations

SPECS = [
    dict(id="chara1_01398_04", name="立花銀千代", grade=4, faction="human", scale=.57,
         face=[455, 579, 563, 659], target=[112, 101], zoom=1.035),
    dict(id="chara1_01896_02", name="山科那奈", grade=2, faction="oni", scale=.63,
         face=[471, 509, 553, 588], target=[111, 80], zoom=1.02),
    dict(id="chara1_01850_04", name="白峰美琴", grade=4, faction="evil", scale=.66,
         face=[486, 514, 565, 586], target=[114, 80], zoom=1.025),
    dict(id="chara1_01895_02", name="千於銀", grade=2, faction="human", scale=.63,
         face=[495, 562, 579, 642], target=[113, 88], zoom=1.005),
    dict(id="chara1_00474_01", name="一國姬", grade=1, faction="evil", scale=.66,
         face=[462, 470, 536, 546], target=[112, 76], zoom=1.04),
]
RESCUED = ["chara1_09126_01", *[f"chara1_{n:05}_01" for n in range(9201, 9211)]]
GRADES = [f"chara1_00866_{n:02}" for n in (2, 3, 4)]
TARGETS = [s["id"] for s in SPECS] + RESCUED + GRADES
SIZES = {"_1_01": (128, 128), "_1_02": (128, 256), "_1_03": (256, 256), "_3_01": (1024, 1024)}
COLORS = {
    "human": dict(bg="bg-human.jpg", edge=(49, 105, 67), core=(3, 10, 8),
                  air=(153, 184, 153), tint=(.92, 1.03, .96)),
    "oni": dict(bg="bg-oni.jpg", edge=(104, 31, 43), core=(10, 3, 6),
                air=(185, 126, 119), tint=(1.08, .95, .94)),
    "evil": dict(bg="bg-genma.jpg", edge=(60, 50, 112), core=(6, 5, 14),
                 air=(133, 147, 194), tint=(.95, .98, 1.10)),
}
SCHEMA = "card-facelift-pilot-v1"

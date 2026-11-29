from tools.local_character_panel import attribute_values, awakening_status, preview_text, search_skills, skill_options


def test_slot_search_prefers_known_sources_and_matches_chinese_or_id():
    definitions = {"unique": {"type": "battle", "desc": "u"}, "ordinary": {"type": "politic", "desc": "o"},
                   "other": {"type": "battle"}}
    names = {"unique": "甲战法", "ordinary": "乙战法", "other": "丙战法"}
    messages = {"u": {"tw": "攻击提高"}, "o": {"tw": "铁矿产量提高"}}
    options = skill_options(definitions, names, messages, {"ordinary": {"rate": 1}},
                            {"unique": "固有技 · 台服鬼物语"}, 4)
    assert [row.code for row in search_skills(options, "")] == ["unique", "ordinary"]
    assert [row.code for row in search_skills(options, "战法")] == ["unique", "ordinary", "other"]
    assert search_skills(options, "ORDINARY") == [options["ordinary"]]
    assert search_skills(options, "丙") == [options["other"]]
    assert (options["ordinary"].kind, options["ordinary"].effect) == ("内政", "铁矿产量提高")
    assert "skillRefreshG4" in options["ordinary"].source
    assert "台服鬼物语" in options["unique"].source
    assert "待验证" in options["other"].source


def test_preview_reads_saved_slots_and_shows_locked_and_empty_slots():
    assert awakening_status(1, 2) == "升至 G2 开眼"
    assert awakening_status(4, 4) == "已开眼"
    assert attribute_values("1200", "300") == (1500, 300)
    card = {"baseId": "card", "grade": 4, "level": 80, "exp": 0, "atk": 1500, "atkAdd": 300,
            "def": 1400, "defAdd": 0, "int": 1300, "intAdd": 0,
            "skills": {"0": {"id": "first", "learning": 2}, "1": {"id": "empty"},
                       "2": {"id": "third", "learning": 6}}}
    text = preview_text({"character": card, "count": 19, "limit": 400}, "测试武将", {"first": "先手"})
    assert "攻击  1200 + 300 = 1500" in text
    assert "G2 槽  先手（first） · G2 · 已开眼" in text
    assert "G4 槽  留空" in text
    assert "G6 槽  third（third） · G6 · 升至 G6 开眼" in text
    assert "19 → 20 / 400" in text

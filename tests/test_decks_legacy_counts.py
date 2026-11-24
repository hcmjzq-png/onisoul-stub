"""PC cached level after a local debug level-up must not erase new deck pages."""
from copy import deepcopy
import unittest

from app.business import decks


class CachedAttackDeckCountTest(unittest.TestCase):
    def setUp(self):
        self.player = {"characters": {"1": {"baseId": "owned"}}, "equips": {}, "tactics": {}}
        self.player["decks"] = decks.initialize(self.player, {"attackDeckCount": 1}, {}, {})
        self.cached = deepcopy(self.player["decks"])
        self.level = {"attackDeckCount": 2}
        self.player["decks"] = decks.initialize(self.player, self.level, {}, {})

    def test_cached_prefix_preserves_new_empty_attack_pages(self):
        before = deepcopy(self.player)
        result = decks.validate(self.cached, self.player, self.level)
        self.assertEqual(result, self.player["decks"])
        self.assertEqual(result["attack"]["1"], decks.empty_deck())
        self.assertEqual(self.player, before)

    def test_omitting_a_populated_page_is_rejected_without_changing_the_save(self):
        self.player["decks"]["attack"]["1"]["ids"] = {"0": 1.0}
        before = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "invalid attack deck indexes"):
            decks.validate(self.cached, self.player, self.level)
        self.assertEqual(self.player, before)

    def test_sparse_extra_or_empty_attack_indexes_remain_invalid(self):
        for group in ({}, {"1": decks.empty_deck()}, {"0": decks.empty_deck(), "2": decks.empty_deck()},
                      {"0": decks.empty_deck(), "1": decks.empty_deck(), "2": decks.empty_deck()}):
            with self.subTest(indexes=list(group)), self.assertRaises(ValueError):
                decks.validate({**self.cached, "attack": group}, self.player, self.level)

    def test_other_deck_groups_still_require_the_complete_index_set(self):
        value = deepcopy(self.player["decks"])
        del value["strategy"]["1"]
        with self.assertRaisesRegex(ValueError, "invalid strategy deck indexes"):
            decks.validate(value, self.player, self.level)

    def test_defense_book_uses_only_the_shared_slot_even_when_stock_is_zero(self):
        self.player["tactics"] = {"book": {"amount": 0}}
        value = deepcopy(self.player["decks"])
        value["defense"]["0"]["tactics"] = {"0": "book"}
        result = decks.validate(value, self.player, self.level)
        self.assertEqual(result["defense"]["0"]["tactics"], {"0": "book"})
        value["defense"]["0"]["tactics"]["1"] = "book"
        before = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "shared.*slot 0"):
            decks.validate(value, self.player, self.level)
        self.assertEqual(self.player,before)

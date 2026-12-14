"""Guards for the profanity counter: real hits and known false positives."""
import unittest

import profanity


class CountTest(unittest.TestCase):
    def test_clean_sentences_score_zero(self):
        for text in [
            "Хлеб и небо над головой.",
            "Сразу сукно и бляха на ремне.",
            "Себя не обманешь, тебе виднее.",
            "Хулиган разбил окно.",
            "Страна большая, срубил дерево.",
        ]:
            self.assertEqual(profanity.count(text), {}, text)

    def test_classes(self):
        cases = {
            "Пиздец, нахуй, похуй.": {"anatomy": 3},
            "Ёб твою мать, блять.": {"sex": 1, "interjection": 1},
            "Бля, ну блядь.": {"interjection": 2},
            "Сука, мудак, гандон.": {"insult": 3},
            "Говно, срать, жопа.": {"scatology": 3},
        }
        for text, expected in cases.items():
            self.assertEqual(profanity.count(text), expected, text)

    def test_report_is_sorted(self):
        report = profanity.count_many(["Бля, бля, пиздец."])
        self.assertEqual(report["total"], 3)
        self.assertEqual([c["count"] for c in report["classes"]], [2, 1])


if __name__ == "__main__":
    unittest.main()

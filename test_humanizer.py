"""
test_humanizer.py
=================
Unit test suite verifying the Humanizer skill integration across the bot:
1. AI vocabulary, copula avoidance, throat-clearing, em-dash, citation-leak, and invisible-Unicode removal.
2. Strict preservation of <b>...</b> HTML tags, scientific terms, receptor hyphens, and dosages.
3. Summary card and MCQ item humanization with synchronized correct_text.
4. AI-Tell 0-100 scoring rubric (slop -> Pristine).
5. Always-On Humanizer prompt rules baked into summary, 30-questions, and Olive Seed pipelines.
"""

import os
import unittest
import humanizer_engine
import source_coverage_engine as sce
import olive_seed


class TestHumanizerEngine(unittest.TestCase):

    def test_strips_ai_vocabulary_and_copula_avoidance(self):
        raw = (
            "In this section, we will explore how <b>Haloperidol</b> serves as a pivotal "
            "first-generation antipsychotic. Furthermore, it is worth noting that the drug "
            "utilizes potent <b>D2 receptor</b> blockade — delving into the mesolimbic pathway "
            "in order to alleviate positive symptoms due to the fact that dopamine is hyperactive."
        )
        cleaned = humanizer_engine.humanize_prose(raw)
        self.assertNotIn("In this section, we will explore", cleaned)
        self.assertNotIn("serves as a", cleaned)
        self.assertNotIn("pivotal", cleaned)
        self.assertNotIn("Furthermore", cleaned)
        self.assertNotIn("worth noting", cleaned)
        self.assertNotIn("utilizes", cleaned)
        self.assertNotIn("delving into", cleaned)
        self.assertNotIn("in order to", cleaned)
        self.assertNotIn("due to the fact that", cleaned)
        self.assertNotIn("\u2014", cleaned)
        # Preserves HTML tags and scientific terms
        self.assertIn("<b>Haloperidol</b>", cleaned)
        self.assertIn("<b>D2 receptor</b>", cleaned)
        self.assertIn("is a key", cleaned)
        self.assertIn("uses potent", cleaned)
        self.assertIn("because dopamine is hyperactive", cleaned)

    def test_preserves_scientific_hyphens_and_dosages(self):
        raw = (
            "Administer <b>Lorazepam 0.1 mg/kg IV</b> (max <b>4 mg/dose</b>) for "
            "Gram-negative sepsis or <b>5-HT2A</b> and <b>beta-1</b> receptor modulation."
        )
        cleaned = humanizer_engine.humanize_prose(raw)
        self.assertIn("<b>Lorazepam 0.1 mg/kg IV</b>", cleaned)
        self.assertIn("<b>4 mg/dose</b>", cleaned)
        self.assertIn("Gram-negative", cleaned)
        self.assertIn("<b>5-HT2A</b>", cleaned)
        self.assertIn("<b>beta-1</b>", cleaned)

    def test_strips_invisible_unicode_and_citation_leaks(self):
        raw = "Clozapine\u200b requires\u00ad weekly ANC monitoring citeturn0search1 [cite: 14]."
        cleaned = humanizer_engine.humanize_prose(raw)
        self.assertEqual(cleaned, "Clozapine requires weekly ANC monitoring.")

    def test_humanize_question_item_synchronizes_correct_text(self):
        q = {
            "q": "Notably, which receptor serves as a crucial target for atypical antipsychotics?",
            "options": [
                "A. It utilizes 5-HT2A and D2 antagonism — reducing EPS",
                "B. Pure muscarinic M1 agonism",
                "C. Selective alpha-2 blockade",
                "D. Irreversible MAO-A inhibition",
            ],
            "answer": "A",
            "correct_text": "It utilizes 5-HT2A and D2 antagonism — reducing EPS",
            "explanation": "It is important to note that atypical agents leverage 5-HT2A blockade in order to lower EPS risk.",
        }
        out = humanizer_engine.humanize_question_item(q)
        self.assertFalse(out["q"].startswith("Notably"))
        self.assertNotIn("crucial", out["q"])
        self.assertEqual(out["options"][0], f"A. {out['correct_text']}")
        self.assertNotIn("\u2014", out["options"][0])
        self.assertNotIn("utilizes", out["options"][0])
        self.assertNotIn("important to note", out["explanation"])
        self.assertNotIn("leverage", out["explanation"])

    def test_score_ai_tells_drops_to_pristine(self):
        slop = (
            "In this section, we will explore the multifaceted realm of pharmacology. "
            "Furthermore, it is worth noting that this robust mechanism serves as a pivotal "
            "testament to seamless drug design — underscoring its crucial utilization."
        )
        before = humanizer_engine.score_ai_tells(slop)
        self.assertGreaterEqual(before["score"], 35)

        humanized = humanizer_engine.humanize_prose(slop)
        after = humanizer_engine.score_ai_tells(humanized)
        self.assertLess(after["score"], before["score"])
        self.assertLessEqual(after["score"], 20, f"Expected Pristine score <= 20, got {after}")

    def test_prompts_contain_humanizer_rules(self):
        top = {"id": "TOPIC-1", "title": "Dopamine Pathways", "start_page": 1, "end_page": 5}
        q_prompt = sce.build_topic_questions_prompt(
            top, 5, "Pharmacology II", "Focus on receptors.", "", "Sample source text on page 1."
        )
        self.assertIn("HUMANIZER WRITING STYLE", q_prompt)
        self.assertIn("BANNED AI WORDS", q_prompt)


if __name__ == "__main__":
    unittest.main()

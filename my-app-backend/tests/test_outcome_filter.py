"""The outline reader must not pass course logistics off as learning outcomes."""
import unittest

import gemini


class AdminOutcomes(unittest.TestCase):
    def test_logistics_are_dropped(self):
        for text in [
            "Identify the key personnel and course materials for IE2104.",
            "Locate essential course resources such as briefing notes, lecture slides, and lab manuals on NTULearn.",
            "Recognize the importance of copyright and the restrictions on using course materials.",
            "Outline the preparation steps required for laboratory sessions.",
            "Recall the topics covered in the weekly lectures and associated continuous assessments.",
            "Describe the structure of weekly class activities and expectations for student participation.",
        ]:
            self.assertTrue(gemini._is_admin_outcome(text), text)

    def test_subject_outcomes_are_kept(self):
        for text in [
            "Formulate a linear programming model from a word problem and interpret its solution.",
            "Apply Kirchhoff's laws to analyse a DC circuit.",
            "Derive the Nyquist sampling criterion and explain aliasing.",
        ]:
            self.assertFalse(gemini._is_admin_outcome(text), text)

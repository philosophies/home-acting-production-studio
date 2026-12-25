"""The lessons may only name buttons and places the Studio really has. Renaming one here or there fails this check."""
import re, unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
read = lambda *names: "\n".join((root / n).read_text("utf8") for n in names)
plain = lambda s: re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), s).replace("'", "’")
STUDIO = plain(read(*("selftape/" + n for n in ("index.html", "editor.html", "projects.html", "project-bar.js"))))
LESSONS = plain(read("setup-kit/Home Acting and Production Studio Academy.html", "selftape/academy.js"))
NAMES = ("Your part", "Prep", "Rehearse", "Line check", "Scene prep", "Beat notes", "My lines on screen", "First letters only", "Hidden",
         "sound check", "Quick", "Natural", "Directed", "Import script", "casting copy", "Reserved for casting", "Put me in a set",
         "Help me describe it", "My takes", "Paint it", "Paint again", "Draw one who acts and talks", "Draw 3 designs", "Draw again",
         "Looks right", "New cartoon", "Cartoon from script", "Choose faces and poses for me", "Preview saved storyboard",
         "Make the picture again", "New shot from here", "Whole bodies", "Closer", "Edit it in Studio Edit", "Start an edit", "New project",
         "With friends", "Edit details", "Assets, rights and credits", "Overlay clip", "Activity", "✦ Look", "Start it now")


class Lessons(unittest.TestCase):
    def test_names(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertIn(name.lower(), LESSONS.lower(), "the lessons no longer say this: take it off the list")
                self.assertIn(name.lower(), STUDIO.lower(), "the lessons send her to something the Studio no longer has")

    def test_computers_by_their_family_names(self):
        said = LESSONS.replace("<strong>Laptop:</strong>", "").replace("use the laptop for the guide", "")   # the parent's setup notes
        self.assertIsNone(re.search(r"\b(ROG|Ryzen)\b", said))

    def test_built_page_is_current(self):
        page = plain(read("selftape/academy.html"))
        for part in ("Where everything is in the Studio", "Direct the faces.", "Try a reaction."):
            self.assertIn(part, page)

    def test_shape_of_saved_progress(self):
        page = read("setup-kit/Home Acting and Production Studio Academy.html")
        import json
        modules = json.loads(re.search(r"^const modules = (\[.*\]);$", page, re.M)[1])
        self.assertEqual([12, {2}], [len(modules), {len(m[7].split("|")) for m in modules}])
        self.assertEqual(8, len(json.loads(re.search(r"^const equipmentWorkshops = (\[.*\]);$", page, re.M)[1])))


if __name__ == "__main__":
    unittest.main()

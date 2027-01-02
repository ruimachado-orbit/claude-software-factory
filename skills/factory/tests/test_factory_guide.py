"""Drift check: factory-guide must list every top-level factory script."""
import pathlib, unittest

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
GUIDE = FACTORY.parent / "factory-guide" / "SKILL.md"


class FactoryGuideDrift(unittest.TestCase):
    def test_guide_lists_every_factory_script(self):
        self.assertTrue(GUIDE.is_file(), f"missing guide skill at {GUIDE}")
        text = GUIDE.read_text(encoding="utf-8").lower()
        required = []
        for p in sorted(FACTORY.iterdir()):
            if p.name == "factory.js":
                required.append(p.name)
            elif p.suffix == ".py" and p.is_file():
                required.append(p.name)
        # cockpit.html is part of the UI surface the guide should mention
        required.append("cockpit.html")
        missing = [name for name in required if name.lower() not in text]
        self.assertFalse(
            missing,
            "skills/factory-guide/SKILL.md must mention every skills/factory script; missing: "
            + ", ".join(missing),
        )


if __name__ == "__main__":
    unittest.main()

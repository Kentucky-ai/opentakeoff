"""python3 -m unittest desktop/scripts/test_lock_inputs.py

The desktop Python lock is compiled from backend requirement files (lock-python.sh). A file the script names must
exist: the agent v2 stack's requirements-agent-v2.txt was removed with agent v2 (agent_core is the only chat agent),
and the script still named it, so the lock could not be regenerated and kept carrying v2's packages."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / "desktop" / "scripts" / "lock-python.sh").read_text()
LOCK = (ROOT / "desktop" / "requirements.lock").read_text()


class LockInputsTest(unittest.TestCase):
    def test_every_requirement_file_the_script_names_exists(self):
        named = set(re.findall(r"(?:backend/|\$f\b|\")(requirements[\w.-]*\.txt)", SCRIPT))
        self.assertTrue(named, "the script names its inputs")
        for name in named:
            self.assertTrue((ROOT / "backend" / name).is_file(), name)

    def test_the_lock_names_only_existing_inputs_and_no_temporary_paths(self):
        for name in set(re.findall(r"-r (backend/requirements[\w.-]*\.txt)", LOCK)):
            self.assertTrue((ROOT / name).is_file(), name)
        self.assertNotIn("requirements-agent-v2", LOCK)
        self.assertNotIn("/tmp/", LOCK)

    def test_the_removed_agent_v2_stack_is_not_bundled(self):
        pins = {m.group(1).lower() for m in re.finditer(r"^([A-Za-z0-9_.-]+)==", LOCK, re.M)}
        for gone in ("dbos", "langchain-core", "cohere", "mistralai", "aurelio-sdk"):
            self.assertNotIn(gone, pins)
        for kept in ("fastapi", "uvicorn", "pypdfium2"):
            self.assertIn(kept, pins)


if __name__ == "__main__":
    unittest.main()

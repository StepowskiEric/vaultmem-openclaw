import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
TEXT_EXTENSIONS = {".md", ".py", ".toml", ".json", ".sh", ".ts"}
FORBIDDEN_SNIPPETS = (
    "codex_openclaw",
    "vaultmem-cli",
    "/home/eric/",
    "/path/to/openclaw_companion",
)
SKIP_PARTS = {".git", ".venv", "__pycache__"}
SKIP_FILES = {"test_repo_hygiene.py"}
SKIP_RELATIVE_PREFIXES = ("evals/reports/",)


def _should_scan(path: Path) -> bool:
    if not path.is_file():
        return False
    if path.suffix not in TEXT_EXTENSIONS:
        return False
    if path.name in SKIP_FILES:
        return False
    rel = str(path.relative_to(PROJECT_ROOT))
    if any(rel.startswith(prefix) for prefix in SKIP_RELATIVE_PREFIXES):
        return False
    return not any(part in SKIP_PARTS for part in path.parts)


class RepoHygieneTests(unittest.TestCase):
    def test_no_stale_branding_or_machine_paths(self) -> None:
        offenders: list[str] = []
        for file_path in PROJECT_ROOT.rglob("*"):
            if not _should_scan(file_path):
                continue
            text = file_path.read_text(encoding="utf-8")
            for snippet in FORBIDDEN_SNIPPETS:
                if snippet in text:
                    offenders.append(f"{file_path.relative_to(PROJECT_ROOT)} -> {snippet}")
        self.assertEqual(offenders, [], msg="\n".join(offenders))


if __name__ == "__main__":
    unittest.main()

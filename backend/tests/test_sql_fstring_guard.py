"""SQL built with f-strings can become SQL injection. Every use below was reviewed: only fixed column, function
or report names are interpolated, and user values are always bound parameters (:name).
Adding a new one fails this test; review it, then update the reviewed counts."""
import re
from collections import Counter
from pathlib import Path

REVIEWED = {
    "account_setup.py": 2, "leave_requests.py": 4, "management_analytics.py": 2,
    "staff_reporting.py": 2, "student_documents.py": 1, "student_services.py": 3, "students.py": 1, "support.py": 1,
}
PATTERN = re.compile(r"""\btext\(\s*f(?:\"\"\"|'''|\"|')""")


def test_no_unreviewed_fstring_sql():
    found = Counter()
    for path in Path(__file__).parent.parent.joinpath("app").rglob("*.py"):
        count = len(PATTERN.findall(path.read_text(encoding="utf-8")))
        if count:
            found[path.name] = count
    expected = {name: n for name, n in REVIEWED.items() if n}
    assert dict(found) == expected, f"Unreviewed f-string SQL: {dict(found)} (reviewed: {expected})"

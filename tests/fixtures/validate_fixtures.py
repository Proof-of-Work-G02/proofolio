#!/usr/bin/env python3
"""Check the AI test fixtures. Run in ai-ci as `python scripts/dev.py fixtures-validate`.

    pip install -r tests/fixtures/requirements.txt
    python tests/fixtures/validate_fixtures.py

What it checks:
  1. Every expected JSON validates against its schema in contracts/schemas/.
  2. manifest.json lists every fixture file, no file is missing or orphaned, and each failure
     (code, stage, retryable) forms a valid `processing.failed` event.
  3. Inputs behave as described: the encrypted PDF is encrypted, the scanned PDF has no text layer,
     the other documents are readable, and the identifying values in each expected result
     (name, email, companies, schools, skills, project names) appear in the input text.
  4. Recorded GitHub responses are complete and agree with the expected results (repository
     urls, file paths, README anchors).
  5. No real personal data: emails only on example.com / example.org / example.net, phone numbers
     only in the +40 700 000 0xx range, no stray digits that look like a phone number.

Exit code 0 when everything passes, 1 otherwise. Plain output, one line per problem.
"""

from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

FIXTURES = Path(__file__).resolve().parent
REPO = FIXTURES.parent.parent
SCHEMAS = REPO / "contracts" / "schemas"

ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "example.net"}
ALLOWED_PHONE = re.compile(r"^\+40 700 000 0\d\d$")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
PHONE_RE = re.compile(r"\+\d[\d ()-]{7,}\d")
LOOSE_PHONE_RE = re.compile(r"(?<![\w.])(?:\(\d{3}\)\s?\d{3}-\d{4}|\d{3}-\d{3}-\d{4}|0\d{9})(?![\w.])")

problems: list[str] = []


def fail(message: str) -> None:
    problems.append(message)
    print(f"  FAIL  {message}")


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        fail(f"{rel(path)}: cannot read JSON ({err})")
        return None


def rel(path: Path) -> str:
    return str(path.relative_to(REPO))


# --------------------------------------------------------------------------------------
# Schemas
# --------------------------------------------------------------------------------------


def build_registry() -> tuple[Registry, dict[str, str]]:
    registry: Registry = Registry()
    ids: dict[str, str] = {}
    for file in sorted(SCHEMAS.rglob("*.schema.json")):
        schema = json.loads(file.read_text(encoding="utf-8"))
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema, DRAFT202012))
        ids[file.name.removesuffix(".schema.json")] = schema["$id"]
    return registry, ids


REGISTRY, SCHEMA_IDS = build_registry()


def validate(data: Any, schema_name: str, label: str) -> None:
    schema = {"$ref": SCHEMA_IDS[schema_name]}
    validator = Draft202012Validator(schema, registry=REGISTRY, format_checker=FormatChecker())
    for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(root)"
        fail(f"{label} does not match {schema_name}: {where}: {err.message[:160]}")


# --------------------------------------------------------------------------------------
# Document text
# --------------------------------------------------------------------------------------


def pdf_info(path: Path) -> tuple[bool, str, int]:
    """(encrypted, text, image count)."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        return True, "", 0
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    images = sum(len(page.images) for page in reader.pages)
    return False, text, images


def docx_text(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.extend(p.text for p in cell.paragraphs)
    return "\n".join(parts)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def profile_anchors(profile: dict[str, Any]) -> list[str]:
    """Short identifying values that must appear in the input text."""
    out = [profile.get("fullName"), profile.get("email"), profile.get("headline")]
    for w in profile.get("workExperience", []):
        out += [w.get("company"), w.get("position")]
    for e in profile.get("education", []):
        out += [e.get("institution"), e.get("fieldOfStudy")]
    out += profile.get("skills", [])
    out += [p.get("name") for p in profile.get("projects", [])]
    out += [c.get("name") for c in profile.get("certifications", [])]
    out += [v.get("organization") for v in profile.get("volunteering", [])]
    out += [a.get("name") for a in profile.get("awards", [])]
    out += [x.get("name") for x in profile.get("languages", [])]
    return [a for a in out if a]


# --------------------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------------------


def check_manifest_files(manifest: dict[str, Any]) -> set[str]:
    listed: set[str] = {"manifest.json", "requirements.txt", "validate_fixtures.py", "README.md"}
    def add(path: str | None) -> None:
        if path:
            listed.add(path)
            if not (FIXTURES / path).is_file():
                fail(f"manifest points at missing file {path}")
    for section in ("cv", "linkedin", "github"):
        for case in manifest[section]:
            add(case.get("input"))
            add(case.get("expected"))
            add(case.get("expectedIfReadable"))
            add(case.get("recordings"))
    add(manifest["profiles"]["unifiedProfile"])
    add(manifest["profiles"]["websiteDraft"])
    return listed


def check_orphans(listed: set[str], recorded_files: set[str]) -> None:
    for path in FIXTURES.rglob("*"):
        if not path.is_file() or "tools" in path.relative_to(FIXTURES).parts or "__pycache__" in path.parts:
            continue
        r = path.relative_to(FIXTURES).as_posix()
        if r not in listed and r not in recorded_files:
            fail(f"{r} is not listed in manifest.json (add the case, or delete the file)")


def check_failure(case: dict[str, Any]) -> None:
    f = case["failure"]
    event = {
        "schemaVersion": 1, "eventId": "550e8400-e29b-41d4-a716-446655440010", "event": "processing.failed",
        "occurredAt": "2026-12-01T09:00:00Z", "jobId": "job-fixture", "taskId": "task-fixture",
        "userId": "user-fixture", "sourceType": f["sourceType"], "stage": f["stage"],
        "errorCode": f["errorCode"], "errorMessage": "The source could not be processed.",
        "retryable": f["retryable"], "attempts": 1,
    }
    validate(event, "processing.failed", f"failure of {case['id']}")


def check_document_case(case: dict[str, Any], schema: str, result_label: str) -> None:
    path = FIXTURES / case["input"]
    expected_path = case.get("expected") or case.get("expectedIfReadable")
    layout_traits = set(case["traits"])
    if path.suffix == ".docx":
        text = docx_text(path)
        encrypted, images = False, 0
    else:
        encrypted, text, images = pdf_info(path)
    if "encrypted" in layout_traits:
        if not encrypted:
            fail(f"{case['id']}: marked encrypted but the PDF is not")
        return
    if encrypted:
        fail(f"{case['id']}: PDF is encrypted but not marked as such")
        return
    if "scanned" in layout_traits:
        if text.strip():
            fail(f"{case['id']}: scanned PDF must have no text layer, found {len(text)} characters")
        if images < 1:
            fail(f"{case['id']}: scanned PDF has no page image")
        return
    if not text.strip():
        fail(f"{case['id']}: no text could be read from {case['input']}")
        return
    if expected_path:
        profile = load_json(FIXTURES / expected_path)["profile"]
        hay = norm(text)
        for anchor in profile_anchors(profile):
            if norm(anchor) not in hay:
                fail(f"{case['id']}: '{anchor}' is in the expected JSON but not in {case['input']}")
    if "very-short" in layout_traits and len(text) > 600:
        fail(f"{case['id']}: marked very-short but has {len(text)} characters")


def scan_pii(label: str, text: str) -> None:
    for m in EMAIL_RE.finditer(text):
        if m.group(1).lower() not in ALLOWED_EMAIL_DOMAINS:
            fail(f"{label}: email {m.group(0)} is not on example.com/.org/.net")
    for m in PHONE_RE.finditer(text):
        if not ALLOWED_PHONE.match(m.group(0)):
            fail(f"{label}: phone-like number {m.group(0)} is outside +40 700 000 0xx")
    for m in LOOSE_PHONE_RE.finditer(text):
        fail(f"{label}: phone-like number {m.group(0)}")


def check_github(manifest: dict[str, Any]) -> set[str]:
    gh_dir = FIXTURES / "github"
    rec_file = gh_dir / "recordings.json"
    rec_doc = load_json(rec_file)
    body_files: set[str] = {"github/recordings.json"}
    by_id: dict[str, dict[str, Any]] = {}
    for rec in rec_doc["recordings"]:
        by_id[rec["id"]] = rec
        body = rec["response"]["bodyFile"]
        body_files.add(body)
        if not (FIXTURES / body).is_file():
            fail(f"recording {rec['id']}: missing body file {body}")
        if "authorization" in {h.lower() for h in rec["response"]["headers"]}:
            fail(f"recording {rec['id']}: must not contain an authorization header")

    def body(rec_id: str) -> Any:
        if rec_id not in by_id:
            fail(f"missing recording {rec_id}")
            return None
        return load_json(FIXTURES / by_id[rec_id]["response"]["bodyFile"])

    for case in manifest["github"]:
        login = case["githubUsername"]
        if case["outcome"] == "FAILED":
            rec = by_id.get(f"{login}:user")
            if not rec or rec["response"]["status"] not in (403, 404, 429):
                fail(f"{case['id']}: needs a recorded 403/404/429 user response")
            continue
        expected = load_json(FIXTURES / case["expected"])
        user = body(f"{login}:user")
        repos = body(f"{login}:repos") or []
        if user and user.get("email"):
            fail(f"{case['id']}: recorded user has an email")
        if [r["name"] for r in repos] != [r["name"] for r in expected["repositories"]]:
            fail(f"{case['id']}: repos.json and the expected repositories differ")
        by_name = {r["name"]: r for r in repos}
        for repo in expected["repositories"]:
            name = repo["name"]
            raw = by_name.get(name, {})
            if repo["url"] != raw.get("html_url"):
                fail(f"{case['id']}/{name}: url differs from the recorded html_url")
            if repo.get("primaryLanguage") != raw.get("language"):
                fail(f"{case['id']}/{name}: primaryLanguage differs from the recorded language")
            if repo.get("description") != raw.get("description"):
                fail(f"{case['id']}/{name}: description differs from the recorded description")
            for key in ("languages", "readme", "tree"):
                body(f"{login}/{name}:{key}")
            tree = body(f"{login}/{name}:tree") or {"tree": []}
            paths = {t["path"] for t in tree["tree"]}
            for item in repo.get("structure", []):
                if item.rstrip("/") not in paths:
                    fail(f"{case['id']}/{name}: structure entry {item} is not in the recorded tree")
            readme_rec = by_id.get(f"{login}/{name}:readme")
            readme = ""
            if readme_rec and readme_rec["response"]["status"] == 200:
                readme = base64.b64decode(body(f"{login}/{name}:readme")["content"]).decode()
            anchors = {re.sub(r"[^a-z0-9 -]", "", h.lower()).strip().replace(" ", "-")
                       for h in re.findall(r"^#+\s+(.*)$", readme, re.M)}
            for tech in repo.get("technologies", []):
                for ev in tech["evidence"]:
                    if ev["kind"] == "FILE_PATH" and ev["path"] not in paths:
                        fail(f"{case['id']}/{name}: {tech['name']} evidence path {ev['path']} is not in the tree")
                    if ev["kind"] == "FILE_PATH" and ev["path"] in {"requirements.txt", "package.json", "pom.xml"} and \
                            f"{login}/{name}:file:{ev['path']}" not in by_id:
                        fail(f"{case['id']}/{name}: manifest {ev['path']} has no recorded contents")
                    if ev["kind"] == "README":
                        anchor = ev.get("reference", "").partition("#")[2]
                        if anchor not in anchors:
                            fail(f"{case['id']}/{name}: README anchor #{anchor} is not a heading in the recorded README")
                    if ev["kind"] == "GITHUB_METADATA" and tech["name"] != raw.get("language"):
                        fail(f"{case['id']}/{name}: {tech['name']} claims primaryLanguage but GitHub says {raw.get('language')}")
    return body_files


def main() -> int:
    manifest = load_json(FIXTURES / "manifest.json")
    if manifest is None:
        return 1
    print("Manifest and files")
    listed = check_manifest_files(manifest)
    recorded = check_github(manifest)
    check_orphans(listed, recorded)

    print("Counts")
    counts = {"cv": 8, "linkedin": 3, "github": 6}
    for key, want in counts.items():
        if len(manifest[key]) != want:
            fail(f"manifest has {len(manifest[key])} {key} cases, expected {want}")
    formats = {c["format"] for c in manifest["cv"]}
    if formats != {"pdf", "docx"}:
        fail(f"CVs must include both PDF and DOCX, found {sorted(formats)}")
    for trait in ("very-short", "two-column", "non-english", "scanned", "encrypted"):
        if not any(trait in c["traits"] for c in manifest["cv"]):
            fail(f"no CV fixture with trait '{trait}'")
    if sum(1 for c in manifest["linkedin"] if c["outcome"] == "SUCCESS") != 2 or \
            not any("not-linkedin" in c["traits"] for c in manifest["linkedin"]):
        fail("LinkedIn fixtures need a full, a minimal and a not-LinkedIn PDF")
    users = [c for c in manifest["github"] if c["outcome"] == "SUCCESS"]
    if len(users) != 3 or not any(c["failure"]["errorCode"] == "SOURCE_NOT_FOUND" for c in manifest["github"] if "failure" in c) \
            or not any(c["failure"]["errorCode"] == "EXTERNAL_RATE_LIMITED" for c in manifest["github"] if "failure" in c):
        fail("GitHub fixtures need 3 users, a not-found user and a rate-limit response")

    print("Schemas")
    ids: set[tuple[str, str]] = set()
    for section, schema in (("cv", "cv-result"), ("linkedin", "linkedin-result"), ("github", "github-result")):
        for case in manifest[section]:
            for key in ("expected", "expectedIfReadable"):
                if key in case:
                    data = load_json(FIXTURES / case[key])
                    if data is not None:
                        validate(data, schema, case[key])
                        ids.add((data["jobId"], data["taskId"]))
                        scan_pii(case[key], json.dumps(data, ensure_ascii=False))
            if case["outcome"] == "FAILED":
                check_failure(case)
            elif "expected" not in case:
                fail(f"{case['id']}: successful case has no expected file")
            elif section == "github":
                pass
    for key, schema in (("unifiedProfile", "unified-profile"), ("websiteDraft", "website-draft")):
        path = manifest["profiles"][key]
        data = load_json(FIXTURES / path)
        if data is not None:
            validate(data, schema, path)
            scan_pii(path, json.dumps(data, ensure_ascii=False))
    print(f"  {sum(1 for c in manifest['cv'] + manifest['linkedin'] + manifest['github'] if 'expected' in c) + 2} expected files checked")

    print("Inputs")
    for case in manifest["cv"]:
        check_document_case(case, "cv-result", "CV")
    for case in manifest["linkedin"]:
        if case["outcome"] == "SUCCESS":
            check_document_case(case, "linkedin-result", "LinkedIn")
            text = pdf_info(FIXTURES / case["input"])[1]
            scan_pii(case["input"], text)
            if "linkedin" not in norm(text) and "minimal" not in case["traits"]:
                fail(f"{case['id']}: a full LinkedIn PDF should mention linkedin.com")
        else:
            _, text, _ = pdf_info(FIXTURES / case["input"])
            if not text.strip():
                fail(f"{case['id']}: the not-LinkedIn PDF should have readable text")
            if "linkedin" in norm(text):
                fail(f"{case['id']}: the not-LinkedIn PDF must not look like a LinkedIn profile")
    for case in manifest["cv"]:
        path = FIXTURES / case["input"]
        if case["format"] == "docx":
            scan_pii(case["input"], docx_text(path))
        elif "encrypted" not in case["traits"]:
            scan_pii(case["input"], pdf_info(path)[1])
    for rec in (FIXTURES / "github").rglob("*.json"):
        scan_pii(rel(rec), rec.read_text(encoding="utf-8"))

    print()
    if problems:
        print(f"{len(problems)} problem(s) found.")
        return 1
    print("All fixtures are valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

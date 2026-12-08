"""Map profile facts onto the shared section schemas without an LLM."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from proofolio_contracts.models import ErrorCode, SectionType, TemplateManifest, UnifiedProfile
from proofolio_worker import PermanentError

MARKUP = re.compile(
    r"</?[A-Za-z][^<>]*>|<!--|<![A-Z]|\]\(|`|\*\*|__|"
    r"(?m:^ {0,3}(?:#{1,6}|>|[-+*]|[0-9]+\.)[ \t])"
)


def plain_text(value: str) -> bool:
    return bool(value.strip()) and MARKUP.search(value) is None


def _https_host(value: str) -> str | None:
    if not value.startswith("https://") or any(c.isspace() for c in value) or "\\" in value:
        return None
    try:
        parsed = urlsplit(value)
        # Accessing port also rejects malformed port numbers.
        if parsed.username is None and parsed.port != 0:
            return parsed.hostname
    except ValueError:
        pass
    return None


def _clean(value: Any) -> Any:
    """Drop blanks and markup, keeping the spelling and precision of source facts."""
    if isinstance(value, str):
        return value.strip() if plain_text(value) else None
    if isinstance(value, list):
        return [item for raw in value if (item := _clean(raw)) is not None] or None
    if isinstance(value, dict):
        cleaned = {
            key: item
            for key, raw in value.items()
            if key != "url" and (item := _clean(raw)) is not None
        }
        url = value.get("url")
        if isinstance(url, str) and _https_host(url):
            cleaned["url"] = url
        return cleaned
    return value


def _links(urls: list[str], limit: int | None) -> list[dict[str, str]]:
    links = []
    for url in dict.fromkeys(urls):
        if host := _https_host(url):
            label = {"github.com": "GitHub", "linkedin.com": "LinkedIn"}.get(
                host.removeprefix("www."), host
            )
            links.append({"label": label, "url": url})
    return links[:limit]


def _present(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None and value != []}


def source_sections(profile: UnifiedProfile, manifest: TemplateManifest) -> list[dict[str, Any]]:
    """Return sections in manifest order, with stable IDs and only supported facts."""
    data = _clean(profile.profile.model_dump(mode="json", exclude_none=True, exclude={"links"}))
    limits = {kind: limit.maxItems for kind, limit in (manifest.limits or {}).items()}
    urls = [str(link.root) for link in profile.profile.links or []]
    hero = {
        "title": data.get("fullName"),
        "subtitle": data.get("headline"),
        "links": _links(urls, limits.get(SectionType.HERO)),
    }
    about = {"text": data.get("summary"), "location": data.get("location")}
    contact = {
        "email": data.get("email"),
        "phone": data.get("phone"),
        "links": _links(urls, limits.get(SectionType.CONTACT)),
    }
    experience = [
        item
        for item in data.get("workExperience", [])
        if {"company", "position", "startDate"} <= item.keys()
    ]
    education = [item for item in data.get("education", []) if "institution" in item]
    projects = [item for item in data.get("projects", []) if "name" in item]

    section_data = {
        SectionType.HERO: _present(hero) if hero["title"] else {},
        SectionType.ABOUT: _present(about) if about["text"] else {},
        SectionType.CONTACT: _present(contact),
    }
    for kind, items in {
        SectionType.EXPERIENCE: experience,
        SectionType.EDUCATION: education,
        SectionType.SKILLS: data.get("skills", []),
        SectionType.PROJECTS: projects,
    }.items():
        section_data[kind] = {"items": items[: limits.get(kind)]} if items else {}

    required = set(manifest.sections.required)
    supported = required.union(manifest.sections.optional)
    order = dict.fromkeys(
        [*manifest.order, *manifest.sections.required, *manifest.sections.optional]
    )
    sections = [
        {"id": kind.value.lower(), "type": kind.value, "data": section_data[kind]}
        for kind in order
        if kind in supported and section_data[kind]
    ]
    if not sections or any(not section_data[kind] for kind in required):
        raise PermanentError(
            ErrorCode.AI_OUTPUT_INVALID,
            "The profile cannot fill the required sections of the selected template.",
        )
    return sections

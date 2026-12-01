import { sanitizeDomId, sanitizeEmail, sanitizeText, sanitizeUrl, trimHyphens } from "./sanitize";
import type {
  AboutSectionData,
  ContactSectionData,
  EducationSectionData,
  ExperienceSectionData,
  HeroSectionData,
  Link,
  ProjectsSectionData,
  RenderDraftInput,
  RenderMode,
  RenderWarning,
  RenderWarningCode,
  ResolvedSection,
  SectionType,
  SkillsSectionData,
  TemplateManifest,
} from "./types";

export const KNOWN_SECTION_TYPES: readonly SectionType[] = [
  "HERO",
  "ABOUT",
  "EXPERIENCE",
  "EDUCATION",
  "SKILLS",
  "PROJECTS",
  "CONTACT",
];

const KNOWN_SECTION_TYPE_SET = new Set<string>(KNOWN_SECTION_TYPES);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isKnownSectionType(value: string): value is SectionType {
  return KNOWN_SECTION_TYPE_SET.has(value);
}

function toNonEmptyTuple<T>(items: T[]): [T, ...T[]] | undefined {
  const first = items[0];
  if (first === undefined) {
    return undefined;
  }
  return [first, ...items.slice(1)];
}

function makeWarning(
  code: RenderWarningCode,
  message: string,
  sectionId?: string,
  sectionType?: string,
): RenderWarning {
  return {
    code,
    message,
    ...(sectionId !== undefined ? { sectionId } : {}),
    ...(sectionType !== undefined ? { sectionType } : {}),
  };
}

function allocateUniqueId(baseId: string, usedIds: Set<string>): string {
  if (!usedIds.has(baseId)) {
    usedIds.add(baseId);
    return baseId;
  }

  let suffix = 2;
  while (true) {
    const suffixText = `-${suffix}`;
    const candidate = `${trimHyphens(baseId.slice(0, 64 - suffixText.length))}${suffixText}`;
    if (!usedIds.has(candidate)) {
      usedIds.add(candidate);
      return candidate;
    }
    suffix += 1;
  }
}

function sanitizeLinks(
  rawLinks: unknown,
  sectionId: string,
  sectionType: SectionType,
  warnings: RenderWarning[],
): Link[] {
  if (!Array.isArray(rawLinks)) {
    return [];
  }

  const links: Link[] = [];
  for (const item of rawLinks) {
    if (!isRecord(item)) {
      continue;
    }
    const label = sanitizeText(item.label);
    const safeUrl = sanitizeUrl(item.url);
    if (!safeUrl && typeof item.url === "string" && item.url.trim().length > 0) {
      warnings.push(
        makeWarning(
          "DROPPED_URL",
          `Dropped unsafe URL in section "${sectionId}".`,
          sectionId,
          sectionType,
        ),
      );
    }
    if (label && safeUrl) {
      links.push({ label, url: safeUrl });
    }
  }
  return links;
}

function applyItemLimit<T>(
  items: T[],
  maxItems: number | undefined,
  sectionId: string,
  sectionType: SectionType,
  warnings: RenderWarning[],
): T[] {
  if (maxItems === undefined || maxItems < 1 || items.length <= maxItems) {
    return items;
  }
  warnings.push(
    makeWarning(
      "ITEMS_TRUNCATED",
      `Truncated ${sectionType} items from ${items.length} to limit ${maxItems}.`,
      sectionId,
      sectionType,
    ),
  );
  return items.slice(0, maxItems);
}

function sanitizeHero(
  rawData: unknown,
  sectionId: string,
  warnings: RenderWarning[],
): HeroSectionData | undefined {
  if (!isRecord(rawData)) {
    return undefined;
  }
  const title = sanitizeText(rawData.title);
  if (!title) {
    return undefined;
  }
  const subtitle = sanitizeText(rawData.subtitle);
  const links = sanitizeLinks(rawData.links, sectionId, "HERO", warnings);

  return {
    title,
    ...(subtitle !== undefined ? { subtitle } : {}),
    ...(links.length > 0 ? { links } : {}),
  };
}

function sanitizeAbout(rawData: unknown): AboutSectionData | undefined {
  if (!isRecord(rawData)) {
    return undefined;
  }
  const text = sanitizeText(rawData.text);
  if (!text) {
    return undefined;
  }
  const location = sanitizeText(rawData.location);

  return {
    text,
    ...(location !== undefined ? { location } : {}),
  };
}

function sanitizeExperience(
  rawData: unknown,
  sectionId: string,
  maxItems: number | undefined,
  warnings: RenderWarning[],
): ExperienceSectionData | undefined {
  if (!isRecord(rawData) || !Array.isArray(rawData.items)) {
    return undefined;
  }

  const parsed: ExperienceSectionData["items"][number][] = [];
  for (const item of rawData.items) {
    if (!isRecord(item)) {
      continue;
    }
    const company = sanitizeText(item.company);
    const position = sanitizeText(item.position);
    const startDate = sanitizeText(item.startDate);
    if (!company || !position || !startDate) {
      continue;
    }
    const description = sanitizeText(item.description);
    const endDate = sanitizeText(item.endDate);
    const isCurrent = typeof item.isCurrent === "boolean" ? item.isCurrent : undefined;

    parsed.push({
      company,
      position,
      startDate,
      ...(description !== undefined ? { description } : {}),
      ...(endDate !== undefined ? { endDate } : {}),
      ...(isCurrent !== undefined ? { isCurrent } : {}),
    });
  }

  const limited = applyItemLimit(parsed, maxItems, sectionId, "EXPERIENCE", warnings);
  const items = toNonEmptyTuple(limited);
  return items ? { items } : undefined;
}

function sanitizeEducation(
  rawData: unknown,
  sectionId: string,
  maxItems: number | undefined,
  warnings: RenderWarning[],
): EducationSectionData | undefined {
  if (!isRecord(rawData) || !Array.isArray(rawData.items)) {
    return undefined;
  }

  const parsed: EducationSectionData["items"][number][] = [];
  for (const item of rawData.items) {
    if (!isRecord(item)) {
      continue;
    }
    const institution = sanitizeText(item.institution);
    if (!institution) {
      continue;
    }
    const degree = sanitizeText(item.degree);
    const fieldOfStudy = sanitizeText(item.fieldOfStudy);
    const startDate = sanitizeText(item.startDate);
    const endDate = sanitizeText(item.endDate);

    parsed.push({
      institution,
      ...(degree !== undefined ? { degree } : {}),
      ...(fieldOfStudy !== undefined ? { fieldOfStudy } : {}),
      ...(startDate !== undefined ? { startDate } : {}),
      ...(endDate !== undefined ? { endDate } : {}),
    });
  }

  const limited = applyItemLimit(parsed, maxItems, sectionId, "EDUCATION", warnings);
  const items = toNonEmptyTuple(limited);
  return items ? { items } : undefined;
}

function sanitizeSkills(
  rawData: unknown,
  sectionId: string,
  maxItems: number | undefined,
  warnings: RenderWarning[],
): SkillsSectionData | undefined {
  if (!isRecord(rawData) || !Array.isArray(rawData.items)) {
    return undefined;
  }

  const rawItems: string[] = [];
  for (const item of rawData.items) {
    const text = sanitizeText(item);
    if (text) {
      rawItems.push(text);
    }
  }

  let truncated = false;
  let limitedItems = rawItems;
  if (maxItems !== undefined && maxItems >= 1 && rawItems.length > maxItems) {
    limitedItems = rawItems.slice(0, maxItems);
    truncated = true;
  }

  const itemsTuple = toNonEmptyTuple(limitedItems);
  if (!itemsTuple) {
    return undefined;
  }

  let groups: NonNullable<SkillsSectionData["groups"]> | undefined;
  if (Array.isArray(rawData.groups)) {
    const parsedGroups: NonNullable<SkillsSectionData["groups"]> = [];
    let remaining = maxItems !== undefined && maxItems >= 1 ? maxItems : Number.POSITIVE_INFINITY;

    for (const rawGroup of rawData.groups) {
      if (!isRecord(rawGroup) || !Array.isArray(rawGroup.items)) {
        continue;
      }
      const label = sanitizeText(rawGroup.label);
      if (!label) {
        continue;
      }
      const groupItems: string[] = [];
      for (const rawSkill of rawGroup.items) {
        const text = sanitizeText(rawSkill);
        if (text) {
          groupItems.push(text);
        }
      }
      if (groupItems.length === 0) {
        continue;
      }

      if (remaining === 0) {
        truncated = true;
        continue;
      }

      let sliced = groupItems;
      if (groupItems.length > remaining) {
        sliced = groupItems.slice(0, remaining);
        truncated = true;
      }
      remaining -= sliced.length;

      const groupTuple = toNonEmptyTuple(sliced);
      if (groupTuple) {
        parsedGroups.push({ label, items: groupTuple });
      }
    }

    if (parsedGroups.length > 0) {
      groups = parsedGroups;
    }
  }

  if (truncated && maxItems !== undefined) {
    warnings.push(
      makeWarning(
        "ITEMS_TRUNCATED",
        `Truncated SKILLS items to limit ${maxItems}.`,
        sectionId,
        "SKILLS",
      ),
    );
  }

  return {
    items: itemsTuple,
    ...(groups !== undefined ? { groups } : {}),
  };
}

function sanitizeProjects(
  rawData: unknown,
  sectionId: string,
  maxItems: number | undefined,
  warnings: RenderWarning[],
): ProjectsSectionData | undefined {
  if (!isRecord(rawData) || !Array.isArray(rawData.items)) {
    return undefined;
  }

  const parsed: ProjectsSectionData["items"][number][] = [];
  for (const item of rawData.items) {
    if (!isRecord(item)) {
      continue;
    }
    const name = sanitizeText(item.name);
    if (!name) {
      continue;
    }
    const description = sanitizeText(item.description);
    const safeUrl = sanitizeUrl(item.url);
    if (!safeUrl && typeof item.url === "string" && item.url.trim().length > 0) {
      warnings.push(
        makeWarning(
          "DROPPED_URL",
          `Dropped unsafe project URL in section "${sectionId}".`,
          sectionId,
          "PROJECTS",
        ),
      );
    }

    let technologies: string[] | undefined;
    if (Array.isArray(item.technologies)) {
      const cleanedTech = item.technologies
        .map((tech) => sanitizeText(tech))
        .filter((tech): tech is string => tech !== undefined);
      if (cleanedTech.length > 0) {
        technologies = cleanedTech;
      }
    }

    parsed.push({
      name,
      ...(description !== undefined ? { description } : {}),
      ...(safeUrl !== undefined ? { url: safeUrl } : {}),
      ...(technologies !== undefined ? { technologies } : {}),
    });
  }

  const limited = applyItemLimit(parsed, maxItems, sectionId, "PROJECTS", warnings);
  const items = toNonEmptyTuple(limited);
  return items ? { items } : undefined;
}

function sanitizeContact(
  rawData: unknown,
  sectionId: string,
  maxItems: number | undefined,
  warnings: RenderWarning[],
): ContactSectionData | undefined {
  if (!isRecord(rawData)) {
    return undefined;
  }

  const email = sanitizeEmail(rawData.email);
  if (!email && typeof rawData.email === "string" && rawData.email.trim().length > 0) {
    warnings.push(
      makeWarning(
        "DROPPED_URL",
        `Dropped invalid email in section "${sectionId}".`,
        sectionId,
        "CONTACT",
      ),
    );
  }

  const phone = sanitizeText(rawData.phone);
  const sanitizedLinks = sanitizeLinks(rawData.links, sectionId, "CONTACT", warnings);
  const limitedLinks = applyItemLimit(sanitizedLinks, maxItems, sectionId, "CONTACT", warnings);
  const links = toNonEmptyTuple(limitedLinks);

  if (!email && !phone && !links) {
    return undefined;
  }

  return {
    ...(email !== undefined ? { email } : {}),
    ...(phone !== undefined ? { phone } : {}),
    ...(links !== undefined ? { links } : {}),
  };
}

/**
 * Validates, sanitizes, and orders draft sections according to the template manifest.
 * Unknown or unsupported sections are skipped; warnings are returned only in `preview` mode.
 */
export function resolveSections(
  draft: RenderDraftInput,
  manifest: TemplateManifest,
  mode: RenderMode,
): { sections: ResolvedSection[]; warnings: RenderWarning[] } {
  const warnings: RenderWarning[] = [];
  const allowedTypes = new Set<SectionType>([
    ...manifest.sections.required,
    ...manifest.sections.optional,
  ]);
  const usedIds = new Set<string>();
  const resolvedWithDraftIndex: { section: ResolvedSection; draftIndex: number }[] = [];

  const rawSections = Array.isArray(draft.content?.sections) ? draft.content.sections : [];

  for (let index = 0; index < rawSections.length; index += 1) {
    const rawSection = rawSections[index];
    if (!isRecord(rawSection)) {
      continue;
    }

    const rawType = typeof rawSection.type === "string" ? rawSection.type : "";
    const safeId = allocateUniqueId(
      sanitizeDomId(rawSection.id, rawType || `section-${index + 1}`),
      usedIds,
    );

    if (!isKnownSectionType(rawType)) {
      warnings.push(
        makeWarning(
          "UNKNOWN_SECTION",
          `Skipped unknown section type "${rawType || "(missing)"}".`,
          safeId,
          rawType || undefined,
        ),
      );
      continue;
    }

    if (!allowedTypes.has(rawType)) {
      warnings.push(
        makeWarning(
          "UNSUPPORTED_SECTION",
          `Skipped section "${rawType}" not supported by template "${manifest.id}".`,
          safeId,
          rawType,
        ),
      );
      continue;
    }

    const maxItems = manifest.limits?.[rawType]?.maxItems;
    let resolved: ResolvedSection | undefined;

    switch (rawType) {
      case "HERO": {
        const data = sanitizeHero(rawSection.data, safeId, warnings);
        if (data) {
          resolved = { id: safeId, type: "HERO", data };
        }
        break;
      }
      case "ABOUT": {
        const data = sanitizeAbout(rawSection.data);
        if (data) {
          resolved = { id: safeId, type: "ABOUT", data };
        }
        break;
      }
      case "EXPERIENCE": {
        const data = sanitizeExperience(rawSection.data, safeId, maxItems, warnings);
        if (data) {
          resolved = { id: safeId, type: "EXPERIENCE", data };
        }
        break;
      }
      case "EDUCATION": {
        const data = sanitizeEducation(rawSection.data, safeId, maxItems, warnings);
        if (data) {
          resolved = { id: safeId, type: "EDUCATION", data };
        }
        break;
      }
      case "SKILLS": {
        const data = sanitizeSkills(rawSection.data, safeId, maxItems, warnings);
        if (data) {
          resolved = { id: safeId, type: "SKILLS", data };
        }
        break;
      }
      case "PROJECTS": {
        const data = sanitizeProjects(rawSection.data, safeId, maxItems, warnings);
        if (data) {
          resolved = { id: safeId, type: "PROJECTS", data };
        }
        break;
      }
      case "CONTACT": {
        const data = sanitizeContact(rawSection.data, safeId, maxItems, warnings);
        if (data) {
          resolved = { id: safeId, type: "CONTACT", data };
        }
        break;
      }
    }

    if (!resolved) {
      warnings.push(
        makeWarning(
          "EMPTY_SECTION_OMITTED",
          `Omitted ${rawType} section "${safeId}" with no valid renderable data.`,
          safeId,
          rawType,
        ),
      );
      continue;
    }

    resolvedWithDraftIndex.push({ section: resolved, draftIndex: index });
  }

  const orderIndex = new Map<SectionType, number>();
  manifest.order.forEach((sectionType, idx) => {
    orderIndex.set(sectionType, idx);
  });

  resolvedWithDraftIndex.sort((a, b) => {
    const orderA = orderIndex.get(a.section.type) ?? Number.MAX_SAFE_INTEGER;
    const orderB = orderIndex.get(b.section.type) ?? Number.MAX_SAFE_INTEGER;
    if (orderA !== orderB) {
      return orderA - orderB;
    }
    return a.draftIndex - b.draftIndex;
  });

  const sections = resolvedWithDraftIndex.map((entry) => entry.section);
  const presentTypes = new Set<SectionType>(sections.map((section) => section.type));

  for (const requiredType of manifest.sections.required) {
    if (!presentTypes.has(requiredType)) {
      warnings.push(
        makeWarning(
          "MISSING_REQUIRED_SECTION",
          `Required template section "${requiredType}" is missing from the draft.`,
          undefined,
          requiredType,
        ),
      );
    }
  }

  return {
    sections,
    warnings: mode === "preview" ? warnings : [],
  };
}

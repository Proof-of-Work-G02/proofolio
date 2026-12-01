import type { SectionComponentProps } from "../types";

export function SkillsSection({ id, data }: SectionComponentProps<"SKILLS">) {
  const headingId = `${id}-heading`;

  return (
    <section
      id={id}
      className="pf-section pf-skills"
      data-section-type="SKILLS"
      aria-labelledby={headingId}
    >
      <h2 id={headingId} className="pf-section-title">
        Skills
      </h2>
      {data.groups && data.groups.length > 0 ? (
        <div className="pf-skills-groups">
          {data.groups.map((group, groupIndex) => (
            <div key={`${group.label}-${groupIndex}`} className="pf-skills-group">
              <h3 className="pf-skills-group-label">{group.label}</h3>
              <ul className="pf-skills-list">
                {group.items.map((skill, skillIndex) => (
                  <li key={`${skill}-${skillIndex}`} className="pf-skills-item">
                    {skill}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      ) : (
        <ul className="pf-skills-list">
          {data.items.map((skill, index) => (
            <li key={`${skill}-${index}`} className="pf-skills-item">
              {skill}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

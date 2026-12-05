import type { SectionComponentProps } from "../types";

export function ProjectsSection({ id, data }: SectionComponentProps<"PROJECTS">) {
  const headingId = `${id}-heading`;

  return (
    <section
      id={id}
      className="pf-section pf-projects"
      data-section-type="PROJECTS"
      aria-labelledby={headingId}
    >
      <h2 id={headingId} className="pf-section-title">
        Projects
      </h2>
      <ul className="pf-projects-list">
        {data.items.map((item, index) => (
          <li key={`${item.name}-${index}`} className="pf-project-item">
            <article className="pf-project-card">
              <h3 className="pf-project-name">
                {item.url ? (
                  <a href={item.url} className="pf-project-link" rel="noopener noreferrer">
                    {item.name}
                  </a>
                ) : (
                  item.name
                )}
              </h3>
              {item.description ? (
                <p className="pf-project-description">{item.description}</p>
              ) : null}
              {item.technologies && item.technologies.length > 0 ? (
                <ul className="pf-project-technologies" aria-label="Technologies">
                  {item.technologies.map((tech, techIndex) => (
                    <li key={`${tech}-${techIndex}`} className="pf-project-technology">
                      {tech}
                    </li>
                  ))}
                </ul>
              ) : null}
            </article>
          </li>
        ))}
      </ul>
    </section>
  );
}

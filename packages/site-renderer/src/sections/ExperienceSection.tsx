import { formatDateRange } from "../dates";
import type { SectionComponentProps } from "../types";

export function ExperienceSection({ id, data }: SectionComponentProps<"EXPERIENCE">) {
  const headingId = `${id}-heading`;

  return (
    <section
      id={id}
      className="pf-section pf-experience"
      data-section-type="EXPERIENCE"
      aria-labelledby={headingId}
    >
      <h2 id={headingId} className="pf-section-title">
        Experience
      </h2>
      <ul className="pf-experience-list">
        {data.items.map((item, index) => {
          const dateRange = formatDateRange(item.startDate, item.endDate, item.isCurrent);
          return (
            <li key={`${item.company}-${item.position}-${index}`} className="pf-experience-item">
              <article className="pf-experience-card">
                <h3 className="pf-experience-position">{item.position}</h3>
                <p className="pf-experience-company">{item.company}</p>
                {dateRange ? (
                  <p className="pf-experience-dates">
                    <time>{dateRange}</time>
                  </p>
                ) : null}
                {item.description ? (
                  <p className="pf-experience-description">{item.description}</p>
                ) : null}
              </article>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

import { formatDateRange } from "../dates";
import type { SectionComponentProps } from "../types";

export function EducationSection({ id, data }: SectionComponentProps<"EDUCATION">) {
  const headingId = `${id}-heading`;

  return (
    <section
      id={id}
      className="pf-section pf-education"
      data-section-type="EDUCATION"
      aria-labelledby={headingId}
    >
      <h2 id={headingId} className="pf-section-title">
        Education
      </h2>
      <ul className="pf-education-list">
        {data.items.map((item, index) => {
          const degreeLine = [item.degree, item.fieldOfStudy].filter(Boolean).join(", ");
          const dateRange = formatDateRange(item.startDate, item.endDate);

          return (
            <li key={`${item.institution}-${index}`} className="pf-education-item">
              <article className="pf-education-card">
                <h3 className="pf-education-institution">{item.institution}</h3>
                {degreeLine ? <p className="pf-education-degree">{degreeLine}</p> : null}
                {dateRange ? (
                  <p className="pf-education-dates">
                    <time>{dateRange}</time>
                  </p>
                ) : null}
              </article>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

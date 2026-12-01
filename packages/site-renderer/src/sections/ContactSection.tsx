import type { SectionComponentProps } from "../types";

export function ContactSection({ id, data }: SectionComponentProps<"CONTACT">) {
  const headingId = `${id}-heading`;

  return (
    <section
      id={id}
      className="pf-section pf-contact"
      data-section-type="CONTACT"
      aria-labelledby={headingId}
    >
      <h2 id={headingId} className="pf-section-title">
        Contact
      </h2>
      <ul className="pf-contact-list">
        {data.email ? (
          <li className="pf-contact-item pf-contact-email">
            <a href={`mailto:${data.email}`} className="pf-contact-link">
              {data.email}
            </a>
          </li>
        ) : null}
        {data.phone ? (
          <li className="pf-contact-item pf-contact-phone">
            <span>{data.phone}</span>
          </li>
        ) : null}
        {data.links?.map((link, index) => (
          <li key={`${link.url}-${index}`} className="pf-contact-item pf-contact-link-item">
            <a
              href={link.url}
              className="pf-contact-link"
              rel={link.url.startsWith("https://") ? "noopener noreferrer" : undefined}
            >
              {link.label}
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

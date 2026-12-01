import type { SectionComponentProps } from "../types";

export function AboutSection({ id, data }: SectionComponentProps<"ABOUT">) {
  const headingId = `${id}-heading`;

  return (
    <section
      id={id}
      className="pf-section pf-about"
      data-section-type="ABOUT"
      aria-labelledby={headingId}
    >
      <h2 id={headingId} className="pf-section-title">
        About
      </h2>
      <p className="pf-about-text">{data.text}</p>
      {data.location ? <p className="pf-about-location">{data.location}</p> : null}
    </section>
  );
}

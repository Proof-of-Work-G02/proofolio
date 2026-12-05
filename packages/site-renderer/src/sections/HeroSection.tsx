import type { SectionComponentProps } from "../types";

export function HeroSection({ id, data }: SectionComponentProps<"HERO">) {
  return (
    <header id={id} className="pf-section pf-hero" data-section-type="HERO">
      <h1 className="pf-hero-title">{data.title}</h1>
      {data.subtitle ? <p className="pf-hero-subtitle">{data.subtitle}</p> : null}
      {data.links && data.links.length > 0 ? (
        <nav className="pf-hero-nav" aria-label="Profile links">
          <ul className="pf-hero-links">
            {data.links.map((link, index) => (
              <li key={`${link.url}-${index}`} className="pf-hero-link-item">
                <a
                  href={link.url}
                  className="pf-hero-link"
                  rel={link.url.startsWith("https://") ? "noopener noreferrer" : undefined}
                >
                  {link.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      ) : null}
    </header>
  );
}

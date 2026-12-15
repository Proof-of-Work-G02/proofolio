import type { ReactNode } from "react";

export interface PageLayoutProps {
  logo: ReactNode;
  /** Links shown next to the logo, for example My sites. */
  nav?: ReactNode;
  logoutAction?: ReactNode;
  children: ReactNode;
  className?: string;
}

export function PageLayout({ logo, nav, logoutAction, children, className }: PageLayoutProps) {
  return (
    <div className={className ? `page-layout ${className}` : "page-layout"}>
      <header className="page-layout__header">
        <div className="page-layout__start">
          <div className="page-layout__logo">{logo}</div>
          {nav && (
            <nav className="page-layout__nav" aria-label="Main">
              {nav}
            </nav>
          )}
        </div>
        {logoutAction && <div className="page-layout__logout">{logoutAction}</div>}
      </header>
      <main className="page-layout__main">{children}</main>
    </div>
  );
}

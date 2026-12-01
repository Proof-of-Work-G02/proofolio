import type { ReactNode } from "react";

export interface PageLayoutProps {
  logo: ReactNode;
  logoutAction?: ReactNode;
  children: ReactNode;
}

export function PageLayout({ logo, logoutAction, children }: PageLayoutProps) {
  return (
    <div className="page-layout">
      <header className="page-layout__header">
        <div className="page-layout__logo">{logo}</div>
        {logoutAction && <div className="page-layout__logout">{logoutAction}</div>}
      </header>
      <main className="page-layout__main">{children}</main>
    </div>
  );
}

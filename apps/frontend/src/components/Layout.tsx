import { Link, Outlet } from "react-router";
import { PageLayout } from "./PageLayout.tsx";

export function Layout() {
  return (
    <PageLayout logo={<Link to="/">Proofolio</Link>}>
      <Outlet />
    </PageLayout>
  );
}

import { Link, Outlet } from "react-router";

export function Layout() {
  return (
    <>
      <header>
        <Link to="/">Proofolio</Link>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}

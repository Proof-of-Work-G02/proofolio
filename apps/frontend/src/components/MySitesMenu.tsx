import type { WebsiteListResponse } from "@proofolio/contract-types";
import { useEffect, useId, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api, type ApiClient } from "../api/index.ts";
import { HOME_PATH } from "../homePath.ts";
import { onSitesChanged } from "../sitesChanged.ts";

type Website = WebsiteListResponse["websites"][number];
type PublishedSite = Website & { url: string };

export interface MySitesMenuProps {
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "listWebsites">;
}

const isPublished = (site: Website): site is PublishedSite =>
  site.status === "PUBLISHED" && typeof site.url === "string";

/** "https://alex.ourdomain.com/" -> "alex.ourdomain.com". */
function shortUrl(url: string) {
  return url.replace(/^https?:\/\//, "").replace(/\/$/, "");
}

/**
 * The header button for the user's published sites: a count badge, and a menu with a link to
 * each live site plus one to My sites. Uses GET /api/websites (HTTP API Contracts §3.6), loaded
 * again on every page change and after a publish, so a site published a moment ago shows up. `url` is present only
 * while a site is PUBLISHED, so only those are listed.
 */
export function MySitesMenu({ client = api }: MySitesMenuProps) {
  const { pathname } = useLocation();
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  // The menu belongs to the page it was opened on, so moving to another page closes it.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === pathname;
  const setOpen = (value: boolean) => setOpenOn(value ? pathname : null);
  const [sites, setSites] = useState<PublishedSite[] | null>(null);

  // Bumped when a site changes on this page (a publish in the preview), to load the list again.
  const [revision, setRevision] = useState(0);
  useEffect(() => onSitesChanged(() => setRevision((value) => value + 1)), []);

  useEffect(() => {
    const controller = new AbortController();
    client.listWebsites({ signal: controller.signal }).then(
      (response) => setSites(response.websites.filter(isPublished)),
      () => {
        // The count is a convenience; My sites itself shows the error.
      },
    );
    return () => controller.abort();
  }, [client, pathname, revision]);

  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: globalThis.PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpenOn(null);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpenOn(null);
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const count = sites?.length ?? 0;

  return (
    <div className="my-sites-menu" ref={rootRef}>
      <button
        type="button"
        className="my-sites-menu__button"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen(!open)}
      >
        <svg
          className="my-sites-menu__icon"
          viewBox="0 0 24 24"
          width="20"
          height="20"
          aria-hidden="true"
          focusable="false"
        >
          <path
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinejoin="round"
            d="M3 5.5A1.5 1.5 0 0 1 4.5 4h15A1.5 1.5 0 0 1 21 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5zM3 9h18M7.5 6.5h.01M10 6.5h.01"
          />
        </svg>
        <span className="my-sites-menu__label">My sites</span>
        <span className="my-sites-menu__count">
          {count}
          <span className="visually-hidden">{" published"}</span>
        </span>
      </button>

      {open && (
        <div className="my-sites-menu__panel" id={menuId}>
          <p className="my-sites-menu__title">Published sites</p>
          {sites === null ? (
            <p className="my-sites-menu__empty">Loading…</p>
          ) : sites.length === 0 ? (
            <p className="my-sites-menu__empty">
              Nothing is live yet. Publish a site to see it here.
            </p>
          ) : (
            <ul className="my-sites-menu__list">
              {sites.map((site) => (
                <li key={site.websiteId}>
                  <a href={site.url} target="_blank" rel="noopener noreferrer">
                    <span className="my-sites-menu__dot" aria-hidden="true" />
                    {shortUrl(site.url)}
                    <span className="visually-hidden">{" (opens in a new tab)"}</span>
                  </a>
                </li>
              ))}
            </ul>
          )}
          <div className="my-sites-menu__footer">
            <Link to={HOME_PATH}>Manage all sites</Link>
            <Link to="/new">New site</Link>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * A page-wide signal that the user's list of sites changed (for example, one was just published),
 * so parts of the page that show it, such as the My sites count in the header, load it again.
 */
const SITES_CHANGED = "proofolio:sites-changed";

export function announceSitesChanged() {
  window.dispatchEvent(new Event(SITES_CHANGED));
}

export function onSitesChanged(listener: () => void) {
  window.addEventListener(SITES_CHANGED, listener);
  return () => window.removeEventListener(SITES_CHANGED, listener);
}

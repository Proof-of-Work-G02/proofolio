import type { TemplateListResponse, WebsiteListResponse } from "@proofolio/contract-types";
import { useCallback, useEffect, useState } from "react";
import { isApiError, type ApiClient } from "../../api/index.ts";

export type WebsiteSummary = WebsiteListResponse["websites"][number];

export const FAST_INTERVAL_MS = 3_000;
export const SLOW_INTERVAL_MS = 10_000;
export const BACKOFF_AFTER_MS = 60_000;

/** Same rhythm as the job progress page (FE-27): every 3 seconds for a minute, then every 10. */
export function pollDelay(elapsedMs: number): number {
  return elapsedMs < BACKOFF_AFTER_MS ? FAST_INTERVAL_MS : SLOW_INTERVAL_MS;
}

export type MySitesState =
  | { kind: "loading" }
  | { kind: "error"; message: string; requestId: string | null }
  | {
      kind: "ready";
      websites: WebsiteSummary[];
      /** templateId -> display name. Empty when GET /api/templates failed; cards show the id. */
      templateNames: ReadonlyMap<string, string>;
      /** Set when a later poll failed; the list shown is the last good one and polling goes on. */
      problem: string | null;
    };

export type MySitesClient = Pick<
  ApiClient,
  "listWebsites" | "listTemplates" | "unpublishWebsite" | "deleteWebsite"
>;

function errorMessage(error: unknown): { message: string; requestId: string | null } {
  if (isApiError(error)) return { message: error.message, requestId: error.requestId };
  return { message: "We couldn't load your sites. Please try again.", requestId: null };
}

function namesOf(response: TemplateListResponse | null): ReadonlyMap<string, string> {
  return new Map((response?.templates ?? []).map((template) => [template.id, template.name]));
}

/**
 * Loads GET /api/websites (HTTP API Contracts §3.6) and, for the card titles, GET /api/templates.
 * While any site is PUBLISHING, the list is fetched again on the FE-27 schedule until none is.
 * A failed template lookup is not an error: cards fall back to the template id.
 */
export function useMySites(client: MySitesClient) {
  const [state, setState] = useState<MySitesState>({ kind: "loading" });
  const [run, setRun] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const startedAt = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let templateNames: ReadonlyMap<string, string> = new Map();

    function schedule(websites: WebsiteSummary[]) {
      if (websites.some((site) => site.status === "PUBLISHING")) {
        timer = setTimeout(() => void poll(), pollDelay(Date.now() - startedAt));
      }
    }

    async function load() {
      const [websites, templates] = await Promise.allSettled([
        client.listWebsites({ signal }),
        client.listTemplates({ signal }),
      ]);
      if (signal.aborted) return;
      if (websites.status === "rejected") {
        setState({ kind: "error", ...errorMessage(websites.reason) });
        return;
      }
      templateNames = namesOf(templates.status === "fulfilled" ? templates.value : null);
      setState({
        kind: "ready",
        websites: websites.value.websites,
        templateNames,
        problem: null,
      });
      schedule(websites.value.websites);
    }

    async function poll() {
      try {
        const { websites } = await client.listWebsites({ signal });
        if (signal.aborted) return;
        setState({ kind: "ready", websites, templateNames, problem: null });
        schedule(websites);
      } catch (error) {
        if (signal.aborted) return;
        if (isApiError(error) && (error.status === 401 || error.status === 403)) {
          // The client already sent a 401 to /login; nothing to poll for any more.
          setState({ kind: "error", ...errorMessage(error) });
          return;
        }
        const { message } = errorMessage(error);
        setState((current) =>
          current.kind === "ready" ? { ...current, problem: message } : current,
        );
        timer = setTimeout(() => void poll(), pollDelay(Date.now() - startedAt));
      }
    }

    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [client, run]);

  const reload = useCallback(() => {
    setState({ kind: "loading" });
    setRun((value) => value + 1);
  }, []);

  /** Fetch again after a change, keeping the current list on screen. */
  const refresh = useCallback(() => setRun((value) => value + 1), []);

  return { state, reload, refresh };
}

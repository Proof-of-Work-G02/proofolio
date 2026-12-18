import type { WebsitePreview as WebsitePreviewData } from "@proofolio/contract-types";
import { renderSite } from "@proofolio/site-renderer";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { ApiError, type ApiClient } from "../../api/index.ts";
import { examplePreview, maliciousPreview } from "./fixtures.ts";
import { PREVIEW_CSP } from "./renderPreview.ts";
import { loadTemplate } from "./templates.ts";
import { WebsitePreview, type WebsitePreviewProps } from "./WebsitePreview.tsx";

type Client = Pick<ApiClient, "getWebsitePreview"> &
  Partial<Pick<ApiClient, "updateWebsiteSection">>;

const answering = (answer: WebsitePreviewData | ApiError): Client => ({
  getWebsitePreview: () =>
    answer instanceof ApiError ? Promise.reject(answer) : Promise.resolve(answer),
});

const apiError = (status: number, code: ApiError["code"]) =>
  new ApiError({ status, code, message: "x", requestId: "req-123456" });

function show(client: Client, props: Partial<WebsitePreviewProps> = {}) {
  return render(
    <MemoryRouter>
      <WebsitePreview websiteId="website-456" client={client} {...props} />
    </MemoryRouter>,
  );
}

async function frame(): Promise<HTMLIFrameElement> {
  return (await screen.findByTitle("Website preview")) as HTMLIFrameElement;
}

const srcDoc = (iframe: HTMLIFrameElement) => iframe.getAttribute("srcdoc") ?? "";
const bodyOf = (html: string) =>
  html.slice(html.indexOf("<body>") + "<body>".length, html.lastIndexOf("</body>"));

async function templateFor(id: string, version: string) {
  const template = await loadTemplate(id, version);
  if (!template) throw new Error(`No template ${id} ${version}`);
  return template;
}

describe("WebsitePreview", () => {
  it("renders the draft in an iframe with an empty sandbox and no same-origin access", async () => {
    show(answering(examplePreview));
    const iframe = await frame();

    expect(iframe).toHaveAttribute("sandbox", "");
    const sandbox = iframe.getAttribute("sandbox") ?? "";
    expect(sandbox).not.toContain("allow-same-origin");
    expect(sandbox).not.toContain("allow-scripts");
    expect(iframe).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(srcDoc(iframe)).toContain("Alex Popescu");
    expect(srcDoc(iframe)).toContain(`content="${PREVIEW_CSP}"`);
  });

  it("puts exactly the published body inside the frame (renderer parity)", async () => {
    show(answering(examplePreview));
    const iframe = await frame();
    const template = await templateFor("classic", "1.0.0");
    const published = renderSite({ draft: examplePreview, template, mode: "publish" });

    expect(bodyOf(srcDoc(iframe))).toBe(published.bodyHtml);
  });

  it("shows the Draft banner outside the frame", async () => {
    show(answering(examplePreview));
    const iframe = await frame();
    const banner = screen.getByRole("note");

    expect(banner).toHaveTextContent("Draft");
    expect(srcDoc(iframe)).not.toContain("Only you can see this preview");
  });

  it("switches between desktop and mobile widths", async () => {
    const user = userEvent.setup();
    show(answering(examplePreview));
    const iframe = await frame();
    const desktop = screen.getByRole("button", { name: "Desktop" });
    const mobile = screen.getByRole("button", { name: "Mobile" });

    expect(desktop).toHaveAttribute("aria-pressed", "true");
    expect(iframe).toHaveAttribute("width", "1280");

    await user.click(mobile);
    expect(mobile).toHaveAttribute("aria-pressed", "true");
    expect(desktop).toHaveAttribute("aria-pressed", "false");
    expect(iframe).toHaveAttribute("width", "390");
    expect(iframe.style.width).toBe("390px");

    await user.click(desktop);
    expect(iframe).toHaveAttribute("width", "1280");
  });

  it("renders with the template version the draft names, not the latest one", async () => {
    const older = await templateFor("classic", "1.0.0");
    const newer = await templateFor("classic", "1.0.1");
    expect(older.css).not.toBe(newer.css);

    show(answering({ ...examplePreview, templateId: "classic", templateVersion: "1.0.0" }));
    const html = srcDoc(await frame());

    expect(html).toContain(older.css);
    expect(html).not.toContain(newer.css);
  });

  it("explains when the draft names a template version this build does not have", async () => {
    show(answering({ ...examplePreview, templateVersion: "9.9.9" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This website uses template classic 9.9.9",
    );
    expect(screen.queryByTitle("Website preview")).not.toBeInTheDocument();
  });

  it("shows not found on 404", async () => {
    show(answering(apiError(404, "NOT_FOUND")));

    expect(await screen.findByRole("alert")).toHaveTextContent("We couldn't find this website.");
    expect(screen.getByRole("link", { name: "Start a new website" })).toHaveAttribute(
      "href",
      "/new",
    );
    expect(screen.queryByTitle("Website preview")).not.toBeInTheDocument();
  });

  it("shows no access on 403", async () => {
    show(answering(apiError(403, "FORBIDDEN")));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("You don't have access to this website.");
    expect(alert).toHaveTextContent("req-123456");
    expect(screen.queryByTitle("Website preview")).not.toBeInTheDocument();
  });

  it("says the draft isn't ready on 409 NOT_READY and checks again", async () => {
    const user = userEvent.setup();
    const getWebsitePreview = vi
      .fn<Client["getWebsitePreview"]>()
      .mockRejectedValueOnce(apiError(409, "NOT_READY"))
      .mockResolvedValueOnce(examplePreview);
    show({ getWebsitePreview });

    expect(await screen.findByRole("alert")).toHaveTextContent("isn't ready to preview yet");
    await user.click(screen.getByRole("button", { name: "Check again" }));
    expect(await frame()).toBeInTheDocument();
    expect(getWebsitePreview).toHaveBeenCalledTimes(2);
  });

  it("offers a retry when the request fails", async () => {
    show(answering(apiError(500, "INTERNAL_ERROR")));

    expect(await screen.findByRole("alert")).toHaveTextContent("We couldn't load your preview.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("does not let a malicious draft run script", async () => {
    show(answering(maliciousPreview));
    const iframe = await frame();
    const html = srcDoc(iframe);
    const body = bodyOf(html);

    // The frame grants nothing, and a CSP blocks scripts even if the sandbox were loosened.
    expect(iframe.getAttribute("sandbox")).toBe("");
    expect(html).toContain("default-src 'none'");
    // The renderer escaped every tag and dropped every unsafe URL.
    expect(html).not.toMatch(/<script/i);
    expect(body).not.toMatch(/<(img|svg|iframe)\b/i);
    expect(body).not.toMatch(/<[^>]*\son[a-z]+=/i);
    expect(body).not.toMatch(/javascript:|data:text/i);
    expect(body).toContain("&lt;script&gt;");
    expect(body).toContain('href="https://github.com/alex-popescu-dev"');
    // Nothing reached the app.
    expect(document.title).not.toBe("pwned");
  });

  it("lists the renderer's warnings below the frame", async () => {
    show(answering(maliciousPreview));
    await frame();

    const notes = screen.getByRole("region", { name: "Notes about this preview" });
    expect(notes).toHaveTextContent('Dropped unsafe URL in section "hero".');
  });

  it("keeps Publish disabled until the publish dialog is wired in", async () => {
    show(answering(examplePreview));
    await frame();

    expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
  });

  it("opens the publish dialog from the Publish button", async () => {
    const user = userEvent.setup();
    const onPublish = vi.fn();
    show(answering(examplePreview), { onPublish });

    await user.click(await screen.findByRole("button", { name: "Publish" }));
    expect(onPublish).toHaveBeenCalledOnce();
  });

  it("does not offer Publish while the website is publishing", async () => {
    show(answering({ ...examplePreview, status: "PUBLISHING" }), { onPublish: vi.fn() });
    await frame();

    expect(screen.getByRole("button", { name: /Publishing/ })).toBeDisabled();
  });

  describe("editing the content", () => {
    const editable = (status: WebsitePreviewData["status"]): Client => ({
      ...answering({ ...examplePreview, status }),
      updateWebsiteSection: vi.fn(),
    });

    it("shows Edit content only when the client can update sections and the draft is editable", async () => {
      show(editable("PREVIEW_READY"));
      await frame();
      expect(screen.getByRole("button", { name: "Edit content" })).toBeEnabled();
    });

    it.each(["PUBLISHING", "PUBLISHED", "UNPUBLISHED"] as const)(
      "offers no editing while the website is %s",
      async (status) => {
        show(editable(status));
        await frame();
        expect(screen.queryByRole("button", { name: "Edit content" })).not.toBeInTheDocument();
      },
    );

    it("has no editing without an update method", async () => {
      show(answering(examplePreview));
      await frame();
      expect(screen.queryByRole("button", { name: "Edit content" })).not.toBeInTheDocument();
    });

    it("re-renders the preview after a section is saved", async () => {
      const edited: WebsitePreviewData = {
        ...examplePreview,
        content: {
          sections: examplePreview.content.sections.map((section) =>
            section.id === "about"
              ? { ...section, data: { ...section.data, text: "A brand new about text." } }
              : section,
          ),
        } as WebsitePreviewData["content"],
      };
      const updateWebsiteSection = vi.fn().mockResolvedValue(edited);
      const user = userEvent.setup();
      show({ ...answering(examplePreview), updateWebsiteSection });
      expect(srcDoc(await frame())).not.toContain("A brand new about text.");

      await user.click(screen.getByRole("button", { name: "Edit content" }));
      await user.click(screen.getByRole("button", { name: "About you" }));
      const text = screen.getByLabelText("About you");
      await user.clear(text);
      await user.type(text, "A brand new about text.");
      await user.click(screen.getByRole("button", { name: "Save section" }));

      await waitFor(async () => expect(srcDoc(await frame())).toContain("A brand new about text."));
      await user.click(screen.getByRole("button", { name: "Done" }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});

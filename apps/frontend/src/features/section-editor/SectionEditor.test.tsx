import type { WebsitePreview } from "@proofolio/contract-types";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError, type ApiClient } from "../../api/index.ts";
import { examplePreview } from "../website-preview/fixtures.ts";
import { SectionEditor } from "./SectionEditor.tsx";

type Client = Pick<ApiClient, "updateWebsiteSection"> &
  Partial<Pick<ApiClient, "getWebsitePreview">>;

function setup(client: Client) {
  const onSaved = vi.fn();
  const onClose = vi.fn();
  render(
    <SectionEditor
      preview={examplePreview}
      client={{ getWebsitePreview: vi.fn(), ...client }}
      onSaved={onSaved}
      onClose={onClose}
    />,
  );
  return { onSaved, onClose, user: userEvent.setup() };
}

const updated = (text: string): WebsitePreview => ({
  ...examplePreview,
  content: {
    sections: examplePreview.content.sections.map((s) =>
      s.id === "about" ? { ...s, data: { ...s.data, text } } : s,
    ),
  } as WebsitePreview["content"],
});

describe("SectionEditor", () => {
  it("lists the sections and saves only the edited one", async () => {
    const updateWebsiteSection = vi.fn().mockResolvedValue(updated("I build things."));
    const { user, onSaved } = setup({ updateWebsiteSection });

    const tabs = within(screen.getByRole("navigation", { name: "Sections" }));
    await user.click(tabs.getByRole("button", { name: "About you" }));
    const save = screen.getByRole("button", { name: "Save section" });
    expect(save).toBeDisabled();

    const text = screen.getByLabelText("About you");
    await user.clear(text);
    await user.type(text, "I build things.");
    expect(tabs.getByRole("button", { name: /About you/ })).toHaveTextContent("unsaved changes");
    await user.click(save);

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated("I build things.")));
    expect(updateWebsiteSection).toHaveBeenCalledTimes(1);
    expect(updateWebsiteSection).toHaveBeenCalledWith(
      examplePreview.websiteId,
      "about",
      expect.objectContaining({ data: expect.objectContaining({ text: "I build things." }) }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
  });

  it("does not send a section with a missing required field", async () => {
    const updateWebsiteSection = vi.fn();
    const { user } = setup({ updateWebsiteSection });
    await user.click(screen.getByRole("button", { name: "About you" }));
    await user.clear(screen.getByLabelText("About you"));
    await user.click(screen.getByRole("button", { name: "Save section" }));

    expect(updateWebsiteSection).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Check the marked fields");
    expect(screen.getByLabelText("About you")).toHaveAttribute("aria-invalid", "true");
  });

  it("shows the server's field errors on a 422", async () => {
    const updateWebsiteSection = vi.fn().mockRejectedValue(
      new ApiError({
        status: 422,
        code: "VALIDATION_ERROR",
        message: "Invalid request fields.",
        requestId: "req-1",
        details: [{ field: "location", message: "Too long." }],
      }),
    );
    const { user, onSaved } = setup({ updateWebsiteSection });
    await user.click(screen.getByRole("button", { name: "About you" }));
    await user.type(screen.getByLabelText(/Location/), "x");
    await user.click(screen.getByRole("button", { name: "Save section" }));

    expect(await screen.findByText("Too long.")).toBeInTheDocument();
    expect(onSaved).not.toHaveBeenCalled();
    // The edit is kept so it can be fixed.
    expect(screen.getByLabelText(/Location/)).toHaveValue(
      `${(examplePreview.content.sections.find((s) => s.id === "about")?.data as { location?: string }).location ?? ""}x`,
    );
  });

  it("explains a 409 and keeps the edit", async () => {
    const updateWebsiteSection = vi
      .fn()
      .mockRejectedValue(
        new ApiError({ status: 409, code: "NOT_READY", message: "x", requestId: null }),
      );
    const { user } = setup({ updateWebsiteSection });
    await user.click(screen.getByRole("button", { name: "About you" }));
    await user.type(screen.getByLabelText("About you"), " more");
    await user.click(screen.getByRole("button", { name: "Save section" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("can't be edited right now");
  });

  it("keeps edits of other sections while switching, and discards on request", async () => {
    const { user } = setup({ updateWebsiteSection: vi.fn() });
    await user.click(screen.getByRole("button", { name: "About you" }));
    await user.type(screen.getByLabelText("About you"), " extra");
    await user.click(screen.getByRole("button", { name: /Skills/ }));
    await user.click(screen.getByRole("button", { name: /About you/ }));
    expect((screen.getByLabelText("About you") as HTMLTextAreaElement).value).toMatch(/extra$/);

    await user.click(screen.getByRole("button", { name: "Discard changes" }));
    expect((screen.getByLabelText("About you") as HTMLTextAreaElement).value).not.toMatch(/extra/);
  });

  it("does not overwrite a section changed elsewhere", async () => {
    const latest = updated("From the other tab.");
    const updateWebsiteSection = vi
      .fn()
      .mockRejectedValue(
        new ApiError({ status: 409, code: "EDIT_CONFLICT", message: "x", requestId: null }),
      );
    const getWebsitePreview = vi.fn().mockResolvedValue(latest);
    const { user, onSaved } = setup({ updateWebsiteSection, getWebsitePreview });
    await user.click(screen.getByRole("button", { name: "About you" }));
    const before = (screen.getByLabelText("About you") as HTMLTextAreaElement).value;
    await user.type(screen.getByLabelText("About you"), " Mine.");
    await user.click(screen.getByRole("button", { name: "Save section" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("changed somewhere else");
    expect(updateWebsiteSection.mock.calls[0]?.[2]).toMatchObject({ baseData: { text: before } });
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(latest));
    expect(screen.getByLabelText("About you")).toHaveValue(`${before} Mine.`);
  });

  it("adds and removes project items", async () => {
    const { user } = setup({ updateWebsiteSection: vi.fn() });
    await user.click(screen.getByRole("button", { name: "Projects" }));
    const before = screen.getAllByRole("group").length;
    await user.click(screen.getByRole("button", { name: "Add a project" }));
    expect(screen.getAllByRole("group")).toHaveLength(before + 1);
    const added = screen.getAllByRole("group")[before] as HTMLElement;
    expect(within(added).getAllByRole("textbox")[0]).toHaveFocus();
    await user.click(screen.getByRole("button", { name: `Remove project ${before + 1}` }));
    expect(screen.getAllByRole("group")).toHaveLength(before);
  });

  it("closes with Done and Escape", async () => {
    const { user, onClose } = setup({ updateWebsiteSection: vi.fn() });
    await user.click(screen.getByRole("button", { name: "Done" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});

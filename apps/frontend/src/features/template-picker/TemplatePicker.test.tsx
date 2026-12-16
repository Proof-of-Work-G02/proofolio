import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { errorResponse } from "../../api/mocks/handlers.ts";
import { config } from "../../config.ts";
import { server, setupMockServer } from "../../test/mockServer.ts";
import { TemplatePicker } from "./TemplatePicker.tsx";

setupMockServer();

const templatesUrl = `${config.apiBaseUrl}/templates`;

function ControlledPicker({ onChange }: { onChange: (id: string) => void }) {
  const [value, setValue] = useState<string | null>(null);
  return (
    <TemplatePicker
      value={value}
      onChange={(id) => {
        setValue(id);
        onChange(id);
      }}
    />
  );
}

describe("TemplatePicker", () => {
  it("shows a skeleton while the templates load", async () => {
    render(<TemplatePicker value={null} onChange={() => undefined} />);

    expect(screen.getByRole("status")).toHaveTextContent("Loading templates");
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(await screen.findAllByRole("radio")).toHaveLength(2);
  });

  it("lists the templates from GET /api/templates with their required sections", async () => {
    render(<TemplatePicker value={null} onChange={() => undefined} />);

    const classic = await screen.findByRole("radio", { name: "Classic" });
    expect(classic).not.toBeChecked();
    expect(classic).toHaveAccessibleDescription(
      "A confident, deep navy portfolio with crisp sections and a bright accent. Needs: Hero, About",
    );
    expect(classic.closest(".template-card")?.querySelector("img")).toHaveAttribute(
      "src",
      "/templates/classic/1.0.1/thumbnail.webp",
    );
    expect(screen.getByRole("radio", { name: "Minimal" })).toHaveAccessibleDescription(
      "A warm, editorial portfolio with generous space and quiet typography. Needs: Hero",
    );
    expect(screen.getByRole("group", { name: "Choose a template" })).toBeInTheDocument();
  });

  it("falls back to the thumbnail on the app's own origin when the CDN one fails", async () => {
    server.use(
      http.get(templatesUrl, () =>
        HttpResponse.json({
          templates: [
            {
              id: "classic",
              version: "1.0.1",
              name: "Classic",
              description: "A classic template.",
              thumbnailUrl: "https://static.localhost/templates/classic/1.0.1/thumbnail.webp",
              sections: { required: ["HERO"], optional: [] },
            },
          ],
        }),
      ),
    );
    render(<TemplatePicker value={null} onChange={() => undefined} />);

    const image = (await screen.findByRole("radio", { name: "Classic" }))
      .closest(".template-card")
      ?.querySelector("img");
    if (!image) throw new Error("The template card has no thumbnail.");
    expect(image).toHaveAttribute(
      "src",
      "https://static.localhost/templates/classic/1.0.1/thumbnail.webp",
    );
    fireEvent.error(image);
    expect(image).toHaveAttribute("src", "/templates/classic/1.0.1/thumbnail.webp");
    // A second failure does not loop.
    fireEvent.error(image);
    expect(image).toHaveAttribute("src", "/templates/classic/1.0.1/thumbnail.webp");
  });

  it("calls onChange with the template id and shows the selection", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ControlledPicker onChange={onChange} />);

    await user.click(await screen.findByText("Minimal"));

    expect(onChange).toHaveBeenCalledWith("minimal");
    expect(screen.getByRole("radio", { name: "Minimal" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Classic" })).not.toBeChecked();
  });

  it("can be operated with the keyboard", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ControlledPicker onChange={onChange} />);
    await screen.findAllByRole("radio");

    await user.tab();
    expect(screen.getByRole("button", { name: "Previous template" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("radio", { name: "Classic" })).toHaveFocus();
    await user.keyboard(" ");
    expect(onChange).toHaveBeenLastCalledWith("classic");
    await user.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenLastCalledWith("minimal");
    expect(screen.getByRole("radio", { name: "Minimal" })).toBeChecked();
  });

  it("moves through the templates with the arrows, wrapping around", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ControlledPicker onChange={onChange} />);
    await screen.findAllByRole("radio");

    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Classic");
    await user.click(screen.getByRole("button", { name: "Next template" }));
    expect(onChange).toHaveBeenLastCalledWith("minimal");
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Minimal");
    await user.click(screen.getByRole("button", { name: "Next template" }));
    expect(onChange).toHaveBeenLastCalledWith("classic");
    await user.click(screen.getByRole("button", { name: "Previous template" }));
    expect(onChange).toHaveBeenLastCalledWith("minimal");
  });

  it("picks the first template when asked to and nothing is picked", async () => {
    const onChange = vi.fn();
    render(<TemplatePicker value={null} onChange={onChange} selectFirst />);
    await screen.findAllByRole("radio");
    expect(onChange).toHaveBeenCalledWith("classic");
  });

  it("reflects a selected value from the parent", async () => {
    render(<TemplatePicker value="classic" onChange={() => undefined} />);

    expect(await screen.findByRole("radio", { name: "Classic" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Minimal" })).not.toBeChecked();
  });

  it("shows a message when there are no templates", async () => {
    server.use(http.get(templatesUrl, () => HttpResponse.json({ templates: [] })));
    render(<TemplatePicker value={null} onChange={() => undefined} />);

    expect(await screen.findByText(/No templates are available/)).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("shows an error banner and loads again on Retry", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(
        templatesUrl,
        () => errorResponse(500, "INTERNAL_ERROR", "Something went wrong on our side."),
        { once: true },
      ),
    );
    render(<TemplatePicker value={null} onChange={() => undefined} />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong on our side.");
    expect(alert).toHaveTextContent(/Request ID: req-mock-\d+/);

    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findAllByRole("radio")).toHaveLength(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a validation error from the parent form", async () => {
    render(<TemplatePicker value={null} onChange={() => undefined} error="Pick a template." />);

    const group = await screen.findByRole("group", { name: "Choose a template" });
    expect(group).toHaveAccessibleDescription("Pick a template.");
  });
});

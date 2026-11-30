import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FileDropzone } from "./FileDropzone.tsx";

describe("FileDropzone", () => {
  it("supports keyboard selection and removal", async () => {
    const user = userEvent.setup();
    const onFileSelect = vi.fn();
    const file = new File(["cv content"], "resume.pdf", { type: "application/pdf" });
    render(<FileDropzone label="Upload a file" onFileSelect={onFileSelect} />);

    const input = screen.getByLabelText("Upload a file");
    await user.tab();
    expect(input).toHaveFocus();

    await user.upload(input, file);
    expect(onFileSelect).toHaveBeenLastCalledWith(file);
    expect(screen.getByText("resume.pdf")).toBeInTheDocument();
    expect(screen.getByText("(10 B)")).toBeInTheDocument();

    await user.tab();
    expect(screen.getByRole("button", { name: "Remove file" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onFileSelect).toHaveBeenLastCalledWith(null);
    expect(screen.queryByText("resume.pdf")).not.toBeInTheDocument();
    expect(input).toHaveFocus();
  });

  it("announces validation errors to assistive technology", () => {
    render(
      <FileDropzone
        label="Upload a file"
        error="Choose a PDF file."
        onFileSelect={() => undefined}
      />,
    );

    const input = screen.getByLabelText("Upload a file");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Choose a PDF file.");
  });

  it("accepts a file dropped on the drop area", () => {
    const onFileSelect = vi.fn();
    const file = new File(["cv content"], "resume.pdf", { type: "application/pdf" });
    render(<FileDropzone label="Upload a file" onFileSelect={onFileSelect} />);

    const dropzone = screen.getByText("Choose a file or drop it here").closest(".file-dropzone");
    if (!dropzone) throw new Error("Missing file drop area");

    fireEvent.drop(dropzone, { dataTransfer: { files: [file] } });

    expect(onFileSelect).toHaveBeenCalledWith(file);
    expect(screen.getByText("resume.pdf")).toBeInTheDocument();
  });
});

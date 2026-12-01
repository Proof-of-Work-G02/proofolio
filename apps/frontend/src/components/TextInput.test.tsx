import { render, screen } from "@testing-library/react";
import { TextInput } from "./TextInput.tsx";

describe("TextInput", () => {
  it("associates the error message with the labeled input", () => {
    render(<TextInput label="Email address" error="Enter a valid email address." />);

    const input = screen.getByRole("textbox", { name: "Email address" });
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Enter a valid email address.");
  });

  it("connects hint and error text to the input", () => {
    render(<TextInput label="Name" hint="Use your public name." error="Name is required." />);

    expect(screen.getByRole("textbox", { name: "Name" })).toHaveAccessibleDescription(
      "Use your public name. Name is required.",
    );
  });
});

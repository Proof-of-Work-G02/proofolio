import {
  emptyItem,
  fromFormState,
  SECTION_DEFS,
  toFormState,
  type FormState,
} from "./sectionForm.ts";

const PROJECTS = SECTION_DEFS.PROJECTS ?? { label: "", fields: [] };
const first = (state: FormState) => {
  const item = state.items[0];
  if (!item) throw new Error("No item");
  return item;
};

describe("sectionForm", () => {
  it("round-trips ABOUT and drops an emptied optional field", () => {
    const state = toFormState("ABOUT", { text: "Hello.", location: "Cluj" });
    expect(state.fields).toEqual({ text: "Hello.", location: "Cluj" });
    state.fields.location = "  ";
    state.fields.text = "  New text.  ";
    expect(fromFormState("ABOUT", state, { text: "Hello.", location: "Cluj" })).toEqual({
      data: { text: "New text." },
      errors: null,
    });
  });

  it("requires the required fields", () => {
    const state = toFormState("HERO", { title: "Alex" });
    state.fields.title = "";
    const result = fromFormState("HERO", state, { title: "Alex" });
    expect(result.errors).toEqual({ title: "Name or title is required." });
  });

  it("keeps fields it does not show: hero links and skill groups", () => {
    const links = [{ label: "GitHub", url: "https://github.com/a" }];
    const hero = toFormState("HERO", { title: "Alex", links });
    hero.fields.title = "Alex P.";
    expect(fromFormState("HERO", hero, { title: "Alex", links }).data).toEqual({
      title: "Alex P.",
      links,
    });

    const groups = [{ label: "Languages", items: ["Python"] }];
    const skills = toFormState("SKILLS", { items: ["Python", "SQL"], groups });
    expect(skills.fields.items).toBe("Python\nSQL");
    skills.fields.items = "Python\n\n Go \n";
    expect(fromFormState("SKILLS", skills, { items: ["Python", "SQL"], groups }).data).toEqual({
      items: ["Python", "Go"],
      groups,
    });
  });

  it("edits, removes and adds project items and checks links", () => {
    const original = {
      items: [
        { name: "api", url: "https://github.com/a/api", technologies: ["Python", "SQL"] },
        { name: "old" },
      ],
    };
    const state = toFormState("PROJECTS", original);
    expect(state.items[0]).toMatchObject({ name: "api", technologies: "Python, SQL" });
    state.items.splice(1, 1);
    state.items.push({ ...emptyItem(PROJECTS), name: "new", technologies: "Go" });
    expect(fromFormState("PROJECTS", state, original).data).toEqual({
      items: [
        { name: "api", url: "https://github.com/a/api", technologies: ["Python", "SQL"] },
        { name: "new", technologies: ["Go"] },
      ],
    });

    first(state).url = "javascript:alert(1)";
    expect(fromFormState("PROJECTS", state, original).errors).toEqual({
      "items.0.url": "Use a full link that starts with https://",
    });
  });

  it("ignores blank items but refuses an empty list", () => {
    const state = toFormState("PROJECTS", { items: [{ name: "api" }] });
    state.items = [emptyItem(PROJECTS)];
    expect(fromFormState("PROJECTS", state, { items: [{ name: "api" }] }).errors).toEqual({
      items: "Keep at least one project.",
    });
  });

  it("validates dates and the current-job flag", () => {
    const original = {
      items: [{ company: "Acme", position: "Dev", startDate: "2022-03", isCurrent: true }],
    };
    const state = toFormState("EXPERIENCE", original);
    expect(first(state).isCurrent).toBe("true");
    first(state).startDate = "March 2022";
    first(state).endDate = "2023-01";
    expect(fromFormState("EXPERIENCE", state, original).errors).toEqual({
      "items.0.startDate": "Use YYYY, YYYY-MM or YYYY-MM-DD",
      "items.0.endDate": "A current job has no end date.",
    });
  });

  it("checks the contact email and keeps the links", () => {
    const original = { email: "a@b.co", links: [{ label: "L", url: "https://x.dev" }] };
    const state = toFormState("CONTACT", original);
    state.fields.email = "nope";
    expect(fromFormState("CONTACT", state, original).errors).toEqual({
      email: "Enter a valid email address",
    });
    state.fields.email = "";
    expect(fromFormState("CONTACT", state, original).data).toEqual({ links: original.links });
  });
});

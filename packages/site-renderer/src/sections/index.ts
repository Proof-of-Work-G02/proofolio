import type { SectionComponentMap } from "../types";
import { AboutSection } from "./AboutSection";
import { ContactSection } from "./ContactSection";
import { EducationSection } from "./EducationSection";
import { ExperienceSection } from "./ExperienceSection";
import { HeroSection } from "./HeroSection";
import { ProjectsSection } from "./ProjectsSection";
import { SkillsSection } from "./SkillsSection";

export {
  AboutSection,
  ContactSection,
  EducationSection,
  ExperienceSection,
  HeroSection,
  ProjectsSection,
  SkillsSection,
};

export const defaultSectionComponents: SectionComponentMap = {
  HERO: HeroSection,
  ABOUT: AboutSection,
  EXPERIENCE: ExperienceSection,
  EDUCATION: EducationSection,
  SKILLS: SkillsSection,
  PROJECTS: ProjectsSection,
  CONTACT: ContactSection,
};

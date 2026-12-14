import { useNavigate } from "react-router";
import { Stepper } from "../components/Stepper.tsx";
import { SourceForm } from "../features/source-form/SourceForm.tsx";

const STEPS = [
  { label: "Add your sources", status: "active" },
  { label: "Build", status: "pending" },
  { label: "Preview", status: "pending" },
  { label: "Publish", status: "pending" },
] as const;

export function NewSitePage() {
  const navigate = useNavigate();
  return (
    <>
      <h1>Create your website</h1>
      <Stepper steps={[...STEPS]} label="Website steps" />
      <p>
        Upload your CV, and add your GitHub profile and LinkedIn export if you like. We build your
        site from them; you can preview it before anything is published.
      </p>
      <SourceForm onSubmitted={(jobId) => void navigate(`/jobs/${encodeURIComponent(jobId)}`)} />
    </>
  );
}

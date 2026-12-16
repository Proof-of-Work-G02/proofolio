import { useState } from "react";
import { useNavigate } from "react-router";
import { Stepper, type Step } from "../components/Stepper.tsx";
import { SourceForm, type SourceFormStep } from "../features/source-form/SourceForm.tsx";

const LABELS = ["Add your sources", "Choose a design", "Build", "Preview", "Publish"] as const;

function stepsFor(current: SourceFormStep): Step[] {
  const active = current === "sources" ? 0 : 1;
  return LABELS.map((label, index) => ({
    label,
    status: index < active ? "done" : index === active ? "active" : "pending",
  }));
}

export function NewSitePage() {
  const navigate = useNavigate();
  const [step, setStep] = useState<SourceFormStep>("sources");
  return (
    <>
      <div className={`new-site__head new-site__head--${step}`}>
        <h1>{step === "sources" ? "Create your website" : "Choose your design"}</h1>
        <Stepper steps={stepsFor(step)} label="Website steps" />
        {step === "sources" && (
          <p>
            Upload your CV, and add your GitHub profile and LinkedIn export if you like. We build
            your site from them; you can preview it before anything is published.
          </p>
        )}
      </div>
      <SourceForm
        onStepChange={setStep}
        onSubmitted={(jobId) => void navigate(`/jobs/${encodeURIComponent(jobId)}`)}
      />
    </>
  );
}

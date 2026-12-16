import { useState } from "react";
import { useNavigate } from "react-router";
import { RisingLetters, SceneBackdrop } from "../components/SceneBackdrop.tsx";
import { Stepper, type Step } from "../components/Stepper.tsx";
import { SourceForm, type SourceFormStep } from "../features/source-form/SourceForm.tsx";
import "./NewSitePage.css";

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
  // One tree for both steps, so the form (and what was entered) stays mounted between them.
  return (
    <div className={`new-site new-site--${step}`}>
      {step === "sources" && <SceneBackdrop word="Your CV" />}
      <div className={`new-site__head new-site__head--${step}`}>
        {step === "design" && <h1>Choose your design</h1>}
        <Stepper steps={stepsFor(step)} label="Website steps" />
        {step === "sources" && (
          <>
            <h1 className="new-site__title" aria-label="Create your website">
              <span>
                <RisingLetters text="Create your" />
              </span>
              <span className="new-site__title-outline">
                <RisingLetters text="website" step={45} />
              </span>
            </h1>
            <p className="new-site__lead">
              Upload your CV, and add your GitHub profile and LinkedIn export if you like. We build
              your site from them; you can preview it before anything is published.
            </p>
            <ol className="new-site__how">
              <li>
                <strong>01</strong> Add your sources
              </li>
              <li>
                <strong>02</strong> Pick a design
              </li>
              <li>
                <strong>03</strong> Preview and publish
              </li>
            </ol>
          </>
        )}
      </div>
      <div className="new-site__panel">
        <SourceForm
          onStepChange={setStep}
          onSubmitted={(jobId) => void navigate(`/jobs/${encodeURIComponent(jobId)}`)}
        />
      </div>
    </div>
  );
}

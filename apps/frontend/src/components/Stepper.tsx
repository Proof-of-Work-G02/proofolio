export type StepStatus = "pending" | "active" | "done" | "failed";

export interface Step {
  label: string;
  status: StepStatus;
}

export interface StepperProps {
  steps: Step[];
  label?: string;
}

export function Stepper({ steps, label = "Progress" }: StepperProps) {
  return (
    <ol className="stepper" aria-label={label}>
      {steps.map((step, index) => (
        <li
          className={`stepper__step stepper__step--${step.status}`}
          key={`${step.label}-${index}`}
          aria-label={`Step ${index + 1}: ${step.label}, ${step.status}`}
          aria-current={step.status === "active" ? "step" : undefined}
        >
          <span className="stepper__marker" aria-hidden="true">
            {index + 1}
          </span>
          <span>
            {step.label}
            <span className="visually-hidden">: {step.status}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

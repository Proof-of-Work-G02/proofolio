import { useParams } from "react-router";
import { RisingLetters, SceneBackdrop } from "../components/SceneBackdrop.tsx";
import { JobProgress } from "../features/job-progress/JobProgress.tsx";

export function JobStatusPage() {
  const { jobId = "" } = useParams();
  return (
    <div className="scene-page job-page">
      <SceneBackdrop word="Building" />
      <div className="job-page__head">
        <p className="scene-eyebrow" aria-hidden="true">
          <span className="scene-eyebrow__star">✱</span>
          <span>Step 3</span>
          <span className="scene-eyebrow__rule" />
          <span>Build</span>
        </p>
        <h1 className="scene-title" aria-label="Building your website">
          <span>
            <RisingLetters text="Building your" />
          </span>
          <span className="scene-title__outline">
            <RisingLetters text="website" step={45} />
          </span>
        </h1>
        <p className="job-page__lead">
          We read your sources and put your site together. This page updates by itself, so you can
          leave it open.
        </p>
      </div>
      <div className="scene-panel job-page__panel">
        {/* key: a different job starts from a clean state. */}
        <JobProgress key={jobId} jobId={jobId} />
      </div>
    </div>
  );
}

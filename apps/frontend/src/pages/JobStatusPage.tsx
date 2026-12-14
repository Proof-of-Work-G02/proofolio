import { useParams } from "react-router";
import { JobProgress } from "../features/job-progress/JobProgress.tsx";

export function JobStatusPage() {
  const { jobId = "" } = useParams();
  return (
    <>
      <h1>Building your website</h1>
      {/* key: a different job starts from a clean state. */}
      <JobProgress key={jobId} jobId={jobId} />
    </>
  );
}

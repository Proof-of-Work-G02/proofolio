import { useParams } from "react-router";

export function JobStatusPage() {
  const { jobId } = useParams();
  return (
    <>
      <h1>Job status</h1>
      <p>Job {jobId}</p>
    </>
  );
}

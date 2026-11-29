import { useParams } from "react-router";

export function WebsitePreviewPage() {
  const { websiteId } = useParams();
  return (
    <>
      <h1>Website preview</h1>
      <p>Website {websiteId}</p>
    </>
  );
}

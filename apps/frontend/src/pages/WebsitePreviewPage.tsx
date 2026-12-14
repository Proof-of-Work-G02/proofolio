import { useParams } from "react-router";
import { WebsitePreview } from "../features/website-preview/WebsitePreview.tsx";

export function WebsitePreviewPage() {
  const { websiteId = "" } = useParams();
  return (
    <>
      <h1>Preview your website</h1>
      {/* key: a different website starts from a clean state. Publish dialog: FE-31. */}
      <WebsitePreview key={websiteId} websiteId={websiteId} />
    </>
  );
}

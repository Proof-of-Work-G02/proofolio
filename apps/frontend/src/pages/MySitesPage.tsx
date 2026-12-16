import { RisingLetters, SceneBackdrop } from "../components/SceneBackdrop.tsx";
import { MySites } from "../features/my-sites/MySites.tsx";

export function MySitesPage() {
  return (
    <div className="sites-page">
      <SceneBackdrop word="My sites" />
      <MySites
        heading={
          <h1 className="my-sites__title" aria-label="My sites">
            <RisingLetters text="My sites" />
          </h1>
        }
      />
    </div>
  );
}

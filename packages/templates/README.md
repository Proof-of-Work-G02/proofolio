# Portfolio templates

Released templates are immutable, versioned bundles under `<id>/<semver>/`. Each bundle
contains its contract-validated `template.json`, `theme.css`, and WebP thumbnail.

From the repository root, run:

```sh
npm run build:templates
```

The build validates each manifest against
`contracts/schemas/website/template-manifest.schema.json`, generates `registry.json`, and
copies each thumbnail to `apps/frontend/public/templates/<id>/<version>/` for local preview.
The registry points at the production thumbnail URL:
`https://static.ourdomain.com/templates/<id>/<version>/thumbnail.webp`.

The existing MSW handler can mock the Core Backend's template-list API. Backend/Website
Service image destinations and a Compose static-host route are not defined yet, so the build
does not modify those services. The frontend mock maps versioned CDN thumbnail URLs to the
copied local Vite public assets.

## View rendered samples

With the renderer and template dependencies installed, generate full-page previews using the
shared renderer and the `website-draft.json` fixture:

```sh
npm run preview:templates
cd apps/frontend
npm run dev:mock
```

Open `http://localhost:5173/template-previews/classic/1.0.0.html` or
`http://localhost:5173/template-previews/minimal/1.0.0.html`. These generated sample pages
are local-only and are ignored by Git.

`registry.json` is a hand-made fixture (a list of `template.json` manifests, Template System
Spec §4) that Core Backend serves until FE-29 generates the real one.

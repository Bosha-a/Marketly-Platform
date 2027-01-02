# ADR-0014: Web UI Stack

- **Status**: Accepted
- **Date**: 2027-01-02
- **Deciders**: Repository owner
- **Related Specs**: `015-app-shell-onboarding`, `020-visual-design`

## Context

ADR-0002 left styling, components, forms and browser tests to feature 015. The app needs one visual
style in light and dark, WCAG 2.2 AA, and a content security policy without `unsafe-inline` scripts.

## Decision

| Need | Choice | Version |
| --- | --- | --- |
| Styling | `tailwindcss`, `@tailwindcss/postcss` (dev) | 4.3.5 |
| Forms | `react-hook-form` | 7.95.0 |
| Form rules shared with zod | `@hookform/resolvers` | 7.1.2 |
| Browser tests (added with those tests) | `@playwright/test` (dev) | 1.66.1 |
| Accessibility checks (added with those tests) | `@axe-core/playwright` (dev, MPL-2.0) | 4.14.1 |

- No component library. Native controls and `<dialog>` cover the need, styled from design tokens in
  `apps/web/src/app/globals.css`.
- Noto Sans and Noto Sans Arabic (SIL OFL 1.1) are served from our own site. The licenses are next to
  the files in `apps/web/src/app/fonts/`.
- The theme follows the device until the user chooses. The choice is a `theme` cookie, so the server
  sends the right theme and no inline script is needed.
- Every page renders per request, because each response carries a new CSP nonce.

## Alternatives

- **shadcn/ui**: more code to own for controls the browser already provides.
- **System fonts**: Arabic text looks different on every device.
- **Theme in local storage**: needs an inline script, or the page flashes the wrong theme.

## Consequences

- `light-dark()` in CSS needs Chrome 123, Safari 17.5 or Firefox 120, or later.
- Pages can't be served as static files from a CDN.

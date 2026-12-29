# Public pages

Served by the coordinator (`coordinator/wrangler.toml`), together with `/stats.json` and `/join.txt`:

- `public/index.html` (English) and `public/de/index.html` (German): start page. Change both together.
- `public/how/` (English) and `public/de/how/` (German): sources, checks and their order. Change both together, and `coordinator/src/pages.ts` (`/join.txt`) when the steps change.
- `public/review/`: reading cards in the browser, both languages in one page.

Preview with `npm run dev` in `coordinator/`, publish with `npx wrangler deploy` there.

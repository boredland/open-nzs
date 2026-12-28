# Contributor page

Static page at https://nazis-verteilen.boredland.workers.dev that explains how to take part.

Preview: `python3 -m http.server -d public`. Publish, from this folder:

```bash
export CLOUDFLARE_ACCOUNT_ID=...   # only needed if your login covers several accounts
cf deploy public
```

The app name comes from `package.json`. When the project opens, update the "Not open yet" note
and the `SERVER` address. Every change belongs in both languages: `public/index.html`
(English) and `public/de/index.html` (German).

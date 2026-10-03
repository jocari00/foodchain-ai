# FoodChain AI — web

Next.js (App Router, TypeScript) front end. It calls the FastAPI backend in `../api`.

```bash
npm install
npm run dev        # http://localhost:3000
```

The API must be running too (`uvicorn api.main:app --reload` from the repo root).
Set `API_URL` (in `web/.env.local` locally, or in Vercel's env settings) if the API is not on `http://localhost:8000`.

Note: this is Next.js 16. Its docs are bundled in `node_modules/next/dist/docs/` (see `AGENTS.md`).

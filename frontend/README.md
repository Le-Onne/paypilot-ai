# PayPilot dashboard

React + TypeScript (Vite) frontend for the PayPilot API. See the main
[README](../README.md#run-phase-6) for how to run it next to the backend.

```
src/
  api/          typed fetch client + TypeScript mirrors of the Pydantic models
  components/   report, citation panel, workflow path, log timeline, badges
  lib/          formatting, citation parsing, eval scoring, shared state
  pages/        Investigate, Transactions, Transaction detail, Evaluation
  test/         Vitest + Testing Library tests (fetch is mocked)
```

| Command | What it does |
| --- | --- |
| `npm run dev` | Dev server on http://localhost:5173, proxying `/api` to the API on port 8000 |
| `npm test` | Unit and component tests |
| `npm run lint` | oxlint |
| `npm run build` | Type-check and build into `dist/` |

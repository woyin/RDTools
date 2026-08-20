# RDTools frontend

The RDTools web client is a React 19 application built with Vite, React Router, Tailwind CSS, and Recharts. It communicates with the FastAPI service through `/api/v1`.

## Development

Node.js 24 and npm are required.

```bash
npm ci
npm run dev
```

The development server runs on port 3000 and proxies API requests to `http://localhost:8000`.

## Validation

```bash
npm run lint
npm test
npm run test:coverage
npm run typecheck
npm run build
```

The generated OpenAPI client types are part of the API contract. Regenerate them only after backend API changes:

```bash
npm run generate:api-types
```

Run the backend service separately as described in the repository [README](../README.md).

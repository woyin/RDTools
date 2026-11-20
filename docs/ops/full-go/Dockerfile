# Candidate only. Do not replace the root image before full parity acceptance.
FROM node:22-alpine AS frontend
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM golang:1.26-alpine AS build
WORKDIR /src
COPY backend-go/go.mod backend-go/go.sum ./
RUN go mod download
COPY backend-go/ ./
RUN CGO_ENABLED=0 go build -trimpath -o /out/rdtools-server ./cmd/server && \
    CGO_ENABLED=0 go build -trimpath -o /out/rdtools-migrate ./cmd/migrate && \
    CGO_ENABLED=0 go build -trimpath -o /out/rdtools-admin ./cmd/admin && \
    CGO_ENABLED=0 go build -trimpath -o /out/rdtools-mcp ./cmd/mcp

FROM alpine:3.23
RUN apk add --no-cache ca-certificates git tzdata && \
    addgroup -S rdtools && adduser -S -G rdtools rdtools && \
    mkdir -p /app/uploads /app/code_agent_workspaces /app/delivery_artifacts && chown -R rdtools:rdtools /app
COPY --from=build /out/ /usr/local/bin/
COPY --from=frontend /frontend/dist /app/static
WORKDIR /app
USER rdtools
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 CMD ["/usr/local/bin/rdtools-server", "readiness"]
EXPOSE 8082 8081
ENTRYPOINT ["/usr/local/bin/rdtools-server"]

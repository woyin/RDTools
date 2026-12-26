# Candidate only. Do not replace the root image before full parity acceptance.
FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS frontend
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM golang:1.27-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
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

package api

import "context"

// ProcessOneIntegrationDelivery claims and attempts one inbound delivery using worker as the lease owner. The boolean reports whether a delivery was claimed.
func (s *Server) ProcessOneIntegrationDelivery(ctx context.Context, worker string) (bool, error) {
	return s.store.ProcessOneIntegrationDelivery(ctx, worker)
}

// PurgeExpiredIntegrationPayloads removes expired inbound delivery payloads and returns the count reported by storage.
func (s *Server) PurgeExpiredIntegrationPayloads(ctx context.Context) (int64, error) {
	return s.store.PurgeExpiredIntegrationPayloads(ctx)
}

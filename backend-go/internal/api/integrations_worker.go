package api

import "context"

func (s *Server) ProcessOneIntegrationDelivery(ctx context.Context, worker string) (bool, error) {
	return s.store.ProcessOneIntegrationDelivery(ctx, worker)
}

func (s *Server) PurgeExpiredIntegrationPayloads(ctx context.Context) (int64, error) {
	return s.store.PurgeExpiredIntegrationPayloads(ctx)
}

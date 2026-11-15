export interface DeliveryStats {
  backlog_count: number;
  in_progress_count: number;
  done_count: number;
  validation_pending_count: number;
  validation_failure_count: number;
  release_risk_count: number;
}

export const defaultStats: DeliveryStats = {
  backlog_count: 0,
  in_progress_count: 0,
  done_count: 0,
  validation_pending_count: 0,
  validation_failure_count: 0,
  release_risk_count: 0,
};

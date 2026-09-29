import { Navigate } from 'react-router-dom';

/**
 * JR-M06: the issues surface is retired — defects are bug-type work items.
 * Visiting /issues lands on the work-item pool with the type filter set to
 * Bug so historical links keep working.
 */
export default function Issues() {
  return <Navigate to="/work-items?type=bug" replace />;
}

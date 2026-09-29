import { Navigate } from 'react-router-dom';

/**
 * 需求已并入事项（JR-M08）：需求域由 requirement_kind 非空的工作事项承载，
 * 本页面退役，统一跳转到事项列表。（需求维度的筛选字段随 JR-U05 的 RQL 提供）
 */
export default function Requirements() {
  return <Navigate to="/work-items" replace />;
}

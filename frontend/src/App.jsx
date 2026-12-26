import React, { lazy, Suspense } from 'react';
import { Routes, Route, Navigate, useRouteError } from 'react-router-dom';
import MainLayout from './layouts/MainLayout';
import useFeatures from './hooks/useFeatures';

const Login = lazy(() => import('./pages/Login'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Workspace = lazy(() => import('./pages/Workspace'));
const WorkItems = lazy(() => import('./pages/WorkItems'));
// JR-U01: full-page work item detail with permalinks.
const WorkItemDetailPage = lazy(() => import('./features/work-item-detail/WorkItemDetailPage'));
const ProjectBoardPage = lazy(() => import('./features/board/ProjectBoardPage'));
const BacklogPage = lazy(() => import('./features/backlog/BacklogPage'));
const MyWorkPage = lazy(() => import('./features/my-work/MyWorkPage'));
const Insights = lazy(() => import('./pages/Insights'));
const Projects = lazy(() => import('./pages/Projects'));
const ProjectDetail = lazy(() => import('./pages/ProjectDetail'));
const Approvals = lazy(() => import('./pages/Approvals'));
const Traceability = lazy(() => import('./pages/Traceability'));
const ValueMap = lazy(() => import('./pages/ValueMap'));
const Permissions = lazy(() => import('./pages/Permissions'));
const Workflows = lazy(() => import('./pages/Workflows'));
const Automations = lazy(() => import('./pages/Automations'));
const Notifications = lazy(() => import('./pages/Notifications'));
const AccountSettings = lazy(() => import('./pages/AccountSettings'));
const AdminUsers = lazy(() => import('./pages/AdminUsers'));
const Requirements = lazy(() => import('./pages/Requirements'));
const Processes = lazy(() => import('./pages/Processes'));
const Issues = lazy(() => import('./pages/Issues'));
const TestCases = lazy(() => import('./pages/TestCases'));
const TestRuns = lazy(() => import('./pages/TestRuns'));
const Sprints = lazy(() => import('./pages/Sprints'));
const Releases = lazy(() => import('./pages/Releases'));
const AIAssistant = lazy(() => import('./pages/AIAssistant'));
const AIAgent = lazy(() => import('./pages/AIAgent'));
const AISDLC = lazy(() => import('./pages/AISDLC'));
const AIGovernance = lazy(() => import('./pages/AIGovernance'));
const PortfolioGovernance = lazy(() => import('./pages/PortfolioGovernance'));
const Wiki = lazy(() => import('./pages/Wiki'));
const MetricsDashboard = lazy(() => import('./pages/MetricsDashboard'));
const AIEfficiencyDashboard = lazy(() => import('./pages/Metrics/AIEfficiencyDashboard'));
const Repositories = lazy(() => import('./pages/Repositories'));
const TeamManagement = lazy(() => import('./pages/TeamManagement'));
const SprintReports = lazy(() => import('./pages/SprintReports'));
const DefectAnalysis = lazy(() => import('./pages/DefectAnalysis'));
const CustomDashboard = lazy(() => import('./pages/CustomDashboard'));
const IntegrationsPage = lazy(() => import('./pages/Integrations'));
const ComponentManagement = lazy(() => import('./pages/ComponentManagement'));
const CSVImport = lazy(() => import('./pages/CSVImport'));
const VersionManagement = lazy(() => import('./pages/VersionManagement'));
const PMAssessment = lazy(() => import('./pages/PMAssessment'));
const GanttChartPage = lazy(() => import('./pages/GanttChartPage'));
const LeanKanban = lazy(() => import('./pages/LeanKanban'));
const FiveWhys = lazy(() => import('./pages/FiveWhys'));
const ProjectWizard = lazy(() => import('./pages/ProjectWizard'));
const ProcessTemplates = lazy(() => import('./pages/ProcessTemplates'));
const Enterprise = lazy(() => import('./pages/Enterprise'));
const AuditLogs = lazy(() => import('./pages/AuditLogs'));
const Anomalies = lazy(() => import('./pages/Anomalies'));
const SystemHealth = lazy(() => import('./pages/SystemHealth'));

function ProtectedRoute({ children }) {
  const token = localStorage.getItem('token');
  if (!token) return <Navigate to="/login" replace />;
  return children;
}

/**
 * JR-B01: module routes stay registered, but optional modules render a
 * "模块未启用" page until an admin enables them via RDTOOLS_FEATURES__*.
 */
function ModuleDisabled({ moduleName }) {
  return (
    <div className="p-6 text-center" role="status">
      <p className="text-lg font-medium text-gray-700 dark:text-gray-200 mb-2">模块未启用</p>
      <p className="text-sm text-gray-500 dark:text-gray-400">
        {moduleName} 模块当前未启用。管理员可通过 RDTOOLS_FEATURES__* 配置开启。
      </p>
    </div>
  );
}

function FeatureGate({ module: moduleName, children }) {
  const { features } = useFeatures();
  if (features === null || features[moduleName] !== false) return children;
  return <ModuleDisabled moduleName={moduleName} />;
}

export { FeatureGate };

function RouteError() {
  const error = useRouteError();
  console.error('Route error:', error);
  return (
    <div className="p-6 text-center">
      <p className="text-red-500 mb-2">页面加载失败</p>
      <button
        onClick={() => window.location.reload()}
        className="text-sm text-blue-500 hover:underline"
      >
        重新加载
      </button>
    </div>
  );
}

export default function App() {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-gray-500">加载中...</div>}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          path="/"
          element={
            <ProtectedRoute>
              <MainLayout />
            </ProtectedRoute>
          }
          errorElement={<RouteError />}
        >
          <Route index element={<Workspace />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="work-items" element={<WorkItems />} />
          <Route path="my-work" element={<MyWorkPage />} />
          <Route path="browse/:key" element={<WorkItemDetailPage />} />
          <Route path="insights" element={<FeatureGate module="insights"><Insights /></FeatureGate>} />
          <Route path="projects" element={<Projects />} />
          <Route path="projects/wizard" element={<ProjectWizard />} />
          <Route path="projects/:id" element={<ProjectDetail />} />
          <Route path="projects/:key/board" element={<ProjectBoardPage />} />
          <Route path="projects/:key/backlog" element={<BacklogPage />} />
          <Route path="approvals" element={<Approvals />} />
          <Route path="traceability" element={<FeatureGate module="traceability"><Traceability /></FeatureGate>} />
          <Route path="value-map" element={<FeatureGate module="value_map"><ValueMap /></FeatureGate>} />
          <Route path="permissions" element={<Permissions />} />
          <Route path="workflows" element={<Workflows />} />
          <Route path="automations" element={<Automations />} />
          <Route path="notifications" element={<Notifications />} />
          <Route path="account" element={<AccountSettings />} />
          <Route path="admin/users" element={<AdminUsers />} />
          <Route path="requirements" element={<Requirements />} />
          <Route path="processes" element={<FeatureGate module="processes"><Processes /></FeatureGate>} />
          <Route path="process-templates" element={<ProcessTemplates />} />
          <Route path="enterprise" element={<Enterprise />} />
          <Route path="audit-logs" element={<AuditLogs />} />
          <Route path="anomalies" element={<Anomalies />} />
          <Route path="system-health" element={<SystemHealth />} />
          <Route path="issues" element={<Issues />} />
          <Route path="test-cases" element={<TestCases />} />
          <Route path="test-runs" element={<TestRuns />} />
          <Route path="sprints" element={<Sprints />} />
          <Route path="releases" element={<Releases />} />
          <Route path="repos" element={<FeatureGate module="repos"><Repositories /></FeatureGate>} />
          <Route path="team" element={<TeamManagement />} />
          <Route path="ai" element={<AIAssistant />} />
          <Route path="ai-agent" element={<FeatureGate module="ai_agent"><AIAgent /></FeatureGate>} />
          <Route path="ai-sdlc" element={<FeatureGate module="ai_sdlc"><AISDLC /></FeatureGate>} />
          <Route path="ai-governance" element={<AIGovernance />} />
          <Route path="portfolio-governance" element={<PortfolioGovernance />} />
          <Route path="wiki" element={<Wiki />} />
          <Route path="metrics" element={<FeatureGate module="metrics"><MetricsDashboard /></FeatureGate>} />
          <Route path="metrics/ai-efficiency" element={<FeatureGate module="metrics"><AIEfficiencyDashboard /></FeatureGate>} />
          <Route path="sprint-reports" element={<SprintReports />} />
          <Route path="defect-analysis" element={<FeatureGate module="defect_analysis"><DefectAnalysis /></FeatureGate>} />
          <Route path="custom-dashboard" element={<FeatureGate module="custom_dashboard"><CustomDashboard /></FeatureGate>} />
          <Route path="integrations" element={<IntegrationsPage />} />
          <Route path="components" element={<ComponentManagement />} />
          <Route path="components/:projectId" element={<ComponentManagement />} />
          <Route path="csv-import" element={<CSVImport />} />
          <Route path="versions" element={<VersionManagement />} />
          <Route path="pm-assessment" element={<FeatureGate module="pm_assessment"><PMAssessment /></FeatureGate>} />
          <Route path="gantt" element={<GanttChartPage />} />
          <Route path="lean-kanban" element={<FeatureGate module="lean_kanban"><LeanKanban /></FeatureGate>} />
          <Route path="five-whys" element={<FeatureGate module="five_whys"><FiveWhys /></FeatureGate>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
}

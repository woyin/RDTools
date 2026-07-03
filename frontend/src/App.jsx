import { lazy, Suspense } from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import MainLayout from './layouts/MainLayout';

const Login = lazy(() => import('./pages/Login'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Workspace = lazy(() => import('./pages/Workspace'));
const WorkItems = lazy(() => import('./pages/WorkItems'));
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
const MetricsDashboard = lazy(() => import('./pages/MetricsDashboard'));
const Wiki = lazy(() => import('./pages/Wiki'));
const Repositories = lazy(() => import('./pages/Repositories'));
const TeamManagement = lazy(() => import('./pages/TeamManagement'));
const SprintReports = lazy(() => import('./pages/SprintReports'));
const DefectAnalysis = lazy(() => import('./pages/DefectAnalysis'));
const CustomDashboard = lazy(() => import('./pages/CustomDashboard'));
const IntegrationsPage = lazy(() => import('./pages/Integrations'));
const ComponentManagement = lazy(() => import('./pages/ComponentManagement'));
const CSVImport = lazy(() => import('./pages/CSVImport'));
const VersionManagement = lazy(() => import('./pages/VersionManagement'));

function ProtectedRoute({ children }) {
  const token = localStorage.getItem('token');
  if (!token) return <Navigate to="/login" replace />;
  return children;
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
        >
          <Route index element={<Workspace />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="work-items" element={<WorkItems />} />
          <Route path="insights" element={<Insights />} />
          <Route path="projects" element={<Projects />} />
          <Route path="projects/:id" element={<ProjectDetail />} />
          <Route path="approvals" element={<Approvals />} />
          <Route path="traceability" element={<Traceability />} />
          <Route path="value-map" element={<ValueMap />} />
          <Route path="permissions" element={<Permissions />} />
          <Route path="workflows" element={<Workflows />} />
          <Route path="automations" element={<Automations />} />
          <Route path="notifications" element={<Notifications />} />
          <Route path="requirements" element={<Requirements />} />
          <Route path="processes" element={<Processes />} />
          <Route path="issues" element={<Issues />} />
          <Route path="test-cases" element={<TestCases />} />
          <Route path="test-runs" element={<TestRuns />} />
          <Route path="sprints" element={<Sprints />} />
          <Route path="releases" element={<Releases />} />
          <Route path="wiki" element={<Wiki />} />
          <Route path="repos" element={<Repositories />} />
          <Route path="team" element={<TeamManagement />} />
          <Route path="ai" element={<AIAssistant />} />
          <Route path="ai-agent" element={<AIAgent />} />
          <Route path="ai-sdlc" element={<AISDLC />} />
          <Route path="metrics" element={<MetricsDashboard />} />
          <Route path="sprint-reports" element={<SprintReports />} />
          <Route path="defect-analysis" element={<DefectAnalysis />} />
          <Route path="custom-dashboard" element={<CustomDashboard />} />
          <Route path="integrations" element={<IntegrationsPage />} />
          <Route path="components" element={<ComponentManagement />} />
          <Route path="components/:projectId" element={<ComponentManagement />} />
          <Route path="csv-import" element={<CSVImport />} />
          <Route path="versions" element={<VersionManagement />} />
        </Route>
      </Routes>
    </Suspense>
  );
}

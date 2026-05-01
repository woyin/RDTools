import { Routes, Route, Navigate } from 'react-router-dom';
import MainLayout from './layouts/MainLayout';
import Login from './pages/Login';
import Dashboard from './pages/Dashboard';
import Workspace from './pages/Workspace';
import WorkItems from './pages/WorkItems';
import Projects from './pages/Projects';
import ProjectDetail from './pages/ProjectDetail';
import Requirements from './pages/Requirements';
import TestCases from './pages/TestCases';
import Sprints from './pages/Sprints';
import Releases from './pages/Releases';
import Insights from './pages/Insights';
import AIAssistant from './pages/AIAssistant';
import Wiki from './pages/Wiki';
import Repositories from './pages/Repositories';
import TeamManagement from './pages/TeamManagement';

function ProtectedRoute({ children }) {
  const token = localStorage.getItem('token');
  if (!token) return <Navigate to="/login" replace />;
  return children;
}

export default function App() {
  return (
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
        <Route path="projects" element={<Projects />} />
        <Route path="projects/:id" element={<ProjectDetail />} />
        <Route path="requirements" element={<Requirements />} />
        <Route path="test-cases" element={<TestCases />} />
        <Route path="sprints" element={<Sprints />} />
        <Route path="releases" element={<Releases />} />
        <Route path="insights" element={<Insights />} />
        <Route path="wiki" element={<Wiki />} />
        <Route path="repos" element={<Repositories />} />
        <Route path="team" element={<TeamManagement />} />
        <Route path="ai" element={<AIAssistant />} />
      </Route>
    </Routes>
  );
}

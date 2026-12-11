import { Route, Routes } from 'react-router-dom';
import ProtectedRoute from '../components/auth/ProtectedRoute.jsx';
import MainLayout from '../layouts/MainLayout.jsx';
import AIAssistant from '../pages/AIAssistant.jsx';
import Commits from '../pages/Commits.jsx';
import Dashboard from '../pages/Dashboard.jsx';
import DecisionSupport from '../pages/DecisionSupport.jsx';
import ImpactAnalysis from '../pages/ImpactAnalysis.jsx';
import Issues from '../pages/Issues.jsx';
import KnowledgeGraph from '../pages/KnowledgeGraph.jsx';
import Login from '../pages/Login.jsx';
import NotFound from '../pages/NotFound.jsx';
import PullRequests from '../pages/PullRequests.jsx';
import Register from '../pages/Register.jsx';
import Repositories from '../pages/Repositories.jsx';
import RepositoryDetail from '../pages/RepositoryDetail.jsx';

export default function AppRoutes() {
  return (
    <Routes>
      {/* Public authentication routes */}
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />

      {/* Protected application routes */}
      <Route element={<ProtectedRoute />}>
        <Route element={<MainLayout />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/repositories" element={<Repositories />} />
          <Route path="/repositories/:repositoryId" element={<RepositoryDetail />} />
          <Route path="/issues" element={<Issues />} />
          <Route path="/pull-requests" element={<PullRequests />} />
          <Route path="/commits" element={<Commits />} />
          <Route path="/ai-assistant" element={<AIAssistant />} />
          <Route path="/knowledge-graph" element={<KnowledgeGraph />} />
          <Route path="/impact-analysis" element={<ImpactAnalysis />} />
          <Route path="/decision-support" element={<DecisionSupport />} />
        </Route>
      </Route>

      {/* Fallback 404 route */}
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

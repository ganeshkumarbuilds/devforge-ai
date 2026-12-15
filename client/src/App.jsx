import { lazy, Suspense, useEffect } from 'react';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import LandingPage from './pages/LandingPage';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import NotFoundPage from './pages/NotFoundPage';
import ProtectedRoute from './components/layout/ProtectedRoute';
import AppShell from './components/layout/AppShell';

const DashboardPage = lazy(() => import('./pages/DashboardPage'));
const ProjectWorkspace = lazy(() => import('./pages/ProjectWorkspace'));
const AiWorkspace = lazy(() => import('./pages/AiWorkspace'));
const AiToolsPage = lazy(() => import('./pages/AiToolsPage'));
const CodeReviewsPage = lazy(() => import('./pages/CodeReviewsPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const ProfilePage = lazy(() => import('./pages/ProfilePage'));

const pageNames = {
  '/login': 'Sign in', '/register': 'Create account', '/app/dashboard': 'Dashboard',
  '/app/workspace': 'AI workspace', '/app/ai-tools': 'AI tools',
  '/app/reviews': 'Code reviews',
  '/app/settings': 'Settings', '/app/profile': 'Profile',
};

export default function App() {
  const { pathname } = useLocation();
  useEffect(() => {
    const path = pathname.replace(/\/+$/, '');
    const page = pageNames[path] || (path.startsWith('/app/projects/') ? 'Project workspace' : 'Page not found');
    document.title = path ? `${page} | DevForge AI` : 'DevForge AI | Agent Workspace';
  }, [pathname]);

  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route
        path="/app"
        element={
          <ProtectedRoute>
            <Suspense fallback={<div role="status" className="p-6 text-muted">Loading workspace...</div>}>
              <AppShell />
            </Suspense>
          </ProtectedRoute>
        }
      >
        <Route index element={<Navigate to="/app/dashboard" replace />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="workspace" element={<AiWorkspace />} />
        <Route path="ai-tools" element={<AiToolsPage />} />
        <Route path="reviews" element={<CodeReviewsPage />} />
        <Route path="projects/:projectId" element={<ProjectWorkspace />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="profile" element={<ProfilePage />} />
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}

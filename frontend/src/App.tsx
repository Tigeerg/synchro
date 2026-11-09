import { lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { PublicOnly } from './auth/PublicOnly'
import { RequireAuth } from './auth/RequireAuth'
import { WorkspaceLayout } from './components/layout/WorkspaceLayout'
import { LoginPage } from './pages/LoginPage'
import { RegisterPage } from './pages/RegisterPage'
import { WorkspaceProvider } from './workspace/WorkspaceContext'
import { ThemeProvider } from './theme/ThemeProvider'

// Heavy screens are split into their own chunks. The login flow stays eager so
// the first screen never waits for the chat, projects or settings code.
const ChatPage = lazy(() =>
  import('./pages/ChatPage').then((module) => ({ default: module.ChatPage })),
)
const ProjectPage = lazy(() =>
  import('./pages/ProjectPage').then((module) => ({ default: module.ProjectPage })),
)
const ProjectsPage = lazy(() =>
  import('./pages/ProjectsPage').then((module) => ({ default: module.ProjectsPage })),
)
const SettingsPage = lazy(() =>
  import('./pages/SettingsPage').then((module) => ({ default: module.SettingsPage })),
)
const WelcomePage = lazy(() =>
  import('./pages/WelcomePage').then((module) => ({ default: module.WelcomePage })),
)
const AdminAnalyticsPage = lazy(() =>
  import('./pages/AdminAnalyticsPage').then((module) => ({ default: module.AdminAnalyticsPage })),
)
const AdminDiagnosticsPage = lazy(() =>
  import('./pages/AdminDiagnosticsPage').then((module) => ({ default: module.AdminDiagnosticsPage })),
)
const ChangelogPage = lazy(() =>
  import('./pages/ChangelogPage').then((module) => ({ default: module.ChangelogPage })),
)

export function App(): JSX.Element {
  return (
    <ThemeProvider>
      <Routes>
      <Route
        path="/login"
        element={
          <PublicOnly>
            <LoginPage />
          </PublicOnly>
        }
      />
      <Route
        path="/register"
        element={
          <PublicOnly>
            <RegisterPage />
          </PublicOnly>
        }
      />
      <Route element={<RequireAuth />}>
        <Route
          element={
            <WorkspaceProvider>
              <WorkspaceLayout />
            </WorkspaceProvider>
          }
        >
          <Route index element={<WelcomePage />} />
          <Route path="c/:conversationId" element={<ChatPage />} />
          <Route path="projects" element={<ProjectsPage />} />
          <Route path="projects/:projectId" element={<ProjectPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="changelog" element={<ChangelogPage />} />
          <Route path="admin/analytics" element={<AdminAnalyticsPage />} />
          <Route path="admin/diagnostics" element={<AdminDiagnosticsPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </ThemeProvider>
  )
}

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
const AdminPanelPage = lazy(() =>
  import('./pages/AdminPanelPage').then((module) => ({ default: module.AdminPanelPage })),
)
const ChangelogPage = lazy(() =>
  import('./pages/ChangelogPage').then((module) => ({ default: module.ChangelogPage })),
)
const AssistantPage = lazy(() =>
  import('./pages/AssistantPage').then((module) => ({ default: module.AssistantPage })),
)

const PresetCatalogPage = lazy(() =>
  import('./pages/PresetCatalogPage').then((module) => ({ default: module.PresetCatalogPage })),
)
// Dev-only UI experiment scene (no auth, not linked in navigation).
const PlaygroundPage = lazy(() =>
  import('./pages/PlaygroundPage').then((module) => ({ default: module.PlaygroundPage })),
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
          <Route path="assistant" element={<AssistantPage />} />
          <Route path="presets" element={<PresetCatalogPage />} />
          <Route path="tasks" element={<Navigate to="/assistant" replace />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="changelog" element={<ChangelogPage />} />
          <Route path="admin" element={<AdminPanelPage />} />
          <Route path="admin/analytics" element={<Navigate to="/admin?tab=analytics" replace />} />
          <Route path="admin/diagnostics" element={<Navigate to="/admin?tab=server" replace />} />
        </Route>
      </Route>
      <Route path="/_playground" element={<PlaygroundPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </ThemeProvider>
  )
}

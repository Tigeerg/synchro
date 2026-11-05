import { Navigate, Route, Routes } from 'react-router-dom'
import { PublicOnly } from './auth/PublicOnly'
import { RequireAuth } from './auth/RequireAuth'
import { WorkspaceLayout } from './components/layout/WorkspaceLayout'
import { ChatPage } from './pages/ChatPage'
import { LoginPage } from './pages/LoginPage'
import { ProjectPage } from './pages/ProjectPage'
import { ProjectsPage } from './pages/ProjectsPage'
import { RegisterPage } from './pages/RegisterPage'
import { SettingsPage } from './pages/SettingsPage'
import { WelcomePage } from './pages/WelcomePage'
import { WorkspaceProvider } from './workspace/WorkspaceContext'

export function App(): JSX.Element {
  return (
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
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

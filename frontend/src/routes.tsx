import { lazy } from 'react'
import type { RouteObject } from 'react-router'

import { RequireAuth, RequireRole } from './auth/AuthContext'
import { AppLayout } from './layout/AppLayout'
import { HomePage } from './pages/HomePage'
import { LoginPage } from './pages/LoginPage'
import { NotFoundPage } from './pages/NotFoundPage'

// Pages with charts and big tables load on first visit, keeping the first page light.
const ClusterPage = lazy(() => import('./pages/cluster/ClusterPage').then((m) => ({ default: m.ClusterPage })))
const CatalogPage = lazy(() => import('./pages/catalog/CatalogPage').then((m) => ({ default: m.CatalogPage })))
const FamilyPage = lazy(() => import('./pages/catalog/FamilyPage').then((m) => ({ default: m.FamilyPage })))
const ProjectsPage = lazy(() => import('./pages/projects/ProjectsPage').then((m) => ({ default: m.ProjectsPage })))
const ProjectPage = lazy(() => import('./pages/projects/ProjectPage').then((m) => ({ default: m.ProjectPage })))
const ProjectReportPage = lazy(() =>
  import('./pages/projects/ProjectReportPage').then((m) => ({ default: m.ProjectReportPage })),
)
const ActivityPage = lazy(() => import('./pages/activity/ActivityPage').then((m) => ({ default: m.ActivityPage })))
const AuditPage = lazy(() => import('./pages/admin/AuditPage').then((m) => ({ default: m.AuditPage })))
const AdvisorPage = lazy(() => import('./pages/advisor/AdvisorPage').then((m) => ({ default: m.AdvisorPage })))
const ReportsPage = lazy(() => import('./pages/reports/ReportsPage').then((m) => ({ default: m.ReportsPage })))
const NotificationsPage = lazy(() =>
  import('./pages/admin/NotificationsPage').then((m) => ({ default: m.NotificationsPage })),
)
const ClustersPage = lazy(() => import('./pages/admin/ClustersPage').then((m) => ({ default: m.ClustersPage })))
const EnvironmentsPage = lazy(() =>
  import('./pages/admin/EnvironmentsPage').then((m) => ({ default: m.EnvironmentsPage })),
)
const TelemetryPage = lazy(() => import('./pages/admin/TelemetryPage').then((m) => ({ default: m.TelemetryPage })))
const UsersPage = lazy(() => import('./pages/admin/UsersPage').then((m) => ({ default: m.UsersPage })))
const DirectoryPage = lazy(() => import('./pages/admin/DirectoryPage').then((m) => ({ default: m.DirectoryPage })))
const RequestsPage = lazy(() => import('./pages/requests/RequestsPage').then((m) => ({ default: m.RequestsPage })))
const RequestPage = lazy(() => import('./pages/requests/RequestPage').then((m) => ({ default: m.RequestPage })))
const RequestWizard = lazy(() => import('./pages/requests/RequestWizard').then((m) => ({ default: m.RequestWizard })))
const GuidesPage = lazy(() => import('./pages/guides/GuidesPage').then((m) => ({ default: m.GuidesPage })))
const GuidePage = lazy(() => import('./pages/guides/GuidePage').then((m) => ({ default: m.GuidePage })))
const GuideEditor = lazy(() => import('./pages/guides/GuideEditor').then((m) => ({ default: m.GuideEditor })))
const RunbooksPage = lazy(() => import('./pages/runbooks/RunbooksPage').then((m) => ({ default: m.RunbooksPage })))
const RunbookPage = lazy(() => import('./pages/runbooks/RunbookPage').then((m) => ({ default: m.RunbookPage })))
const RunbookFilePage = lazy(() =>
  import('./pages/runbooks/RunbookFilePage').then((m) => ({ default: m.RunbookFilePage })),
)
const TroubleshootingPage = lazy(() =>
  import('./pages/troubleshooting/TroubleshootingPage').then((m) => ({ default: m.TroubleshootingPage })),
)
const TroubleshootingEntryPage = lazy(() =>
  import('./pages/troubleshooting/TroubleshootingEntryPage').then((m) => ({ default: m.TroubleshootingEntryPage })),
)
const HelpPage = lazy(() => import('./pages/help/HelpPage').then((m) => ({ default: m.HelpPage })))
const HelpArticlePage = lazy(() => import('./pages/help/HelpArticlePage').then((m) => ({ default: m.HelpArticlePage })))
const AutomationsPage = lazy(() =>
  import('./pages/automations/AutomationsPage').then((m) => ({ default: m.AutomationsPage })),
)
const AutomationRunPage = lazy(() =>
  import('./pages/automations/AutomationRunPage').then((m) => ({ default: m.AutomationRunPage })),
)
const AutomationEditor = lazy(() =>
  import('./pages/automations/AutomationEditor').then((m) => ({ default: m.AutomationEditor })),
)

export const routes: RouteObject[] = [
  { path: '/login', element: <LoginPage /> },
  {
    path: '/',
    element: (
      <RequireAuth>
        <AppLayout />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <HomePage /> },
      {
        path: 'clusters/:clusterId',
        element: (
          <RequireRole role="viewer">
            <ClusterPage />
          </RequireRole>
        ),
      },
      {
        path: 'catalog',
        element: (
          <RequireRole role="viewer">
            <CatalogPage />
          </RequireRole>
        ),
      },
      // Developers open the index patterns and projects they belong to (the API checks membership).
      { path: 'catalog/families/:familyId', element: <FamilyPage /> },
      {
        path: 'projects',
        element: (
          <RequireRole role="viewer">
            <ProjectsPage />
          </RequireRole>
        ),
      },
      { path: 'projects/:projectId', element: <ProjectPage /> },
      // Everything the project has on Elasticsearch: for its people (the API checks membership).
      { path: 'projects/:projectId/report', element: <ProjectReportPage /> },
      // Everyone sees the requests they may see (the API decides); developers and admins may ask.
      { path: 'requests', element: <RequestsPage /> },
      {
        path: 'requests/new',
        element: (
          <RequireRole role="developer">
            <RequestWizard />
          </RequireRole>
        ),
      },
      { path: 'requests/:requestId', element: <RequestPage /> },
      { path: 'requests/:requestId/edit', element: <RequestWizard /> },
      // ES Manager's own help: every article this person may read (the page checks the audience).
      {
        path: 'troubleshooting',
        element: (
          <RequireRole role="admin">
            <TroubleshootingPage />
          </RequireRole>
        ),
      },
      {
        path: 'troubleshooting/:slug',
        element: (
          <RequireRole role="admin">
            <TroubleshootingEntryPage />
          </RequireRole>
        ),
      },
      { path: 'help', element: <HelpPage /> },
      { path: 'help/:slug', element: <HelpArticlePage /> },
      // Everyone reads the guides; runbooks (the DBA team's) only show for admins (the API decides).
      { path: 'guides', element: <GuidesPage /> },
      {
        path: 'guides/new',
        element: (
          <RequireRole role="admin">
            <GuideEditor />
          </RequireRole>
        ),
      },
      { path: 'guides/:slug', element: <GuidePage /> },
      {
        path: 'guides/:slug/edit',
        element: (
          <RequireRole role="admin">
            <GuideEditor />
          </RequireRole>
        ),
      },
      // The DBA team's runbooks and scripts, from their git repository.
      {
        path: 'runbooks',
        element: (
          <RequireRole role="admin">
            <RunbooksPage />
          </RequireRole>
        ),
      },
      {
        path: 'runbooks/files/:fileId',
        element: (
          <RequireRole role="admin">
            <RunbookFilePage />
          </RequireRole>
        ),
      },
      {
        path: 'runbooks/:slug',
        element: (
          <RequireRole role="admin">
            <RunbookPage />
          </RequireRole>
        ),
      },
      {
        path: 'activity',
        element: (
          <RequireRole role="viewer">
            <ActivityPage />
          </RequireRole>
        ),
      },
      {
        path: 'advisor',
        element: (
          <RequireRole role="viewer">
            <AdvisorPage />
          </RequireRole>
        ),
      },
      {
        path: 'reports',
        element: (
          <RequireRole role="viewer">
            <ReportsPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/clusters',
        element: (
          <RequireRole role="admin">
            <ClustersPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/environments',
        element: (
          <RequireRole role="admin">
            <EnvironmentsPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/telemetry',
        element: (
          <RequireRole role="admin">
            <TelemetryPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/audit',
        element: (
          <RequireRole role="admin">
            <AuditPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/notifications',
        element: (
          <RequireRole role="admin">
            <NotificationsPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/directory',
        element: (
          <RequireRole role="admin">
            <DirectoryPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/automations',
        element: (
          <RequireRole role="admin">
            <AutomationsPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/automations/new',
        element: (
          <RequireRole role="admin">
            <AutomationEditor />
          </RequireRole>
        ),
      },
      {
        path: 'admin/automations/:slug',
        element: (
          <RequireRole role="admin">
            <AutomationRunPage />
          </RequireRole>
        ),
      },
      {
        path: 'admin/automations/:slug/edit',
        element: (
          <RequireRole role="admin">
            <AutomationEditor />
          </RequireRole>
        ),
      },
      {
        path: 'admin/users',
        element: (
          <RequireRole role="admin">
            <UsersPage />
          </RequireRole>
        ),
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

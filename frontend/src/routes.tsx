import type { RouteObject } from 'react-router'

import { RequireAuth, RequireRole } from './auth/AuthContext'
import { AppLayout } from './layout/AppLayout'
import { UsersPage } from './pages/admin/UsersPage'
import { FleetPage } from './pages/FleetPage'
import { LoginPage } from './pages/LoginPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { PlaceholderPage } from './pages/PlaceholderPage'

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
      { index: true, element: <FleetPage /> },
      {
        path: 'catalog',
        element: (
          <PlaceholderPage
            title="Data catalog"
            milestone="M1"
            description="Every index and data stream across all clusters, grouped into index patterns and tagged by index mode (standard, logsdb, time_series, lookup) and data type. Mapping explorer, history and field search follow in M3."
          />
        ),
      },
      {
        path: 'projects',
        element: (
          <PlaceholderPage
            title="Projects"
            milestone="M4"
            description="Each customer team with its contacts, owned index patterns, credentials, usage trends and declared-versus-actual size and retention."
          />
        ),
      },
      {
        path: 'requests',
        element: (
          <PlaceholderPage
            title="Requests"
            milestone="M5"
            description="The onboarding wizard for new teams, sizing and best-practice recommendations, DBA review, and generated provisioning plans."
          />
        ),
      },
      {
        path: 'activity',
        element: (
          <PlaceholderPage
            title="Activity"
            milestone="M1"
            description="A timeline of every change in every cluster. Who did it (from the security audit logs) is added in M6."
          />
        ),
      },
      {
        path: 'advisor',
        element: (
          <PlaceholderPage
            title="Advisor"
            milestone="M7"
            description="Continuous best-practice checks (sharding, lifecycle, mappings, resilience, security) with ready-to-run fixes."
          />
        ),
      },
      {
        path: 'reports',
        element: (
          <PlaceholderPage
            title="Reports"
            milestone="M7"
            description="Capacity forecasts, growth, per-project showback and request turnaround, exportable to CSV."
          />
        ),
      },
      {
        path: 'admin/clusters',
        element: (
          <RequireRole role="admin">
            <PlaceholderPage
              title="Clusters"
              milestone="M1"
              description="Register clusters per environment, upload their CA certificate, and test the connection and privileges."
            />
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

import {
  ApartmentOutlined,
  AuditOutlined,
  BarChartOutlined,
  BulbOutlined,
  ClusterOutlined,
  DashboardOutlined,
  DatabaseFilled,
  DatabaseOutlined,
  EnvironmentOutlined,
  FormOutlined,
  HistoryOutlined,
  LogoutOutlined,
  NotificationOutlined,
  SettingOutlined,
  TeamOutlined,
  UserOutlined,
} from '@ant-design/icons'
import { Avatar, Badge, Dropdown, Layout, Menu, Space, Spin, Tag, Typography, type MenuProps } from 'antd'
import { Suspense, useEffect, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router'

import { useAuth } from '../auth/AuthContext'
import { useRequestCounts } from '../pages/requests/counts'
import { bannerBorder, EnvironmentTag, usePortal } from '../portal'

const { Header, Sider, Content } = Layout

type MenuItem = Required<MenuProps>['items'][number]

/** "Requests", with how many wait for this user: to review (admins), or sent back for changes (requesters). */
function requestsLabel(waiting: number) {
  return waiting > 0 ? (
    <Space size={6}>
      Requests
      <Badge count={waiting} size="small" title={`${waiting} waiting for you`} />
    </Space>
  ) : (
    'Requests'
  )
}

function menuItems(isAdmin: boolean, seesEverything: boolean, waiting: number): MenuItem[] {
  if (!seesEverything) {
    // Developers: their own projects and requests.
    return [
      { key: '/', icon: <TeamOutlined />, label: 'My projects' },
      { key: '/requests', icon: <FormOutlined />, label: requestsLabel(waiting) },
    ]
  }
  const items: MenuItem[] = [
    { key: '/', icon: <DashboardOutlined />, label: 'Fleet' },
    { key: '/catalog', icon: <DatabaseOutlined />, label: 'Data catalog' },
    { key: '/projects', icon: <TeamOutlined />, label: 'Projects' },
    { key: '/requests', icon: <FormOutlined />, label: requestsLabel(waiting) },
    { key: '/activity', icon: <HistoryOutlined />, label: 'Activity' },
    { key: '/advisor', icon: <BulbOutlined />, label: 'Advisor' },
    { key: '/reports', icon: <BarChartOutlined />, label: 'Reports' },
  ]
  if (isAdmin) {
    items.push({
      key: 'admin',
      icon: <SettingOutlined />,
      label: 'Admin',
      children: [
        { key: '/admin/clusters', icon: <ClusterOutlined />, label: 'Clusters' },
        { key: '/admin/environments', icon: <EnvironmentOutlined />, label: 'Environments' },
        { key: '/admin/telemetry', icon: <DatabaseFilled />, label: 'Telemetry store' },
        { key: '/admin/audit', icon: <AuditOutlined />, label: 'Audit logs' },
        { key: '/admin/notifications', icon: <NotificationOutlined />, label: 'Notifications' },
        { key: '/admin/users', icon: <UserOutlined />, label: 'Users' },
        { key: '/admin/directory', icon: <ApartmentOutlined />, label: 'Directory (AD)' },
      ],
    })
  }
  return items
}

/** The longest menu key that prefixes the current path ("/" only matches exactly). */
function selectedKey(pathname: string): string {
  const keys = ['/catalog', '/projects', '/requests', '/activity', '/advisor', '/reports', '/admin/clusters',
    '/admin/environments', '/admin/telemetry', '/admin/audit', '/admin/notifications', '/admin/users',
    '/admin/directory']
  return keys.find((key) => pathname === key || pathname.startsWith(`${key}/`)) ?? '/'
}

export function AppLayout() {
  const { user, logout, hasRole } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [collapsed, setCollapsed] = useState(false)
  const isAdmin = hasRole('admin')
  const portal = usePortal().data
  const counts = useRequestCounts().data
  const waiting = (isAdmin ? (counts?.to_review ?? 0) : 0) + (counts?.waiting_on_me ?? 0)

  useEffect(() => {
    document.title = portal?.name ? `ES Manager · ${portal.name}` : 'ES Manager'
  }, [portal?.name])

  const userMenu: MenuProps['items'] = [
    { key: 'roles', label: <Space size={4}>{user?.roles.map((role) => <Tag key={role}>{role}</Tag>)}</Space>, disabled: true },
    { type: 'divider' },
    { key: 'logout', icon: <LogoutOutlined />, label: 'Sign out', onClick: () => void logout() },
  ]

  return (
    // The color bar across the top says which environment this portal manages, on every page.
    <Layout style={{ minHeight: '100vh', borderTop: bannerBorder(portal) }}>
      <Sider collapsible collapsed={collapsed} onCollapse={setCollapsed} breakpoint="lg" width={220} theme="light">
        <div style={{ height: 56, display: 'flex', alignItems: 'center', gap: 10, padding: '0 20px' }}>
          <img src="/favicon.svg" alt="" width={28} height={28} />
          {!collapsed && <Typography.Text strong>ES Manager</Typography.Text>}
        </div>
        <Menu
          mode="inline"
          items={menuItems(isAdmin, hasRole('viewer'), waiting)}
          selectedKeys={[selectedKey(location.pathname)]}
          defaultOpenKeys={location.pathname.startsWith('/admin') ? ['admin'] : []}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <Layout>
        <Header style={{ display: 'flex', alignItems: 'center', gap: 16, padding: '0 24px', background: 'transparent' }}>
          <div style={{ flex: 1, lineHeight: 'normal' }}>
            <EnvironmentTag portal={portal} />
          </div>
          <Dropdown menu={{ items: userMenu }} trigger={['click']}>
            <Space style={{ cursor: 'pointer' }}>
              <Avatar size="small" icon={<UserOutlined />} />
              <Typography.Text style={{ whiteSpace: 'nowrap' }}>{user?.display_name || user?.username}</Typography.Text>
            </Space>
          </Dropdown>
        </Header>
        <Content style={{ padding: '0 24px 24px' }}>
          <Suspense fallback={<Spin style={{ display: 'block', marginTop: 64 }} />}>
            <Outlet />
          </Suspense>
        </Content>
      </Layout>
    </Layout>
  )
}

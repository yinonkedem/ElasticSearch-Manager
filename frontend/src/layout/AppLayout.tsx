import {
  ApartmentOutlined,
  AuditOutlined,
  BarChartOutlined,
  BookOutlined,
  BulbOutlined,
  ClusterOutlined,
  CodeOutlined,
  DashboardOutlined,
  DatabaseFilled,
  DatabaseOutlined,
  EnvironmentOutlined,
  FormOutlined,
  HistoryOutlined,
  LogoutOutlined,
  MedicineBoxOutlined,
  NotificationOutlined,
  QuestionCircleOutlined,
  SettingOutlined,
  TeamOutlined,
  ThunderboltOutlined,
  UserOutlined,
} from '@ant-design/icons'
import { Avatar, Badge, Button, Dropdown, Layout, Menu, Space, Spin, Tag, Typography, type MenuProps } from 'antd'
import { Suspense, useEffect, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router'

import { useAuth } from '../auth/AuthContext'
import { helpFor } from '../help/pages'
import { TourHost, tourFor, withTour } from '../help/tours'
import { useRequestCounts } from '../pages/requests/counts'
import { bannerBorder, EnvironmentTag, OtherPortals, usePortal } from '../portal'
import { t } from '../i18n'
import { roleLabel, usePreferenceMenu } from '../i18n/Switches'

const { Header, Sider, Content } = Layout

type MenuItem = Required<MenuProps>['items'][number]

/** "Requests", with how many wait for this user: to review (admins), or sent back for changes (requesters). */
function requestsLabel(waiting: number) {
  return (
    <span data-tour="nav-requests">
      {waiting > 0 ? (
        <Space size={6}>
          {t('Requests')}
          <Badge count={waiting} size="small" title={t('{waiting} waiting for you', { waiting })} />
        </Space>
      ) : (
        t('Requests')
      )}
    </span>
  )
}

const guidesLabel = () => <span data-tour="nav-guides">{t('Guides')}</span>

function menuItems(isAdmin: boolean, seesEverything: boolean, waiting: number): MenuItem[] {
  if (!seesEverything) {
    // Developers: their own projects and requests.
    return [
      { key: '/', icon: <TeamOutlined />, label: t('My projects') },
      { key: '/requests', icon: <FormOutlined />, label: requestsLabel(waiting) },
      { key: '/guides', icon: <BookOutlined />, label: guidesLabel() },
      { key: '/help', icon: <QuestionCircleOutlined />, label: t('Help') },
    ]
  }
  const items: MenuItem[] = [
    { key: '/', icon: <DashboardOutlined />, label: t('Fleet') },
    { key: '/catalog', icon: <DatabaseOutlined />, label: t('Data catalog') },
    { key: '/projects', icon: <TeamOutlined />, label: t('Projects') },
    { key: '/requests', icon: <FormOutlined />, label: requestsLabel(waiting) },
    { key: '/activity', icon: <HistoryOutlined />, label: t('Activity') },
    { key: '/advisor', icon: <BulbOutlined />, label: t('Advisor') },
    { key: '/reports', icon: <BarChartOutlined />, label: t('Reports') },
    { key: '/guides', icon: <BookOutlined />, label: guidesLabel() },
  ]
  if (isAdmin) {
    items.push({ key: '/runbooks', icon: <CodeOutlined />, label: t('Runbooks') })
    items.push({ key: '/troubleshooting', icon: <MedicineBoxOutlined />, label: t('Troubleshooting') })
    items.push({
      key: 'admin',
      icon: <SettingOutlined />,
      label: t('Admin'),
      children: [
        { key: '/admin/clusters', icon: <ClusterOutlined />, label: t('Clusters') },
        { key: '/admin/environments', icon: <EnvironmentOutlined />, label: t('Environments') },
        { key: '/admin/telemetry', icon: <DatabaseFilled />, label: t('Telemetry store') },
        { key: '/admin/automations', icon: <ThunderboltOutlined />, label: t('Automations') },
        { key: '/admin/audit', icon: <AuditOutlined />, label: t('Audit logs') },
        { key: '/admin/notifications', icon: <NotificationOutlined />, label: t('Notifications') },
        { key: '/admin/users', icon: <UserOutlined />, label: t('Users') },
        { key: '/admin/directory', icon: <ApartmentOutlined />, label: t('Directory (AD)') },
      ],
    })
  }
  items.push({ key: '/help', icon: <QuestionCircleOutlined />, label: t('Help') })
  return items
}

/** The longest menu key that prefixes the current path ("/" only matches exactly). */
function selectedKey(pathname: string): string {
  const keys = ['/catalog', '/projects', '/requests', '/activity', '/advisor', '/reports', '/guides', '/runbooks', '/troubleshooting', '/help', '/admin/clusters',
    '/admin/environments', '/admin/telemetry', '/admin/automations', '/admin/audit', '/admin/notifications',
    '/admin/users', '/admin/directory']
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

  const preferences = usePreferenceMenu()
  const pageTour = tourFor(location.pathname, location.search)
  const helpMenu: MenuProps['items'] = [
    ...(pageTour ? [{ key: 'tour', label: t('Show me around this page') }] : []),
    { key: 'page', label: t('Help for this page') },
    { key: 'all', label: t('All help') },
  ]
  const openHelp = (key: string) => {
    if (key === 'tour' && pageTour) void navigate(withTour(location.pathname, location.search, pageTour.id))
    else if (key === 'page') void navigate(`/help/${helpFor(location.pathname, isAdmin, hasRole('viewer'))}`)
    else void navigate('/help')
  }
  const userMenu: MenuProps['items'] = [
    { key: 'roles', label: <Space size={4}>{user?.roles.map((role) => <Tag key={role}>{roleLabel(role)}</Tag>)}</Space>, disabled: true },
    { type: 'divider' },
    ...(preferences.items ?? []),
    { type: 'divider' },
    { key: 'logout', icon: <LogoutOutlined />, label: t('Sign out'), onClick: () => void logout() },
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
          data-tour="menu"
          mode="inline"
          items={menuItems(isAdmin, hasRole('viewer'), waiting)}
          selectedKeys={[selectedKey(location.pathname)]}
          defaultOpenKeys={location.pathname.startsWith('/admin') ? ['admin'] : []}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <Layout>
        <Header style={{ display: 'flex', alignItems: 'center', gap: 16, padding: '0 24px', background: 'transparent' }}>
          <div style={{ flex: 1, minWidth: 0, display: 'flex', alignItems: 'center', gap: 16, lineHeight: 'normal' }}>
            <EnvironmentTag portal={portal} />
            <OtherPortals />
          </div>
          <Dropdown menu={{ items: helpMenu, onClick: ({ key }) => openHelp(key) }} trigger={['click']}>
            <Button type="text" shape="circle" icon={<QuestionCircleOutlined />} aria-label={t('Help')} data-tour="help" />
          </Dropdown>
          <Dropdown
            menu={{ items: userMenu, selectable: true, selectedKeys: preferences.selected, onClick: ({ key }) => preferences.onClick(key) }}
            trigger={['click']}
          >
            <Space style={{ cursor: 'pointer' }} data-tour="user-menu">
              <Avatar size="small" icon={<UserOutlined />} />
              <Typography.Text style={{ whiteSpace: 'nowrap' }}>{user?.display_name || user?.username}</Typography.Text>
            </Space>
          </Dropdown>
        </Header>
        <Content style={{ padding: '0 24px 24px' }}>
          <div data-tour="page">
            <Suspense fallback={<Spin style={{ display: 'block', marginTop: 64 }} />}>
              <Outlet />
            </Suspense>
          </div>
          <TourHost />
        </Content>
      </Layout>
    </Layout>
  )
}

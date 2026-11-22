/**
 * Tours: short walks through a page that point at its real buttons and fields, one at a time. A tour starts
 * from a link with ?tour=<id> (help articles have them), or from the help button in the header ("Show me around
 * this page"). Elements a tour points at carry data-tour="..."; steps whose element is not on the page (an
 * empty list, a field that only some requests have) are left out.
 */
import { Tour, type TourProps } from 'antd'
import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { useAuth } from '../auth/AuthContext'
import { msg, t } from '../i18n'

interface TourStep {
  target?: string // a CSS selector; no target: the step shows in the middle of the page
  title: string
  description: string
  for?: 'team' | 'viewer' // only for teams (developers), or only for those who see every cluster
}

export interface TourDef {
  id: string
  matches: (pathname: string, params: URLSearchParams) => boolean
  steps: TourStep[]
}

const wizardStep = (step: number) => (pathname: string, params: URLSearchParams) =>
  /^\/requests\/(new|\d+\/edit)$/.test(pathname) && (Number(params.get('step') ?? 0) || 0) === step

export const TOURS: TourDef[] = [
  {
    id: 'welcome',
    matches: (pathname) => pathname === '/',
    steps: [
      {
        target: '[data-tour="menu"]',
        title: msg('The menu'),
        description: msg('Everything is here: your projects, your requests, the guides and this help. The DBA team also sees the whole fleet.'),
      },
      {
        target: '[data-tour="nav-requests"]',
        title: msg('Requests'),
        description: msg('Ask for Elasticsearch here: describe your data, and the DBA team sets it up for you. Your requests and their answers stay here.'),
      },
      {
        target: '[data-tour="nav-guides"]',
        title: msg('Guides'),
        description: msg('How to do things with Elasticsearch here, written by the DBA team: for example how to send data with Logstash.'),
      },
      {
        target: '[data-tour="help"]',
        title: msg('Help'),
        description: msg('Help for the page you are on, every article, and tours like this one.'),
      },
      {
        target: '[data-tour="user-menu"]',
        title: msg('Your menu'),
        description: msg('Hebrew or English, a light or dark theme, and signing out.'),
      },
      {
        target: '[data-tour="page"]',
        title: msg('Your projects'),
        description: msg('Each project of your team, with its index patterns, size and activity. Open one to see its fields, growth, keys and people.'),
        for: 'team',
      },
      {
        target: '[data-tour="page"]',
        title: msg('The fleet'),
        description: msg('Every cluster of this environment: health, version, license, disk and heap, shards. Open a cluster for everything about it.'),
        for: 'viewer',
      },
    ],
  },
  {
    id: 'request',
    matches: wizardStep(0),
    steps: [
      {
        target: '[data-tour="request-steps"]',
        title: msg('Four steps'),
        description: msg('Your project and its people, your data, who reads it, then a review before you send. Each Next saves a draft, so you can stop and come back later.'),
      },
      {
        target: '[data-tour="request-title"]',
        title: msg('What you need'),
        description: msg('A few words, for example "Search for the orders service".'),
      },
      {
        target: '[data-tour="request-slug"]',
        title: msg("The project's short name"),
        description: msg('Lowercase letters, digits and dashes. It becomes part of your index, role and key names, so choose it with care.'),
      },
      {
        target: '[data-tour="request-groups"]',
        title: msg('Your AD groups'),
        description: msg('Members of these groups join your project in ES Manager when they sign in, and can follow it.'),
      },
      {
        target: '[data-tour="request-contacts"]',
        title: msg('Contacts'),
        description: msg('Who the DBA team asks about this project: the team lead, a technical contact, who is on call.'),
      },
      {
        target: '[data-tour="request-next"]',
        title: msg('Next'),
        description: msg('Saves the draft and goes on to your data. On every step, the help button (?) can show that step.'),
      },
    ],
  },
  {
    id: 'request-data',
    matches: wizardStep(1),
    steps: [
      {
        target: '[data-tour="dataset"]',
        title: msg('A dataset'),
        description: msg('One kind of document, for example order events or customers. Each gets its own data stream or index.'),
      },
      {
        target: '[data-tour="dataset-sample"]',
        title: msg('An example document'),
        description: msg('Paste one real-looking document (without real personal data), then press Fill in the fields from the example: ES Manager reads the fields and suggests their types.'),
      },
      {
        target: '[data-tour="dataset-fields"]',
        title: msg('The fields'),
        description: msg("Check each field's type and what it is used for: searched as text, filtered, sorted, or only shown. This keeps searches fast and the disk small."),
      },
      {
        target: '[data-tour="dataset-volume"]',
        title: msg('How much'),
        description: msg('Documents per day (or in total), the busiest second, and how many days to keep them. The DBA team plans the disk from this.'),
      },
      {
        target: '[data-tour="dataset-ingest"]',
        title: msg('How you write'),
        description: msg('Your application, Logstash, Beats, Kafka or Fluent Bit. The guides for that way of writing show next to it.'),
      },
      {
        target: '[data-tour="dataset-add"]',
        title: msg('More datasets'),
        description: msg('Add one for each kind of document. Then Next: who reads the data.'),
      },
    ],
  },
  {
    id: 'request-access',
    matches: wizardStep(2),
    steps: [
      {
        target: '[data-tour="access-keys"]',
        title: msg('API keys'),
        description: msg('A key for the application that writes, and one for an application that reads. The DBA team hands them over safely once everything is set up.'),
      },
      {
        target: '[data-tour="access-people"]',
        title: msg('People who read'),
        description: msg('Your team reads the data in Kibana with their own AD accounts; other AD groups can get read access only.'),
      },
      {
        target: '[data-tour="access-notes"]',
        title: msg('Anything else'),
        description: msg('What the DBA team should know: a deadline, special searches, questions.'),
      },
    ],
  },
  {
    id: 'request-review',
    matches: wizardStep(3),
    steps: [
      {
        target: '[data-tour="review-setup"]',
        title: msg('What would be set up'),
        description: msg('The names your applications will use, and the recommended setup. The DBA team may still change it.'),
      },
      {
        target: '[data-tour="review-missing"]',
        title: msg('Anything missing?'),
        description: msg('What the DBA team still needs before you can send it.'),
      },
      {
        target: '[data-tour="review-send"]',
        title: msg('Send for review'),
        description: msg('The DBA team reviews it and answers in the conversation on the request. You can follow it under Requests.'),
      },
    ],
  },
  {
    id: 'my-request',
    matches: (pathname) => /^\/requests\/\d+$/.test(pathname),
    steps: [
      {
        target: '[data-tour="request-status"]',
        title: msg('Where it stands'),
        description: msg('Draft, waiting for review, in review, changes requested, approved, being set up, set up.'),
      },
      {
        target: '[data-tour="request-actions"]',
        title: msg('What you can do'),
        description: msg('Edit it and send it again when the DBA team asks for changes, or cancel it.'),
      },
      {
        target: '[data-tour="request-tabs"] .ant-tabs-nav',
        title: msg('Request, guide and conversation'),
        description: msg('What you asked for; once it is set up, the Guide tab: where to write and how to search; and the conversation with the DBA team.'),
      },
    ],
  },
  {
    id: 'my-project',
    matches: (pathname) => /^\/projects\/\d+$/.test(pathname),
    steps: [
      {
        target: '[data-tour="project-header"]',
        title: msg('Your project'),
        description: msg('Its team, how critical it is, what it is for, its contacts and AD groups.'),
      },
      {
        target: '[data-tour="project-actions"]',
        title: msg('Report, change, retire'),
        description: msg('The report lists everything the project has on Elasticsearch. Ask for a change (more fields, longer retention, new keys), or retire the project when it is no longer needed: its data stays.'),
      },
      {
        target: '[data-tour="project-tabs"] .ant-tabs-nav',
        title: msg('Everything about it'),
        description: msg('Its index patterns (open one for its fields and history), growth, credentials (API keys and roles, with their expiry), people and activity.'),
      },
    ],
  },
  {
    id: 'guides',
    matches: (pathname) => pathname === '/guides',
    steps: [
      {
        target: '[data-tour="guides-search"]',
        title: msg('Find a guide'),
        description: msg('Search the titles and the text, or choose a category.'),
      },
      {
        target: '[data-tour="guides-list"]',
        title: msg('The guides'),
        description: msg('Step-by-step guides from the DBA team. Inside a guide, tick the checklist as you go: the ticks stay in your browser.'),
      },
    ],
  },
]

export function findTour(id: string | null): TourDef | undefined {
  return id ? TOURS.find((tour) => tour.id === id) : undefined
}

/** The tour of the page at this address, if it has one. */
export function tourFor(pathname: string, search: string): TourDef | undefined {
  const params = new URLSearchParams(search)
  return TOURS.find((tour) => tour.matches(pathname, params))
}

/** The current address with ?tour=<id>: opening it starts the tour. */
export function withTour(pathname: string, search: string, id: string): string {
  const params = new URLSearchParams(search)
  params.set('tour', id)
  return `${pathname}?${params.toString()}`
}

/** Runs the tour named in the address (?tour=...) once the page shows the elements it points at. */
export function TourHost() {
  const location = useLocation()
  const navigate = useNavigate()
  const { hasRole } = useAuth()
  const seesEverything = hasRole('viewer')
  const params = new URLSearchParams(location.search)
  const tour = findTour(params.get('tour'))
  const runs = !!tour && tour.matches(location.pathname, params)
  const [steps, setSteps] = useState<TourProps['steps'] | null>(null)

  useEffect(() => {
    setSteps(null)
    if (!tour || !runs) return
    const wanted = tour.steps.filter((step) => !step.for || (step.for === 'viewer') === seesEverything)
    let tries = 0
    let timer = 0
    const look = () => {
      const shown = wanted.filter((step) => !step.target || document.querySelector(step.target))
      // Pages load their data first: wait a little for every element, then show what is there.
      if (shown.length < wanted.length && tries++ < 40) {
        timer = window.setTimeout(look, 75)
        return
      }
      setSteps(
        shown.map((step) => ({
          title: t(step.title),
          description: t(step.description),
          target: step.target ? () => document.querySelector<HTMLElement>(step.target ?? '') as HTMLElement : null,
        })),
      )
    }
    look()
    return () => window.clearTimeout(timer)
  }, [tour, runs, seesEverything, location.pathname])

  const close = () => {
    const next = new URLSearchParams(location.search)
    next.delete('tour')
    const search = next.toString()
    void navigate({ pathname: location.pathname, search: search ? `?${search}` : '' }, { replace: true })
  }
  if (!runs || !steps?.length) return null
  return <Tour open steps={steps} onClose={close} onFinish={close} />
}

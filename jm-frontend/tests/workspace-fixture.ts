import { expect, type Page } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'

export const receipt = '00000000-0000-4000-8000-000000000001'
const names = ['Claims intake', 'Payment review', 'Appeals', 'Renewals', 'Escalations']
export async function workspace(
  page: Page,
  opts: {
    plan?: 'free' | 'starter' | 'pro' | 'business'
    count?: number
    noChains?: boolean
    noCohorts?: boolean
    fail?: string
    emptyFeedback?: boolean
    restricted?: boolean
    emptyLedger?: boolean
    summaries?: Record<string, { verified: number; accuracy: number | null; total_decisions?: number }>
  } = {}
) {
  const calls: string[] = [],
    writes: { path: string; body: Record<string, unknown> }[] = []
  const spaces = names
    .slice(0, opts.count ?? 2)
    .map((name, i) => ({
      id: 's' + (i + 1),
      created_at: '2026-08-01T00:00:00Z',
      config: {
        name,
        categories: ['Standard', 'Priority'],
        actions: ['Approve', 'Review'],
        factors: ['Confidence', 'Exposure'],
        effective_from: '2026-08-01',
      },
    }))
  const ready = {
    space_name: names[0],
    verified_count: 96,
    accuracy: 0.875,
    recommended_minimum: 50,
    transfer_ready: true,
    categories: [{ name: 'Standard', gate_status: 'OPEN' }],
  }
  const at = '2026-12-20T10:00:00Z'
  const correction = {
    event_id: 'f1',
    receipt_id: receipt,
    feedback_type: 'explicit_correction',
    preferred_action: 'Review',
    rejected_action: 'Approve',
    applied: true,
    created_at: at,
    score_before: 0.34,
    score_after: 0.38,
  }
  let feedback = opts.emptyFeedback ? [] : [correction]
  const ledger = Array.from({ length: 27 }, (_, i) => ({
    event_id: 'e' + i,
    at: new Date(Date.parse(at) - i * 3600000).toISOString(),
    kind: 'score',
    reference_id: 'case-' + (101 - i),
    factors: [0.7, 0.4],
    data: {
      receipt_id: i === 0 ? receipt : receipt.slice(0, -3) + String(i + 1).padStart(3, '0'),
      category: i % 2 ? 'Priority' : 'Standard',
      tier: i % 2 ? 'SHADOW' : 'ACT',
      action: 'Approve',
      ranked: [{ action: 'Approve', distance: 0.24, probability: 0.81 }],
    },
  }))
  await page.route('**/jm/v1/**', async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname.split('/v1/')[1],
      id = path.split('/')[1],
      sub = path.split('/').slice(2).join('/')
    calls.push(path)
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data })
    if (opts.fail === path) {
      opts.fail = undefined
      return json({ detail: 'Unavailable' }, 503)
    }
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON()
      writes.push({ path, body })
      if (sub === 'feedback') {
        feedback = [
          { ...correction, event_id: 'new', preferred_action: body.correct_action },
          ...feedback,
        ]
        return json({ applied: true })
      }
      if (sub === 'transfer/apply') return json({ applied: true })
    }
    if (path === 'spaces') return json({ items: spaces, next_cursor: null })
    if (path === 'usage')
      return json({ plan: opts.plan ?? 'pro', tenant_id: 'operations', scored: 2840, quota: 10000 })
    if (path === 'dashboard/recent-decisions')
      return json({
        items: ledger.map((e) => ({ ...e.data, reference_id: e.reference_id, timestamp: e.at })),
      })
    switch (sub) {
      case 'dashboard':
        return json({
          total_decisions: id === 's1' ? 128 : 83,
          verified: 96,
          accuracy: 0.875,
          trend_7d: 0.04,
          ...opts.summaries?.[id],
        })
      case 'gate':
        return json({
          categories: [
            {
              category: 'Standard',
              status: 'OPEN',
              verified: 90,
              q: 0.9,
              alpha: 0.85,
              signal: 0.81,
              theta: 0.6,
            },
            {
              category: 'Priority',
              status: 'CLOSED',
              verified: 6,
              q: 0.5,
              alpha: 0.85,
              signal: 0.25,
              theta: 1,
            },
          ],
        })
      case 'dashboard/timeline':
        return json({
          items: Array.from({ length: 10 }, (_, i) => ({
            timestamp: new Date(Date.parse(at) - (9 - i) * 86400000).toISOString(),
            category: 'Standard',
            signal: 0.3 + i * 0.05,
            theta_min: 1 - i * 0.05,
            running_accuracy: 0.7 + i * 0.019,
          })),
        })
      case 'jev':
        return json({
          scored: 128,
          paired: 48,
          coverage: 48 / 128,
          cold_accuracy: 0.75,
          learned_accuracy: 0.65,
          delta: -0.1,
        })
      case 'accuracy-history':
        return json({
          total_verified: 96,
          points: [
            { verified_count: 1, verified_at: '2026-12-01T08:00:00Z', cumulative_confirmed: 1,
              cumulative_accuracy: 1, rolling_n: 1, rolling_confirmed: 1, rolling_accuracy: 1 },
            { verified_count: 96, verified_at: at, cumulative_confirmed: 84,
              cumulative_accuracy: 0.875, rolling_n: 50, rolling_confirmed: 40, rolling_accuracy: 0.8 },
          ],
        })
      case 'chain':
        return json({
          chains:
            id === 's1' && spaces.length > 1 && !opts.noChains
              ? [
                  {
                    chain_id: 'chain1',
                    source_space_id: 's1',
                    target_space_id: 's2',
                    target_name: names[1],
                    propagation_count: 17,
                    last_propagated_at: at,
                    factor_mapping: { confidence: 'Exposure' },
                  },
                ]
              : [],
        })
      case 'chain/history':
        return json({
          events: [{ chain_id: 'chain1', receipt_id: receipt, propagated_at: at, status: 'propagated' }],
        })
      case 'cohorts/alerts':
        return opts.noCohorts
          ? json({}, 404)
          : json({
              alerts:
                id === 's1'
                  ? [
                      {
                        agent_id: 'agent-west',
                        alert_type: 'accuracy_drop',
                        delta: -0.12,
                        detected_at: at,
                      },
                    ]
                  : [],
            })
      case 'cohorts':
        return json({ cohorts: [{ group_key: 'shared' }, { group_key: id }] })
      case 'ledger': {
        if (opts.restricted) return json({}, 403)
        const activity = url.searchParams.get('limit') === '20',
          next = url.searchParams.has('cursor')
        return json({
          items: opts.emptyLedger ? [] : ledger.slice(next ? 20 : 0, next ? 27 : 20),
          next_cursor: activity || next || opts.emptyLedger ? null : 'second',
        })
      }
      case 'feedback/stats':
        return json({
          explicit_count: feedback.length,
          implicit_count: 10,
          implicit_accepted: 8,
          preference_updates_applied: feedback.length,
        })
      case 'feedback/history':
        return json({ items: feedback })
      case 'transfer/readiness':
        return json(ready)
      case 'transfer/history':
        return json({ transfers: [], items: [] })
      case 'transfer/preview':
        return json({
          donor: ready,
          target: { space_name: names[1], current_verified_count: 5, current_decision_count: 8 },
          compatible: true,
          reasons: [],
          warnings: [],
          will_transfer: { centroid_count: 4 },
        })
      default:
        return json({ detail: 'Not found' }, 404)
    }
  })
  return { calls, writes }
}
export const visit = (page: Page, path = './', hash = '') =>
  page.goto(path + '?key=pw-workspace' + hash, { waitUntil: 'domcontentloaded' })
export async function capture(
  page: Page,
  kind: 'dashboard' | 'space-detail',
  width: number,
  mode: 'light' | 'dark'
) {
  await page.setViewportSize({ width, height: width === 375 ? 812 : 900 })
  await page.emulateMedia({ colorScheme: mode })
  await workspace(page)
  await visit(page, kind === 'dashboard' ? './' : 'spaces/s1')
  if (kind === 'space-detail')
    await expect(page.getByRole('img', { name: 'Signal and threshold over time' })).toBeVisible()
  if (kind === 'dashboard') {
    await expect(page.getByText('17 propagated')).toBeVisible()
    await expect(page.getByText('3 agents')).toBeVisible()
    await expect(page.locator('.activity li')).toHaveCount(10)
  }
  await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
  if (width === 768) await expect(page.locator('.sidebar .subnav')).toBeHidden()
  const dir = resolve('artifacts', kind)
  await mkdir(dir, { recursive: true })
  await page.screenshot({
    path: resolve(dir, width + '-' + mode + '.png'),
    fullPage: true,
    animations: 'disabled',
  })
}

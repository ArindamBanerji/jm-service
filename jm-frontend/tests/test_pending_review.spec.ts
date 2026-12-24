import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

test('pending count opens the matching expert queue; zero stays plain text', async ({page}) => {
  await workspace(page)
  await visit(page)
  const [first, second] = [page.locator('.space-card').nth(0), page.locator('.space-card').nth(1)]
  await expect(first.getByText('Standard conservation')).toBeVisible()
  await expect(second.getByText('Pending review: 0')).toBeVisible()
  await expect(second.getByRole('link', {name: /Pending review/})).toHaveCount(0)
  await expect(page.getByRole('link', {name: 'View alerts for Claims intake'})).toHaveAttribute('href', /spaces\/s1#cohorts$/)
  await first.getByRole('link', {name: 'Pending review: 32'}).click()
  await expect(page).toHaveURL(/spaces\/s1\/expert$/)
})

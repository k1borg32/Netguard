import { randomInt } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'
import { signIn } from './helpers'
import { importFlows } from './stack'

/** The number on one of the Overview's cards, e.g. "Flows". */
async function card(page: Page, label: string): Promise<number> {
  const text = await page.locator('section.stat', { has: page.getByRole('heading', { name: label, exact: true }) })
    .locator('.stat-value')
    .textContent()
  return Number(text?.replace(/,/g, ''))
}

// ST-05 (F12, UC-06): the live statistics and the trend charts update while traffic comes in, without a reload.
test('the overview updates its numbers and charts while new flows arrive', async ({ page }) => {
  test.setTimeout(120_000)
  await signIn(page)
  await expect(page.getByRole('heading', { name: 'Overview', level: 1 })).toBeVisible()
  await expect.poll(() => card(page, 'Flows')).toBeGreaterThan(0)

  // Charts are drawn, and described in words for screen readers
  await expect(page.locator('.recharts-bar-rectangle').first()).toBeVisible()
  await expect(page.getByText(/flows in the range; the busiest interval was/)).toBeAttached()
  await expect(page.locator('.type-bars')).toContainText('Port Scan')

  // New traffic arrives while the page stays open: the Flows card grows on one of the next 5 s refreshes
  const before = await card(page, 'Flows')
  const updated = await page.getByText(/^Updated /).textContent()
  importFlows(`10.88.${randomInt(1, 250)}.${randomInt(1, 250)}`, 120)
  await expect.poll(() => card(page, 'Flows'), { timeout: 30_000 }).toBeGreaterThanOrEqual(before + 120)
  await expect(page.getByText(/^Updated /)).not.toHaveText(updated ?? '')
})

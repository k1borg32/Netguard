import { expect, test } from '@playwright/test'
import { attacker, signIn } from './helpers'

// ST-02 (F09, F12): an alert from an imported attack is shown with all its evidence and can be acknowledged.
test('the port scan alert shows its evidence and can be acknowledged', async ({ page }) => {
  await signIn(page)
  await page.goto(`/alerts?src=${attacker()}&type=port_scan`)
  const row = page.getByRole('row').filter({ hasText: attacker() }).first()
  // MEDIUM or HIGH: the 300 ports can fall into one 10 s window or be split over two (test plan, hard cases)
  await expect(row).toContainText(/MEDIUM|HIGH/)
  await row.getByRole('link', { name: 'Port Scan' }).click()

  // Title, summary and explanation
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(`Port Scan from ${attacker()}`)
  await expect(page).toHaveTitle('Alert details · NetGuard')
  const summary = page.locator('section', { has: page.getByRole('heading', { name: 'Summary' }) })
  await expect(summary).toContainText(`Source${attacker()}`)
  await expect(summary).toContainText('Destination10.0.0.5')
  await expect(summary).toContainText('Methodrule')
  await expect(summary).toContainText(/Time window10 s/)
  await expect(page.locator('.explanation')).toContainText(/contacted \d+ distinct destination ports/)

  // Feature values: the scan counted at least the rule's threshold (100 ports)
  const ports = page.getByRole('row').filter({ hasText: 'unique_dst_ports' })
  const value = Number((await ports.getByRole('cell').nth(1).textContent())?.replace(/,/g, ''))
  expect(value).toBeGreaterThanOrEqual(100)

  // Contributing flows are the attacker's flows to the target
  const flows = page.locator('section', { has: page.getByRole('heading', { name: 'Contributing flows' }) })
  await expect(flows.getByRole('row').nth(1)).toContainText(attacker())
  await expect(flows.getByRole('row').nth(1)).toContainText('10.0.0.5')

  // Acknowledge (skipped on a CI retry, where the first attempt may already have done it)
  const acknowledge = page.getByRole('button', { name: 'Acknowledge' })
  if (await acknowledge.isVisible()) await acknowledge.click()
  await expect(page.getByText('ACKNOWLEDGED')).toBeVisible()
  await expect(summary).not.toContainText('Acknowledged at-')

  // ...and it no longer counts as a new alert
  await page.goto(`/alerts?src=${attacker()}&type=port_scan&status=NEW`)
  await expect(page.getByText('No alerts match these filters.')).toBeVisible()
})

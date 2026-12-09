import { expect, test } from '@playwright/test'
import { attacker, signIn } from './helpers'

// ST-04 (F13, UC-04, UC-05): the filters on History and Flows return the right rows.
test('history filters by source, type and severity, and explains a wrong filter', async ({ page }) => {
  await signIn(page)
  await page.goto(`/history?src=${attacker()}`)

  const rows = page.locator('tbody tr')
  await expect(rows.first()).toBeVisible()
  // Assertions that retry until the table shows the new answer (no row with another value left)
  await expect(rows.locator('td:nth-child(5)').filter({ hasNotText: attacker() })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Port Scan' }).first()).toBeVisible()

  // Type and severity filters go into the URL and narrow the rows
  await page.getByLabel('Type').selectOption('port_scan')
  await expect(page).toHaveURL(/type=port_scan/)
  await expect(rows.locator('td:nth-child(3)').filter({ hasNotText: 'Port Scan' })).toHaveCount(0)
  const severity = (await rows.first().locator('td:nth-child(2)').textContent()) ?? ''
  await page.getByLabel('Severity').selectOption(severity)
  await expect(page).toHaveURL(new RegExp(`severity=${severity}`))
  await expect(rows.locator('td:nth-child(2)').filter({ hasNotText: severity })).toHaveCount(0)
  await page.getByLabel('Type').selectOption('brute_force')
  await expect(page.getByText('No detections match these filters.')).toBeVisible()

  // A wrong IP address gets a message instead of an empty list
  await page.getByRole('button', { name: 'Reset' }).click()
  // The field is created again when its URL value changes, so wait for the empty one before typing
  await expect(page.getByLabel('Source IP')).toHaveValue('')
  await page.getByLabel('Source IP').fill('not-an-ip')
  await page.getByLabel('Source IP').press('Enter')
  await expect(page.getByText(/Check the filters/)).toBeVisible()

  // A detection opens from the list with its evidence
  await page.goto(`/history?src=${attacker()}&type=port_scan`)
  await page.getByRole('link', { name: 'Port Scan' }).first().click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(`Port Scan from ${attacker()}`)
  await expect(page.getByRole('heading', { name: 'Contributing flows' })).toBeVisible()
})

test('flows filter by source and destination port and open their details', async ({ page }) => {
  await signIn(page)
  await page.goto(`/flows?src=${attacker()}`)
  // global-setup imported exactly 300 flows from this address
  await expect(page.locator('.pager')).toContainText('300 flows')

  await page.getByLabel('Destination port').fill('1005')
  await page.getByLabel('Destination port').press('Enter')
  await expect(page).toHaveURL(/dport=1005/)
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(page.locator('tbody tr')).toContainText('10.0.0.5:1005')

  await page.locator('tbody tr td a').first().click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(`${attacker()}:40005 to 10.0.0.5:1005`)
  await expect(page.locator('.kv')).toContainText('ProtocolTCP')
  await expect(page.locator('.kv')).not.toContainText('port_scan') // the ground-truth label is never shown
})

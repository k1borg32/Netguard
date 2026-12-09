import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { signIn } from './helpers'
import { runInApi } from './stack'

const API = process.env.E2E_API_URL ?? 'http://localhost:8000'

// Would set window.__xss if any of it were rendered as HTML instead of text.
const IMG = '<img src=x onerror="window.__xss=1">'
const SCRIPT = '<script>window.__xss=2</script>'

// A detection with HTML in its explanation and in its feature names and values, stored the way the persister does.
const INSERT_DETECTION = `
import json, os
import psycopg
from app.infrastructure.config import database_dsn

with psycopg.connect(database_dsn(), autocommit=True) as db:
    db.execute(
        "INSERT INTO detections (detection_id, created_at, type, method, severity, confidence, src_ip, dst_ip, "
        "window_size_s, explanation, features) VALUES (%s, now(), 'port_scan', 'rule', 'HIGH', 0.9, "
        "'10.66.0.1', '10.0.0.5', 10, %s, %s)",
        (os.environ["E2E_ID"], os.environ["E2E_IMG"], json.dumps({os.environ["E2E_IMG"]: os.environ["E2E_SCRIPT"]})),
    )
`

// SEC-08 (NFR06): HTML that ends up in the stored data is shown as text; no script from it runs.
test('HTML in a detection and in a detection configuration is shown as text, never run', async ({ page, request }) => {
  const id = randomUUID()
  runInApi(INSERT_DETECTION, { E2E_ID: id, E2E_IMG: IMG, E2E_SCRIPT: SCRIPT })

  await signIn(page)
  await page.goto(`/history/${id}`)
  await expect(page.locator('.explanation')).toHaveText(IMG)
  const features = page.locator('section', { has: page.getByRole('heading', { name: 'Feature values' }) })
  await expect(features).toContainText(IMG)
  await expect(features).toContainText(SCRIPT)
  await expect(page.locator('main img, main script')).toHaveCount(0)

  // An admin can store HTML in a configuration through the API; the Settings screen shows it as text too.
  const login = await request.post(`${API}/api/v1/auth/login`, {
    data: { username: process.env.E2E_USER, password: process.env.E2E_PASSWORD },
  })
  const { access_token: token } = await login.json()
  const created = await request.post(`${API}/api/v1/detection-configurations`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { detection_type: 'port_scan', method: 'rule', parameters: { [IMG]: SCRIPT } },
  })
  expect(created.status()).toBe(201)
  const { configuration_id: configId } = await created.json()

  await page.goto(`/settings?config=${configId}`)
  await expect(page.getByRole('textbox', { name: IMG })).toHaveValue(SCRIPT)
  await expect(page.locator('tbody')).toContainText(IMG)
  await expect(page.locator('main img, main script')).toHaveCount(0)

  expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined()
})

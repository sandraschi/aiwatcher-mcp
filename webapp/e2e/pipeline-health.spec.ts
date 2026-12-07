import { test, expect, type Page } from '@playwright/test';
import { attachConsoleGuard, waitForAppReady } from './fixtures';

// The pipeline card lives on /status since 23c021a (moved off the Dashboard).
// It renders one of four branches; data-state says which. "loading" is transient,
// "offline" means the liveness endpoint is unreachable (a real failure here).
async function expectSettledPipelineCard(page: Page) {
  await page.goto('/status');
  await waitForAppReady(page);
  const card = page.getByTestId('pipeline-health-card');
  await expect(card).toBeVisible({ timeout: 20_000 });
  await expect(card).toHaveAttribute('data-state', /^(ok|degraded)$/, { timeout: 20_000 });
}

test.describe('Pipeline health card', () => {
  test('status page shows open-weight pipeline status', async ({ page }) => {
    const consoleErrors: string[] = [];
    attachConsoleGuard(page, consoleErrors);

    await expectSettledPipelineCard(page);

    const healthy = page.getByText(/open-weight pipeline ok/i);
    const degraded = page.getByText(/pipeline degraded/i);
    await expect(healthy.or(degraded)).toBeVisible({ timeout: 15_000 });

    expect(consoleErrors).toEqual([]);
  });

  test('pipeline liveness API returns structured health', async ({ request }) => {
    const resp = await request.get('/api/pipeline/liveness?stale_hours=48');
    expect(resp.ok()).toBeTruthy();
    const data = await resp.json();
    expect(data.success).toBe(true);
    expect(typeof data.healthy).toBe('boolean');
    expect(Array.isArray(data.alerts)).toBe(true);
    expect(data.checked_at).toBeTruthy();
  });

  test('poll feeds completes and pipeline card still reports', async ({ page }) => {
    await page.goto('/');
    await waitForAppReady(page);

    const pollBtn = page.getByRole('button', { name: 'Poll Feeds' });
    await pollBtn.click();
    await expect(pollBtn).toBeEnabled({ timeout: 90_000 });
    await expect(page.getByText(/poll complete|new items ingested/i)).toBeVisible({
      timeout: 90_000,
    });

    await expectSettledPipelineCard(page);
  });
});

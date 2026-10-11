import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
async function choose(page: Page, label: string, option: string) {
  await page.getByRole('combobox', { name: label, exact: true }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
}
async function findEvent(page: Page, message: string) {
  const previous = page.getByRole('button', { name: 'Previous events page' });
  const next = page.getByRole('button', { name: 'Next events page' });
  await expect(next).toBeVisible();
  while (!(await previous.isDisabled())) await previous.click();
  while (!(await page.getByText(message, { exact: true }).count()) && !(await next.isDisabled()))
    await next.click();
  await expect(page.getByText(message, { exact: true })).toBeVisible();
}

test('persistent history, device drill-down, export and mobile layout', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Network overview' })).toBeVisible();
  await expect(page.getByTestId('history-chart')).toBeVisible();
  await expect(page.getByText('Demo · synthetic data')).toBeVisible();
  await page.screenshot({
    path: `test-results/overview-${test.info().project.name}.png`,
    fullPage: true,
  });
  const stored = await page.request.get('/api/summary?start=0');
  expect(stored.status()).toBe(200);
  expect((await stored.json()).samples).toBeGreaterThan(1440);
  await page
    .getByRole('navigation')
    .getByRole('button', { name: /Devices/ })
    .click();
  await page.getByRole('textbox', { name: 'Search devices' }).fill('Studio');
  await expect(page.locator('.device-name').filter({ hasText: 'Studio laptop' })).toHaveCount(1);
  await page.locator('.device-name').filter({ hasText: 'Studio laptop' }).click();
  await expect(page.getByRole('heading', { name: 'Device rate history' })).toBeVisible();
  await expect(page.getByTestId('history-chart')).toBeVisible();
  await choose(page, 'Device history metric', 'Wi-Fi signal');
  expect(
    await page.evaluate(() => ({
      width: innerWidth,
      scroll: document.documentElement.scrollWidth,
      sheet: document.querySelector('.device-sheet')?.getBoundingClientRect().toJSON(),
    })),
  ).toMatchObject({
    width: test.info().project.name === 'mobile' ? 390 : 1440,
    scroll: test.info().project.name === 'mobile' ? 390 : 1440,
  });
  await page.screenshot({
    path: `test-results/device-${test.info().project.name}.png`,
    fullPage: true,
  });
  await expect(page.getByRole('heading', { name: 'Device signal history' })).toBeVisible();
  await expect(page.getByTestId('history-chart')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Live view', exact: true }).click();
  await expect(page.getByText(/Background collection continues/)).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Export CSV' }).click();
  expect((await download).suggestedFilename()).toBe('cudy-monitor.csv');
  await page.getByRole('navigation').getByRole('button', { name: 'Events', exact: true }).click();
  await page.getByRole('button', { name: '7 days', exact: true }).click();
  await findEvent(page, 'Router reads unavailable');
  await findEvent(page, 'Router reads recovered');
  await page.reload();
  await page.getByRole('button', { name: '7 days', exact: true }).click();
  await findEvent(page, 'Router reads recovered');
  await page.getByRole('navigation').getByRole('button', { name: 'History', exact: true }).click();
  await expect(page.getByText('Stored samples', { exact: true })).toBeVisible();
  await choose(page, 'History metric', 'Memory used');
  await expect(page.getByRole('heading', { name: 'Memory history' })).toBeVisible();
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: 'Close Router connection' }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors).toEqual([]);
  await page.screenshot({
    path: `test-results/monitor-${test.info().project.name}.png`,
    fullPage: true,
  });
});

test('API failure retains saved data and shows stale state', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('history-chart')).toBeVisible();
  await page.route('**/api/status', (route) =>
    route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: '{"detail":"Collector unavailable"}',
    }),
  );
  await expect(page.getByText('Collector unavailable', { exact: true })).toBeVisible({
    timeout: 12000,
  });
  await expect(page.getByTestId('history-chart')).toBeVisible();
});

test('event timeline follows the selected palette', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('navigation').getByRole('button', { name: 'Events', exact: true }).click();
  const event = page.locator('.event-summary').first();
  await expect(event).toBeVisible();
  for (const theme of ['Graphite', 'Midnight', 'Ember', 'Light']) {
    await choose(page, 'Color theme', theme);
    await page.mouse.move(0, 0);
    await expect(event).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
    await expect(event).toHaveCSS('border-width', '0px');
    await expect(event).toHaveCSS(
      'color',
      await event.evaluate((el) => getComputedStyle(el.closest('.panel')!).color),
    );
    await event.hover();
    await expect(event).toHaveCSS(
      'background-color',
      await page
        .locator('.event-icon')
        .first()
        .evaluate((el) => getComputedStyle(el).backgroundColor),
    );
    await page.keyboard.press('Tab');
    await event.focus();
    await expect(event).toHaveCSS('outline-style', 'solid');
    await page.screenshot({
      path: `test-results/events-${theme.toLowerCase()}-${test.info().project.name}.png`,
      fullPage: true,
    });
  }
  await event.click();
  await expect(page.getByRole('dialog', { name: 'Event details' })).toBeVisible();
});

test('themes, contextual controls and connection form', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  expect(
    await page
      .locator('.panel')
      .first()
      .evaluate((el) => getComputedStyle(el).backgroundColor),
  ).toBe('rgb(27, 27, 30)');
  await choose(page, 'Color theme', 'Light');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await choose(page, 'Color theme', 'Graphite');
  await page.getByRole('navigation').getByRole('button', { name: 'Network', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Ethernet links' })).toBeVisible();
  await expect(page.getByText('Cudy Studio', { exact: true })).toBeVisible();
  await expect(page.getByText('WireGuard', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({
    path: `test-results/network-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page.getByRole('navigation').getByRole('button', { name: 'Devices', exact: false }).click();
  await page.getByRole('button', { name: 'Rename Studio laptop', exact: true }).click();
  const device = page.getByRole('dialog');
  await expect(device.getByRole('tab', { name: 'Manage' })).toHaveAttribute(
    'aria-selected',
    'true',
  );
  await device.getByRole('textbox', { name: 'New name' }).fill('Demo renamed laptop');
  await device.getByRole('button', { name: 'Review operation', exact: true }).click();
  const review = page.getByRole('dialog', { name: 'Review: Rename client' });
  await expect(review.getByRole('button', { name: 'Apply demo operation' })).toBeDisabled();
  await review.getByRole('checkbox', { name: 'Apply to this demo session' }).check();
  await review.getByRole('button', { name: 'Apply demo operation' }).click();
  await expect(page.getByText('Demo operation applied. No router was contacted.')).toBeVisible();
  await page.screenshot({
    path: `test-results/controls-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page.keyboard.press('Escape');
  await page.getByRole('navigation').getByRole('button', { name: 'Network', exact: true }).click();
  await page
    .getByRole('button', { name: /^Configure / })
    .first()
    .click();
  await page.getByRole('textbox', { name: 'New SSID' }).fill('Demo Wi-Fi change');
  await page.getByRole('button', { name: 'Review operation', exact: true }).click();
  await page.getByRole('checkbox', { name: 'Apply to this demo session' }).check();
  await page.getByRole('button', { name: 'Apply demo operation' }).click();
  await expect(page.getByText('Demo operation applied. No router was contacted.')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.keyboard.press('Escape');
  await expect(page.getByText('Demo Wi-Fi change', { exact: true })).toBeVisible({
    timeout: 15000,
  });
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  await expect(page.getByRole('textbox', { name: 'Router URL' })).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Authentication' })).toHaveText(
    'Router password',
  );
  await expect(page.getByText('Session token', { exact: true })).not.toBeVisible();
  await expect(page.getByLabel(/Login salt/)).not.toBeVisible();
  await page.getByRole('textbox', { name: 'Router URL' }).fill('http://192.0.2.1');
  await page.getByLabel('Router password', { exact: true }).fill('synthetic-demo-password');
  await page.getByRole('button', { name: 'Simulate connection' }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
});

test('linked navigation, keyboard dialogs, palettes and reduced motion', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('history-chart')).toBeVisible();
  await page.getByRole('button', { name: 'Appearance', exact: true }).click();
  for (const [label, key] of [
    ['Graphite', 'dark'],
    ['Midnight', 'midnight'],
    ['Ember', 'ember'],
    ['Light', 'light'],
  ] as const) {
    await page.getByRole('button', { name: new RegExp(label) }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', key);
    const contrast = await page.evaluate(() => {
      const el = document.querySelector('.panel')!;
      const style = getComputedStyle(el);
      const luminance = (v: string) => {
        const channels = v
          .match(/[\d.]+/g)!
          .slice(0, 3)
          .map(Number)
          .map((n) => {
            n /= 255;
            return n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4;
          });
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
      };
      const a = luminance(style.color);
      const b = luminance(style.backgroundColor);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    });
    expect(contrast).toBeGreaterThan(4.5);
    await page.screenshot({
      path: `test-results/theme-${key}-${test.info().project.name}.png`,
      fullPage: true,
    });
  }
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Appearance', exact: true })).toBeFocused();
  await choose(page, 'Color theme', 'Graphite');
  await page.locator('.device-name').first().click();
  await expect(page.getByRole('dialog')).toBeVisible();
  expect(page.url()).toContain('device=');
  await page.getByRole('tab', { name: 'Overview', exact: true }).focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('tab', { name: 'History', exact: true })).toBeFocused();
  await expect(page.getByRole('tab', { name: 'History', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  );
  await page.goBack();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await page.goForward();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'View collection status' }).click();
  await page.getByRole('button', { name: 'View events', exact: true }).click();
  await page.getByRole('navigation').getByRole('button', { name: 'History', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'History', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'History', exact: true })).toBeVisible();
  await page.emulateMedia({ reducedMotion: 'reduce' });
  expect(
    await page.locator('.page-content').evaluate((el) => getComputedStyle(el).animationName),
  ).toBe('none');
});

test('monitoring settings, sidebar consistency and password-first authentication', async ({
  page,
}) => {
  await page.goto('/');
  await expect(page.getByTestId('history-chart')).toBeVisible();
  await expect(page.locator('.storage-card')).toHaveCount(0);
  const buttons = await page.locator('.sidebar-link').evaluateAll((elements) =>
    elements.map((el) => {
      const style = getComputedStyle(el);
      return [
        el.getBoundingClientRect().width,
        el.getBoundingClientRect().height,
        style.fontSize,
        style.padding,
        style.lineHeight,
      ];
    }),
  );
  expect(buttons.length).toBe(9);
  for (const button of buttons) expect(button).toEqual(buttons[0]);
  expect(
    await page
      .locator('.panel-heading p')
      .first()
      .evaluate((el) => parseFloat(getComputedStyle(el).fontSize)),
  ).toBeGreaterThanOrEqual(14);
  await expect(page.locator('.sidebar-footer')).toHaveAttribute(
    'href',
    'https://github.com/Eleiber/cudypy',
  );
  await page.getByRole('button', { name: 'Monitoring settings', exact: true }).click();
  await expect(page.getByRole('combobox', { name: 'History retention' })).toHaveText('Unlimited');
  await choose(page, 'History retention', 'Limit by age');
  await page.getByLabel('Retain history (days)').fill('700');
  await choose(page, 'History retention', 'Unlimited');
  await page.getByLabel('Collection interval (seconds)').fill('6');
  await page.getByRole('button', { name: 'Save monitoring settings' }).click();
  await page.reload();
  await page.getByRole('button', { name: 'Monitoring settings', exact: true }).click();
  await expect(page.getByRole('combobox', { name: 'History retention' })).toHaveText('Unlimited');
  await expect(page.getByLabel('Collection interval (seconds)')).toHaveValue('6');
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  await expect(page.getByLabel('Router password', { exact: true })).toBeVisible();
  await page.getByText('Advanced authentication', { exact: true }).click();
  await expect(page.getByLabel(/Login salt/)).toBeVisible();
  await choose(page, 'Authentication', 'Session token');
  await expect(page.getByLabel('Session token', { exact: true })).toBeVisible();
  await expect(page.getByLabel('Router password', { exact: true })).not.toBeVisible();
  await page.keyboard.press('Escape');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('live rates update independently of historical queries', async ({ page }) => {
  let speed = 1024;
  await page.route('**/api/status', async (route) => {
    const response = await route.fetch();
    const status = await response.json();
    status.snapshot.metrics.down = speed;
    status.snapshot.collected_at.devices = Date.now() / 1000;
    status.snapshot.devices[0].down = speed;
    await route.fulfill({ json: status });
  });
  await page.goto('/');
  const metric = page.locator('.metric').filter({ hasText: 'Client download' });
  await expect(metric.locator('.metric-value')).toHaveText('0.008192 Mbps');
  speed = 8192;
  await expect(metric.locator('.metric-value')).toHaveText('0.06554 Mbps', { timeout: 3000 });
  await page
    .getByRole('navigation')
    .getByRole('button', { name: /Devices/ })
    .click();
  await expect(page.locator('tbody tr').filter({ hasText: '192.0.2.10' })).toContainText(
    '0.06554 Mbps',
    { timeout: 3000 },
  );
});

test('custom dates can reach history beyond the preset ranges', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('history-chart')).toBeVisible();
  await page.getByRole('button', { name: 'Custom date range', exact: true }).click();
  await page.getByLabel('Start date and time').fill('2020-01-01T00:00');
  const response = page.waitForResponse(
    (response) =>
      response.url().includes('/api/history?') &&
      Number(new URL(response.url()).searchParams.get('start')) < 1609459200 &&
      response.status() === 200,
  );
  await page.getByRole('button', { name: 'Apply date range' }).click();
  const result = await (await response).json();
  expect(result.end - result.start).toBeGreaterThan(366 * 86400);
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await expect(page.getByRole('button', { name: 'Resume live view' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('connection form accepts bare router addresses and preserves HTTPS', async ({ page }) => {
  await page.goto('/');
  for (const [address, origin] of [
    ['192.0.2.1', 'http://192.0.2.1'],
    ['router.local:8080', 'http://router.local:8080'],
    ['https://router.local', 'https://router.local'],
  ]) {
    await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
    const field = page.getByRole('textbox', { name: 'Router URL' });
    await field.fill(address);
    await page.getByLabel('Router password', { exact: true }).fill('synthetic-demo-password');
    await expect(field).toHaveValue(origin);
    const request = page.waitForRequest(
      (request) => request.url().endsWith('/api/config') && request.method() === 'POST',
    );
    await page.getByRole('button', { name: 'Simulate connection' }).click();
    expect((await request).postDataJSON().url).toBe(origin);
    await expect(page.getByRole('dialog')).not.toBeVisible();
  }
});

test('rejected password stays in the connection dialog and can be corrected', async ({ page }) => {
  let attempts = 0;
  let release = () => {};
  const pendingLogin = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route('**/api/config', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({
        json: {
          url: 'http://192.0.2.1',
          has_credentials: false,
          auth_method: 'password',
          demo: false,
        },
      });
    } else if (++attempts === 1) {
      await pendingLogin;
      await route.fulfill({
        status: 401,
        json: {
          detail: 'Password login rejected. Check the router password and try again.',
        },
      });
    } else {
      await route.fulfill({ json: { status: 'connecting' } });
    }
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  const password = page.getByLabel('Router password', { exact: true });
  await password.fill('synthetic-wrong-password');
  await page.getByRole('button', { name: 'Save connection' }).click();
  await expect(page.getByRole('button', { name: 'Connecting…' })).toBeDisabled();
  await expect(page.getByRole('dialog')).toBeVisible();
  release();
  await expect(page.getByRole('alert')).toHaveText(
    'Password login rejected. Check the router password and try again.',
  );
  await expect(password).toBeFocused();
  await expect(password).toHaveAttribute('aria-invalid', 'true');
  await password.fill('synthetic-corrected-password');
  await page.getByRole('button', { name: 'Save connection' }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  expect(attempts).toBe(2);
});

test('browser session can be remembered and forgotten without saving the password', async ({
  page,
}) => {
  let config = {
    url: 'http://192.0.2.1',
    has_credentials: false,
    auth_method: 'password',
    demo: false,
    remember_connection: false,
    saved_connection: false,
  };
  let connections = 0;
  const cookieValue = Buffer.from(
    JSON.stringify({
      version: 1,
      url: config.url,
      token: 'synthetic-browser-token',
      auth_method: 'password',
      remember: true,
    }),
  ).toString('base64url');
  await page.route('**/api/config', async (route) => {
    if (route.request().method() === 'GET') await route.fulfill({ json: config });
    else {
      connections++;
      expect(route.request().postDataJSON().remember_connection).toBe(true);
      config = {
        ...config,
        has_credentials: true,
        remember_connection: true,
        saved_connection: true,
      };
      await route.fulfill({
        json: { status: 'connecting' },
        headers: {
          'Set-Cookie': `cudy_monitor_connection_8000=${cookieValue}; Path=/api; HttpOnly; SameSite=Strict; Max-Age=2592000`,
        },
      });
    }
  });
  await page.route('**/api/config/credentials', async (route) => {
    expect(route.request().method()).toBe('DELETE');
    config = { ...config, remember_connection: false, saved_connection: false };
    await route.fulfill({
      json: { status: 'forgotten' },
      headers: {
        'Set-Cookie':
          'cudy_monitor_connection_8000=; Path=/api; HttpOnly; SameSite=Strict; Max-Age=0',
      },
    });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  const remember = page.getByRole('checkbox', { name: 'Remember in this browser' });
  await expect(remember).not.toBeChecked();
  await page.getByLabel('Router password', { exact: true }).fill('synthetic-remembered-password');
  await remember.check();
  await page.getByRole('button', { name: 'Save connection' }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  const cookie = (await page.context().cookies()).find(
    (item) => item.name === 'cudy_monitor_connection_8000',
  )!;
  expect(cookie.httpOnly).toBe(true);
  expect(cookie.sameSite).toBe('Strict');
  expect(cookie.expires).toBeGreaterThan(Date.now() / 1000);
  expect(Buffer.from(cookie.value, 'base64url').toString()).not.toContain(
    'synthetic-remembered-password',
  );
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  await expect(remember).toBeChecked();
  await expect(page.getByLabel('Router password', { exact: true })).toHaveValue('');
  await page.getByRole('button', { name: 'Forget browser session' }).click();
  await expect(remember).not.toBeChecked();
  await expect(page.getByRole('button', { name: 'Forget browser session' })).not.toBeVisible();
  await expect(
    page.getByText('Saved browser session removed. Monitoring remains active.'),
  ).toBeVisible();
  expect(connections).toBe(1);
  expect(
    (await page.context().cookies()).some((item) => item.name === 'cudy_monitor_connection_8000'),
  ).toBe(false);
  expect(
    await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage })),
  ).not.toContain('synthetic-remembered-password');
  await page.screenshot({
    path: `test-results/browser-session-${test.info().project.name}.png`,
    fullPage: true,
  });
});

test('unchecking remember uses a browser session cookie', async ({ page }) => {
  let remembered = true;
  const value = (remember: boolean) =>
    Buffer.from(
      JSON.stringify({
        version: 1,
        url: 'http://192.0.2.1',
        token: 'synthetic-browser-token',
        auth_method: 'password',
        remember,
      }),
    ).toString('base64url');
  await page.context().addCookies([
    {
      name: 'cudy_monitor_connection_8000',
      value: value(true),
      domain: '127.0.0.1',
      path: '/api',
      httpOnly: true,
      sameSite: 'Strict',
      expires: Date.now() / 1000 + 2592000,
    },
  ]);
  await page.route('**/api/config', async (route) => {
    if (route.request().method() === 'GET')
      await route.fulfill({
        json: {
          url: 'http://192.0.2.1',
          has_credentials: true,
          auth_method: 'password',
          demo: false,
          remember_connection: remembered,
          saved_connection: true,
        },
      });
    else {
      expect(route.request().postDataJSON().remember_connection).toBe(false);
      remembered = false;
      await route.fulfill({
        json: { status: 'connecting' },
        headers: {
          'Set-Cookie': `cudy_monitor_connection_8000=${value(false)}; Path=/api; HttpOnly; SameSite=Strict`,
        },
      });
    }
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  await page.getByRole('checkbox', { name: 'Remember in this browser' }).uncheck();
  await page.getByRole('button', { name: 'Save connection' }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  const cookie = (await page.context().cookies()).find(
    (item) => item.name === 'cudy_monitor_connection_8000',
  )!;
  expect(cookie.expires).toBe(-1);
  expect(cookie.httpOnly).toBe(true);
});
test('monitor connection failures are not reported as password errors', async ({ page }) => {
  await page.route('**/api/config', async (route) => {
    if (route.request().method() === 'POST') await route.abort('failed');
    else
      await route.fulfill({
        json: {
          url: 'http://192.0.2.1',
          has_credentials: false,
          auth_method: 'password',
          demo: false,
        },
      });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Connection settings', exact: true }).last().click();
  await page.getByLabel('Router password', { exact: true }).fill('synthetic-password');
  await page.getByRole('button', { name: 'Save connection' }).click();
  await expect(page.getByRole('alert')).toHaveText(
    'Monitor server unavailable. Check that it is running and try again.',
  );
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByLabel('Router password', { exact: true })).toHaveAttribute(
    'aria-invalid',
    'false',
  );
});

test('authentication status shows a single actionable error', async ({ page }) => {
  const message = 'Password login rejected. Check the router password and try again.';
  await page.route('**/api/status', async (route) => {
    const response = await route.fetch();
    const status = await response.json();
    status.state = 'auth_required';
    status.snapshot.connection_error = message;
    status.snapshot.errors = { devices: message, system: message, wan: message };
    await route.fulfill({ json: status });
  });
  await page.goto('/');
  await expect(page.locator('.notice strong')).toHaveText(message);
  await expect(page.locator('.notice')).not.toContainText('devices:');
  await expect(page.locator('.notice')).toContainText('Saved history remains available');
});

test('overview devices paginate and search in place', async ({ page }) => {
  const saved = await (await page.request.get('/api/devices')).json();
  const devices = Array.from({ length: 32 }, (_, index) => ({
    ...saved.devices[0],
    name: `Client ${String(index + 1).padStart(2, '0')}`,
    mac: `02:00:00:01:00:${(index + 1).toString(16).padStart(2, '0')}`,
    ip: `192.0.2.${100 + index}`,
  }));
  await page.route('**/api/devices?*', (route) => route.fulfill({ json: { devices } }));
  await page.goto('/');
  await expect(page.locator('tbody tr')).toHaveCount(10);
  await expect(page.getByRole('button', { name: 'All devices', exact: true })).toHaveCount(0);
  const found = new Set<string>();
  for (let index = 0; index < 4; index++) {
    for (const name of await page.locator('.device-name strong').allTextContents()) found.add(name);
    if (index < 3) await page.getByRole('button', { name: 'Next devices page' }).click();
  }
  expect(found.size).toBe(32);
  await expect(page.getByRole('button', { name: 'Next devices page' })).toBeDisabled();
  await expect(page.getByRole('heading', { name: 'Network overview' })).toBeVisible();
  await page.getByRole('textbox', { name: 'Search devices' }).fill('Client 32');
  await expect(page.locator('tbody tr')).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Previous devices page' })).toBeDisabled();
  await page.getByRole('textbox', { name: 'Search devices' }).fill('');
  await choose(page, 'Devices per page', '25');
  await expect(page.locator('tbody tr')).toHaveCount(25);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({
    path: `test-results/paged-devices-${test.info().project.name}.png`,
    fullPage: true,
  });
});

test('traffic units convert consistently and persist across reloads', async ({ page }) => {
  const speed = 111 * 1024 * 1024;
  await page.route('**/api/status', async (route) => {
    const status = await (await route.fetch()).json();
    status.snapshot.metrics.down = speed;
    status.snapshot.devices[0].down = speed;
    status.snapshot.collected_at.devices = Date.now() / 1000;
    await route.fulfill({ json: status });
  });
  await page.route('**/api/summary?*', async (route) => {
    const summary = await (await route.fetch()).json();
    summary.peak_down = speed;
    await route.fulfill({ json: summary });
  });
  await page.goto('/');
  const metric = page.locator('.metric').filter({ hasText: 'Client download' });
  await expect(page.getByRole('combobox', { name: 'Traffic units', exact: true })).toHaveText(
    'Mbps',
  );
  await expect(metric.locator('.metric-value')).toHaveText('931.1 Mbps');
  await expect(metric.locator('.metric-note')).toHaveText('Observed peak 931.1 Mbps');
  await expect(page.getByTestId('history-chart')).toContainText('Mbps');
  await choose(page, 'Traffic units', 'MiB/s');
  await expect(metric.locator('.metric-value')).toHaveText('111 MiB/s');
  await choose(page, 'Traffic units', 'MB/s');
  await expect(metric.locator('.metric-value')).toHaveText('116.4 MB/s');
  await page.reload();
  await expect(page.getByRole('combobox', { name: 'Traffic units', exact: true })).toHaveText(
    'MB/s',
  );
  await expect(metric.locator('.metric-value')).toHaveText('116.4 MB/s');
  await expect(page.locator('tbody tr').filter({ hasText: '192.0.2.10' })).toContainText(
    '116.4 MB/s',
  );
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('recent events expose recorded context and link to the affected device', async ({ page }) => {
  const saved = await (await page.request.get('/api/devices')).json();
  const device = saved.devices.find((device: { ip: string }) => device.ip === '192.0.2.10');
  const time = Math.floor(Date.now() / 1000);
  const event = {
    id: 9001,
    time,
    kind: 'device_seen',
    message: 'Client appeared in list',
    mac: device.mac,
    details: {
      name: device.name,
      ip: device.ip,
      connection: 'wifi',
      in_client_list: true,
      previous_client_read: time - 6,
    },
  };
  await page.route('**/api/events?*', (route) => route.fulfill({ json: { events: [event] } }));
  await page.goto('/');
  await page
    .getByRole('button', { name: 'Event details: Client appeared in list', exact: true })
    .click();
  const dialog = page.getByRole('dialog', { name: 'Event details', exact: true });
  await expect(dialog.getByText('Observed at', { exact: true })).toBeVisible();
  await expect(dialog.getByText('Previous client read', { exact: true })).toBeVisible();
  await expect(dialog.getByText('192.0.2.10', { exact: true })).toBeVisible();
  await expect(dialog).toContainText('not the exact time the client connected');
  await page.screenshot({
    path: `test-results/event-details-${test.info().project.name}.png`,
    fullPage: true,
  });
  await dialog.getByRole('button', { name: device.name, exact: true }).click();
  await expect(page.getByRole('dialog', { name: 'Event details', exact: true })).not.toBeVisible();
  await expect(page.getByRole('tab', { name: 'Manage', exact: true })).toBeVisible();
});

test('network details include router health, resources and boot timestamp', async ({ page }) => {
  const time = Math.floor(Date.now() / 1000);
  const uptime = 2 * 86400 + 3 * 3600 + 4 * 60 + 5;
  await page.route('**/api/status', async (route) => {
    const status = await (await route.fetch()).json();
    status.snapshot.collected_at.system = time;
    Object.assign(status.snapshot.system, {
      uptime,
      boot_time: time - uptime,
      board_name: 'Example board',
      revision: 'Example V2',
      firmware: 'Example firmware',
      cpu: 12.5,
      memory_percent: 43.75,
      memory: { total: 1000, used: 250, free: 500, available: 750, cached: 25 },
      root: { total: 100, used: 10, free: 90 },
      tmp: { total: 50, used: 0, free: 50 },
      swap: { total: 0, used: 0, free: 0 },
    });
    await route.fulfill({ json: status });
  });
  await page.goto('/');
  await expect(page.locator('.health-panel')).toContainText('2d 3h 4m 5s');
  const boot = await page.locator('.boot-timestamp').innerText();
  expect(boot).toContain(new Date((time - uptime) * 1000).getFullYear().toString());
  await page.getByRole('button', { name: 'Network details', exact: true }).click();
  const identity = page
    .locator('.network-panel')
    .filter({ has: page.getByRole('heading', { name: 'Router information', exact: true }) });
  await expect(identity).toContainText('Example firmware');
  await expect(identity).toContainText('Example board');
  await expect(identity).toContainText('Example V2');
  const health = page
    .locator('.network-panel')
    .filter({ has: page.getByRole('heading', { name: 'Router health', exact: true }) });
  await expect(health).toContainText('12.5');
  await expect(health).toContainText('43.8%');
  await expect(health).toContainText(boot);
  const memory = page
    .locator('.network-panel')
    .filter({ has: page.getByRole('heading', { name: 'Memory', exact: true }) });
  await expect(memory).toContainText('25.0% used');
  await expect(memory).toContainText('Cached');
  await expect(page.getByRole('heading', { name: 'Root filesystem', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'WAN interface', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({
    path: `test-results/network-health-${test.info().project.name}.png`,
    fullPage: true,
  });
  await health.getByRole('button', { name: 'Memory history', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Memory history', exact: true })).toBeVisible();
});

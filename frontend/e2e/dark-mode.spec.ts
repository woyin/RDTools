import { expect, test, type Locator } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function readable(locator: Locator, minimum = 4.5) {
  await expect(locator).toBeVisible();
  const ratio = await locator.evaluate((element) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const context = canvas.getContext('2d')!;
    const rgb = (value: string) => {
      context.clearRect(0, 0, 1, 1); context.fillStyle = value; context.fillRect(0, 0, 1, 1);
      return Array.from(context.getImageData(0, 0, 1, 1).data);
    };
    const luminance = (values: number[]) => values.slice(0, 3).map((value) => {
      const channel = value / 255;
      return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
    }).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    const foreground = luminance(rgb(getComputedStyle(element).color));
    let background = 1;
    let current: Element | null = element;
    while (current) {
      const values = rgb(getComputedStyle(current).backgroundColor);
      if (values.length === 3 || values[3] === 255) { background = luminance(values); break; }
      current = current.parentElement;
    }
    return (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05);
  });
  expect(ratio).toBeGreaterThanOrEqual(minimum);
}

test('dark core pages have readable text, translated events and route titles', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const api = async (path: string, data: unknown) => {
    const response = await request.post(`${backendBaseUrl()}/api/v1${path}`, { headers: { Authorization: `Bearer ${token}` }, data });
    expect(response.ok()).toBeTruthy();
    return response.json();
  };
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('/projects', { name: '深色可读性', key: `DK${suffix}` });
  const item = await api('/work-items', { project_id: project.id, title: '深色事项', type: 'task', status: 'in_progress' });
  const anchor = await api('/work-items', { project_id: project.id, title: '排序锚点', type: 'task' });
  await api(`/work-items/${item.id}/rank`, { after_id: anchor.id });
  await page.goto('/');
  await page.evaluate(({ token, id }) => {
    localStorage.setItem('token', token); localStorage.setItem('theme', 'dark'); localStorage.setItem('selectedProjectId', id);
  }, { token, id: project.id });
  const rql = `project = '${project.key}' ORDER BY key ASC`;
  await page.goto(`/work-items?q=${encodeURIComponent(rql)}`);
  const row = page.getByTestId(`result-row-${item.key}`);
  await expect(row).toContainText('进行中');
  await readable(row.locator('td').nth(2));
  await readable(row.locator('td').nth(4));
  await page.getByTestId('sort-by-key').click();
  await expect(page.getByTestId('navigator-error')).toBeHidden();

  await page.goto(`/browse/${item.key}`);
  await expect(page.locator('header')).toContainText('事项详情');
  await page.evaluate(() => document.dispatchEvent(new CustomEvent('rdtools:quick-create')));
  await expect(page.getByRole('dialog').getByLabel('类型').getByRole('option', { name: '史诗', exact: true })).toHaveCount(1);
  await page.getByRole('button', { name: '关闭创建对话框' }).click();
  await expect(page.getByTestId('detail-activity')).toContainText('调整排序');
  await expect(page.getByTestId('detail-activity')).not.toContainText('work_item.rank');

  await page.goto(`/projects/${project.key}/board`);
  await expect(page.locator('header')).toContainText('项目看板');
  await readable(page.getByTestId('board-title'), 3);
  await readable(page.getByTestId('swimlane-select').locator('..'));

  await page.goto(`/projects/${project.id}`);
  await page.getByRole('button', { name: '人员负荷', exact: true }).click();
  await readable(page.getByRole('heading', { name: '人员负荷与容量' }), 3);
  await readable(page.getByLabel('计算基准日 as_of').locator('..'));
});

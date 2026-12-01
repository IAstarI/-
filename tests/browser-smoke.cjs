const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require(process.env.BOOKING_PLAYWRIGHT_MODULE || 'playwright');

const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'equipment-browser-'));
const database = path.join(temporary, 'state.sqlite3');
const service = spawn(process.env.BOOKING_TEST_PYTHON || 'python', [
  '-X', 'utf8', 'app.py', '--port', '0', '--demo', '--data', database,
], {
  cwd: path.join(__dirname, '..'), windowsHide: true, stdio: ['ignore', 'pipe', 'inherit'],
});
const serviceClosed = new Promise((resolve) => service.once('close', resolve));
const started = new Promise((resolve, reject) => {
  const timeout = setTimeout(() => reject(new Error('HTTP service startup timed out')), 8000);
  service.once('error', (error) => { clearTimeout(timeout); reject(error); });
  service.once('exit', (code) => { clearTimeout(timeout); reject(new Error(`HTTP service exited (${code})`)); });
  service.stdout.on('data', (chunk) => {
    const url = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
    if (url) { clearTimeout(timeout); resolve(url); }
  });
});

function weekdayAfter(days, wanted) {
  const date = new Date(Date.now() + 8 * 60 * 60 * 1000);
  date.setUTCDate(date.getUTCDate() + days);
  while (date.getUTCDay() !== wanted) date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
}

async function smoke() {
  const base = await started;
  const browser = await chromium.launch({
    executablePath: process.env.BOOKING_BROWSER_EXECUTABLE || undefined, headless: true, timeout: 15000,
  });
  const weekday = weekdayAfter(6, 1);
  const saturday = weekdayAfter(6, 6);
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const button = (name, scope = page) => scope.getByRole('button', { name, exact: true });
  const screenshot = async (name) => {
    const output = process.env.BOOKING_SCREENSHOTS;
    if (output) {
      fs.mkdirSync(output, { recursive: true });
      await page.screenshot({ path: path.join(output, `${name}.png`), fullPage: true });
    }
  };
  try {
    await page.goto(base);
    await button('成员').waitFor();
    assert.equal(await page.locator('#login-form').getAttribute('method'), 'post');
    await screenshot('login');
    await button('成员').click();
    await page.getByRole('heading', { name: '预约日程', exact: true }).waitFor();
    const account = await page.locator('#account-name').textContent();
    assert.ok(account);
    await page.reload();
    await page.getByRole('heading', { name: '预约日程', exact: true }).waitFor();
    assert.equal(await page.locator('#account-name').textContent(), account);
    const date = page.getByLabel('选择预约日期');
    const currentDate = await date.inputValue();
    await date.evaluate((input) => {
      input.value = '10000-01-01';
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    assert.equal(await date.inputValue(), currentDate);
    await page.getByText('请输入有效的预约日期。', { exact: true }).waitFor();
    await date.fill(saturday);
    await page.getByText('周末暂停预约，请选择工作日。', { exact: true }).waitFor();
    assert.equal(await page.locator('.slot.is-free').count(), 0);
    await button('后一天').click();
    await date.fill(weekday);
    await page.locator('.slot.is-free').first().waitFor();
    const search = page.getByLabel('搜索器材');
    const category = page.getByLabel('器材类别');
    const initialNames = await page.locator('.equipment-label strong').allTextContents();
    await search.fill('B205');
    assert.deepEqual(await page.locator('.equipment-label strong').allTextContents(), ['数字示波器']);
    await category.selectOption('光学成像');
    await page.getByText('没有符合条件的器材。', { exact: true }).waitFor();
    await category.selectOption('电子测量');
    await search.fill('示波');
    assert.deepEqual(await page.locator('.equipment-label strong').allTextContents(), ['数字示波器']);
    await search.fill('');
    await category.selectOption('');
    assert.deepEqual(await page.locator('.equipment-label strong').allTextContents(), initialNames);
    await button('预约数字示波器 09:00–09:30').click();
    assert.equal(await page.getByLabel('开始', { exact: true }).inputValue(), '09:00');
    await page.getByLabel('结束', { exact: true }).selectOption('10:00');
    assert.equal(await page.getByLabel('预约备注（可选）').getAttribute('maxlength'), '200');
    await page.getByLabel('预约备注（可选）').fill('测量传感器输出');
    await button('确认预约').click();
    await page.getByText('预约成功。', { exact: true }).waitFor();
    await page.locator('.slot.is-booked').first().waitFor();
    assert.equal(await page.locator('.slot.is-booked').count(), 2);
    await screenshot('schedule-desktop');
    await button('我的预约').click();
    await page.getByText('数字示波器', { exact: true }).waitFor();
    await button('取消预约').first().click();
    await button('确认取消预约').click();
    await page.getByText('已取消', { exact: true }).waitFor();
    await button('退出').click();
    await button('管理员').click();
    await button('器材管理').click();
    await page.getByRole('heading', { name: '器材目录' }).waitFor();
    await button('＋ 新增器材').click();
    await page.getByLabel('器材名称').fill('数字万用表');
    await page.getByLabel('类别', { exact: true }).fill('仪器');
    await page.getByLabel('位置', { exact: true }).fill('B210');
    await button('保存器材').click();
    const item = page.getByRole('listitem').filter({ hasText: '数字万用表' }).first();
    await item.waitFor();
    await button('归档', item).click();
    await button('确认归档').click();
    await item.getByText('已归档').waitFor();
    await button('重新启用', item).click();
    await button('确认重新启用').click();
    await button('安排维护', item).click();
    const maintenanceDate = page.getByLabel('日期（北京时间）');
    await maintenanceDate.fill(saturday);
    await page.getByText('周末暂停维护，请选择工作日。', { exact: true }).waitFor();
    assert.equal(await button('确认维护').isEnabled(), false);
    await maintenanceDate.fill(weekday);
    await page.getByLabel('维护原因').fill('校准');
    await button('确认维护').click();
    const maintenance = page.getByRole('listitem').filter({ hasText: '校准' });
    await maintenance.waitFor();
    await screenshot('admin-desktop');
    await button('取消维护', maintenance).click();
    await button('确认取消维护').click();
    await maintenance.getByText('已取消').waitFor();
    await page.setViewportSize({ width: 375, height: 850 });
    await button('预约日程').click();
    await page.getByLabel('选择预约日期').fill(weekday);
    await page.locator('.slot.is-free').first().waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
    await screenshot('schedule-mobile');
    assert.deepEqual(errors, []);
    console.log('PASS Edge E2E: user booking/cancellation, date/filter/weekend, admin equipment and maintenance, mobile width');
  } finally {
    await browser.close();
  }
}

smoke().catch((error) => {
  console.error(error);
  process.exitCode = 1;
}).finally(async () => {
  if (service.exitCode === null) service.kill();
  await serviceClosed;
  for (const suffix of ['', '-shm', '-wal']) fs.rmSync(database + suffix, { force: true });
  fs.rmdirSync(temporary);
});

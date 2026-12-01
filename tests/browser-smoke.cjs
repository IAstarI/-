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

const exactButton = (page, name) => page.getByRole('button', { name, exact: true });

async function selectScheduleDay(page, day) {
  await page.getByLabel('选择预约日期').fill(day);
  await page.locator('#content[aria-busy="false"] .schedule-grid').waitFor();
}

async function submitEvent(page, label, resource) {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'POST' && new URL(r.url()).pathname === resource),
    exactButton(page, label).click(),
  ]);
  return response;
}

async function verifySlowScheduleDayChange(page, base, oldDay, newDay) {
  await exactButton(page, '预约日程').click();
  await selectScheduleDay(page, oldDay);
  const label = '预约数字示波器 10:00–10:30';
  const oldSlot = page.locator(`button[aria-label="${label}"]`);
  await oldSlot.scrollIntoViewIfNeeded();
  const picker = page.getByLabel('选择预约日期');
  const source = base + '/api/schedule?date=' + oldDay;
  const destination = base + '/api/schedule?date=' + newDay;
  let release;
  const hold = new Promise((resolve) => { release = resolve; });
  await page.route(destination, async (route) => {
    await hold;
    await route.fulfill({ status: 503, json: { error: '日程暂时不可用' } });
  }, { times: 1 });
  await Promise.all([page.waitForRequest(destination), picker.fill(newDay)]);
  try {
    assert.equal(await picker.inputValue(), newDay);
    assert.equal(await oldSlot.isVisible(), true, 'the old schedule stays visible while loading');
    await oldSlot.scrollIntoViewIfNeeded();
    const box = await oldSlot.boundingBox();
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
    assert.equal(await page.locator('#editor').isVisible(), false, 'mouse opened a slot from the old date');
    await picker.blur();
    await oldSlot.focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#editor').isVisible(), false, 'keyboard opened a slot from the old date');
  } finally {
    const delivered = page.waitForResponse(destination);
    release();
    await delivered;
  }
  const retry = exactButton(page, '重新加载');
  await retry.waitFor();
  assert.equal(await oldSlot.isVisible(), true, 'a failed read keeps the previous schedule visible');
  await oldSlot.focus();
  await page.keyboard.press('Enter');
  assert.equal(await page.locator('#editor').isVisible(), false, 'a failed read must not unlock the old date');
  await retry.click();
  await page.locator('#content[aria-busy="false"] .schedule-grid').waitFor();
  await exactButton(page, label).click();
  assert.equal(await page.getByLabel('日期（北京时间）').inputValue(), newDay);
  const creation = await submitEvent(page, '确认预约', '/api/bookings');
  assert.equal(creation.status(), 201);
  const booking = await creation.json();
  assert.equal(booking.start, newDay + 'T10:00');
  const [oldSchedule, newSchedule] = await Promise.all([page.request.get(source), page.request.get(destination)]);
  assert.equal(oldSchedule.status(), 200);
  assert.equal(newSchedule.status(), 200);
  assert.equal((await oldSchedule.json()).some((entry) => entry.id === booking.id), false);
  const saved = (await newSchedule.json()).find((entry) => entry.id === booking.id);
  assert.ok(saved, 'the new date must contain the created booking');
  assert.equal(saved.start, newDay + 'T10:00');
  console.log(`PASS slow date change: retained grid blocked mouse and keyboard, 503 retried; 201 booking #${booking.id} saved on ${newDay}, absent on ${oldDay}`);
}

async function verifyConflictingBooking(browser, base, day) {
  const member = await browser.newPage();
  const peer = await browser.newPage();
  try {
    for (const [page, account] of [[member, '成员'], [peer, '组员']]) {
      page.setDefaultTimeout(6000);
      await page.goto(base);
      await exactButton(page, account).click();
      await selectScheduleDay(page, day);
      await exactButton(page, '预约数字示波器 10:00–10:30').click();
    }
    const note = member.getByLabel('预约备注（可选）');
    const symbol = '🔬';
    const limit = symbol.repeat(200);
    let bookingPosts = 0;
    member.on('request', (req) => {
      if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/bookings') bookingPosts++;
    });
    await note.focus();
    await member.keyboard.insertText(limit + symbol);
    assert.equal(await note.inputValue(), limit + symbol);
    await exactButton(member, '确认预约').click();
    await member.locator('#editor-error').waitFor();
    assert.match(await member.locator('#editor-error').innerText(), /200/);
    assert.equal(bookingPosts, 0);
    await note.fill('');
    await member.keyboard.insertText('  ' + limit + '  ');
    const winner = await submitEvent(member, '确认预约', '/api/bookings');
    assert.equal(winner.status(), 201);
    const record = await winner.json();
    assert.equal(record.reason, limit);
    await exactButton(member, '我的预约').click();
    await member.getByRole('listitem').filter({ hasText: '编号 #' + record.id }).waitFor();

    const loser = await submitEvent(peer, '确认预约', '/api/bookings');
    assert.equal(loser.status(), 409);
    await peer.locator('#editor').waitFor({ state: 'hidden' });
    await peer.locator('.slot.is-booked[aria-label*="数字示波器 10:00–10:30"]').waitFor();
    assert.equal(await exactButton(peer, '预约数字示波器 10:00–10:30').count(), 0);
    assert.match(await peer.locator('#notification').innerText(), /冲突|占用/);
    const visibleDetail = await peer.locator('.slot.is-booked[aria-label*="数字示波器 10:00–10:30"]').getAttribute('aria-label');
    assert.ok(visibleDetail.includes('#' + record.id));
    assert.ok(!visibleDetail.includes(symbol));
    await exactButton(peer, '预约数字示波器 10:30–11:00').click();
    const adjacent = await submitEvent(peer, '确认预约', '/api/bookings');
    assert.equal(adjacent.status(), 201);
    assert.notEqual((await adjacent.json()).id, record.id);
    console.log('PASS booking contention: 201, 409, occupied slot refreshed, adjacent rebooking 201');
    console.log('PASS booking notes: 201 Unicode code points blocked before POST; 200 plus surrounding spaces saved intact');
    return record;
  } finally {
    await peer.close();
    await member.close();
  }
}

async function verifyMaintenanceSlots(admin, base, day, booking) {
  const otherDay = weekdayAfter(24, 2);
  const fixture = await admin.request.post(base + '/api/maintenance', {
    data: { equipment_id: booking.equipment_id, start: otherDay + 'T14:00', end: otherDay + 'T15:00', reason: '交班检查' },
  });
  assert.equal(fixture.status(), 201);
  await selectScheduleDay(admin, day);
  await exactButton(admin, '器材管理').click();
  await admin.getByRole('listitem').filter({ hasText: '编号 #' + booking.id }).waitFor();
  const item = admin.getByRole('listitem').filter({ has: admin.getByText('数字示波器', { exact: true }) }).first();
  await exactButton(item, '安排维护').click();
  const starts = admin.getByLabel('开始', { exact: true });
  const ends = admin.getByLabel('结束', { exact: true });
  const options = (select) => select.locator('option').allTextContents();
  await starts.selectOption('09:00');
  assert.ok(!(await options(starts)).includes('10:00'));
  assert.ok(!(await options(starts)).includes('10:30'));
  assert.ok((await options(starts)).includes('11:00'));
  assert.deepEqual(await options(ends), ['09:30', '10:00']);
  const date = admin.getByLabel('日期（北京时间）');
  const otherUrl = base + '/api/schedule?date=' + otherDay;
  await admin.route(otherUrl, (route) => route.fulfill({ status: 503, json: { error: '测试中的读取失败' } }), { times: 1 });
  await date.fill(otherDay);
  const retry = exactButton(admin, '重新读取可用时段');
  await retry.waitFor();
  assert.deepEqual(await options(starts), []);
  assert.deepEqual(await options(ends), []);
  assert.equal(await exactButton(admin, '确认维护').isEnabled(), false);
  await retry.click();
  await starts.selectOption('13:30');
  assert.ok((await options(starts)).includes('10:00'));
  assert.ok(!(await options(starts)).includes('14:00'));
  assert.ok(!(await options(starts)).includes('14:30'));
  assert.ok((await options(starts)).includes('15:00'));
  assert.deepEqual(await options(ends), ['14:00']);

  // Deliver an earlier date's response after the current one.
  const earlierUrl = base + '/api/schedule?date=' + day;
  let releaseResponse;
  const holdResponse = new Promise((resolve) => { releaseResponse = resolve; });
  const delayed = async (route) => {
    const answer = await route.fetch();
    await holdResponse;
    await route.fulfill({ response: answer });
  };
  await admin.route(earlierUrl, delayed);
  try {
    await Promise.all([admin.waitForRequest(earlierUrl), date.fill(day)]);
    assert.equal(await exactButton(admin, '确认维护').isEnabled(), false);
    await date.fill(otherDay);
    await starts.selectOption('13:30');
    const delivered = admin.waitForResponse(earlierUrl);
    releaseResponse();
    await delivered;
    await admin.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await starts.inputValue(), '13:30');
    assert.deepEqual(await options(ends), ['14:00']);
    assert.ok(!(await options(starts)).includes('14:00'));
  } finally {
    releaseResponse();
    await admin.unroute(earlierUrl, delayed);
  }
  const reason = admin.getByLabel('维护原因');
  const content = '🔧'.repeat(200);
  await reason.focus();
  await admin.keyboard.insertText(content + '🔧');
  await exactButton(admin, '确认维护').click();
  await admin.locator('#editor-error').waitFor();
  assert.match(await admin.locator('#editor-error').innerText(), /200/);
  await reason.fill('　' + content + '　');
  const submitted = await submitEvent(admin, '确认维护', '/api/maintenance');
  assert.equal(submitted.status(), 201);
  assert.equal((await submitted.json()).reason, content);
  console.log('PASS maintenance: bookings and maintenance filtered on open/date change; read failure retried; late response ignored; adjacent 13:30–14:00 created');
  console.log('PASS maintenance reasons: 201 code points rejected; 200 plus surrounding spaces saved intact');

  await exactButton(item, '安排维护').click();
  await date.fill(otherDay);
  await starts.selectOption('15:00');
  await reason.fill('临时校准');
  const competingMember = await admin.context().browser().newPage();
  try {
    competingMember.setDefaultTimeout(6000);
    await competingMember.goto(base);
    await exactButton(competingMember, '成员').click();
    await selectScheduleDay(competingMember, otherDay);
    await exactButton(competingMember, '预约数字示波器 15:00–15:30').click();
    assert.equal((await submitEvent(competingMember, '确认预约', '/api/bookings')).status(), 201);
  } finally {
    await competingMember.close();
  }
  await admin.route(otherUrl, (route) => route.fulfill({ status: 503, json: { error: '测试中的刷新失败' } }), { times: 1 });
  assert.equal((await submitEvent(admin, '确认维护', '/api/maintenance')).status(), 409);
  const reload = exactButton(admin, '重新加载');
  await reload.waitFor();
  assert.match(await admin.locator('#notification').innerText(), /冲突/);
  assert.equal(await admin.locator('.slot.is-free').count(), 0);
  await reload.click();
  await admin.locator('.slot.is-booked[aria-label*="数字示波器 15:00–15:30"]').waitFor();
  assert.equal(await admin.getByLabel('选择预约日期').inputValue(), otherDay);
  assert.match(await admin.locator('#notification').innerText(), /维护/);
  console.log('PASS maintenance contention: fresh 15:00 booking wins, 409; schedule retry displays the occupied slot on the submitted date');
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
    await verifySlowScheduleDayChange(page, base, weekday, weekdayAfter(31, 2));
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
    const contestDay = weekdayAfter(15, 1);
    const booking = await verifyConflictingBooking(browser, base, contestDay);
    await verifyMaintenanceSlots(page, base, contestDay, booking);
    assert.deepEqual(errors, []);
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

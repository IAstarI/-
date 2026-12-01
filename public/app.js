'use strict';

const byId = (id) => document.getElementById(id);
const content = byId('content');
const editor = byId('editor');
const editorForm = byId('editor-form');
const editorFields = byId('editor-fields');
const submitEditor = byId('submit-editor');
const navigation = Array.from(document.querySelectorAll('[data-view]'));
const halfHour = Array.from({ length: 19 }, (_, index) => {
  const hour = String(9 + Math.floor(index / 2)).padStart(2, '0');
  return `${hour}:${index % 2 ? '30' : '00'}`;
});

const state = {
  user: null,
  view: 'schedule',
  date: chinaNow().slice(0, 10),
  query: '',
  category: '',
  revision: 0,
};
let editorAction;
let handleEditorConflict;

function chinaNow() {
  return new Date(Date.now() + 8 * 60 * 60 * 1_000).toISOString().slice(0, 19);
}

function changeDay(date, amount) {
  const day = new Date(`${date}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + amount);
  const next = day.toISOString().slice(0, 10);
  return validDay(next) ? next : date;
}

function validDay(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000')) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().startsWith(`${value}T`);
}

function isWorkday(date) {
  const weekday = new Date(`${date}T00:00:00Z`).getUTCDay();
  return weekday >= 1 && weekday <= 5;
}

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

function button(label, onClick, style = 'secondary') {
  return element('button', { type: 'button', className: `button ${style}`, onclick: onClick }, label);
}

function field(label, input) {
  return element('div', { className: 'field' }, element('label', { htmlFor: input.id }, label), input);
}

function selectMenu(id, choices) {
  return element('select', { id }, ...choices.map(([value, label]) => element('option', { value }, label)));
}

function warning(node, message) {
  node.textContent = message;
  node.hidden = !message;
}

function notify(message, isError = false) {
  const notification = byId('notification');
  notification.classList.toggle('error', isError);
  warning(notification, message);
}

async function request(path, method = 'GET', data) {
  const options = { method };
  if (data !== undefined) {
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(`/api${path}`, options);
  const result = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(result?.error || `请求失败（${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return result;
}

function readSchedule(date) {
  return request(`/schedule?date=${encodeURIComponent(date)}`);
}

function setSession(session) {
  state.user = session.user;
  state.revision += 1;
  byId('workspace').hidden = !state.user;
  byId('login-screen').hidden = Boolean(state.user);
  byId('demo-accounts').hidden = !session.demo;
  document.querySelector('.skip-link').href = state.user ? '#main-content' : '#login-content';
  content.replaceChildren();
  if (!state.user) return;

  state.query = '';
  state.category = '';
  state.date = chinaNow().slice(0, 10);
  byId('account-name').textContent = state.user.name;
  byId('avatar').textContent = Array.from(state.user.name)[0] || '?';
  const isAdmin = state.user.role === 'admin';
  byId('account-role').textContent = isAdmin ? '管理员' : '成员';
  byId('admin-navigation').hidden = !isAdmin;
  showView('schedule');
  byId('main-content').focus();
}

async function refreshSession() {
  setSession(await request('/session'));
}

const viewInfo = {
  schedule: ['预约日程', '点击空闲时段开始预约。以下时间均为北京时间。'],
  mine: ['我的预约', '查看自己的预约和取消记录。'],
  admin: ['器材管理', '管理器材状态、安排维护，并查看全部预约。'],
};

function showView(view, conflict = null) {
  state.view = view;
  notify(conflict?.message || '', Boolean(conflict));
  for (const item of navigation) {
    item.toggleAttribute('aria-current', item.dataset.view === view);
    if (item.dataset.view === view) item.setAttribute('aria-current', 'page');
  }
  const [title, subtitle] = viewInfo[view];
  byId('page-title').textContent = title;
  byId('page-subtitle').textContent = subtitle;
  byId('page-actions').replaceChildren();
  if (view === 'admin') byId('page-actions').append(button('＋ 新增器材', openEquipmentEditor, 'primary'));
  content.replaceChildren();
  refresh(conflict);
}

async function refresh(conflict = null) {
  const revision = ++state.revision;
  const { view, date } = state;
  content.setAttribute('aria-busy', 'true');
  const oldSchedule = content.querySelector('.schedule-scroll');
  if (oldSchedule) {
    oldSchedule.inert = true;
    content.querySelector('.schedule-foot').textContent = `正在加载 ${date} 的日程，暂时无法选择时段。`;
  }
  if (!content.childElementCount) content.replaceChildren(element('p', { className: 'loading' }, '正在加载…'));
  try {
    if (view === 'schedule') {
      const [equipment, schedule] = await Promise.all([
        request('/equipment'), readSchedule(date),
      ]);
      if (revision === state.revision) {
        renderSchedule(equipment, schedule, date);
        if (conflict) notify(`${conflict.message} 日程已刷新，${conflict.nextStep}`, true);
      }
    } else if (view === 'mine') {
      const bookings = await request('/bookings?scope=mine');
      if (revision === state.revision) content.replaceChildren(bookingsPanel(bookings, '我的记录', true));
    } else {
      const [equipment, bookings] = await Promise.all([
        request('/equipment?include_inactive=1'), request('/bookings?scope=all'),
      ]);
      if (revision === state.revision) renderAdmin(equipment, bookings);
    }
  } catch (error) {
    if (revision !== state.revision) return;
    notify(conflict ? `${conflict.message} ${error.message}` : error.message, true);
    const retry = button('重新加载', () => {
      notify(conflict?.message || '', Boolean(conflict));
      refresh(conflict);
    });
    if (oldSchedule) {
      content.querySelector('.schedule-foot').replaceChildren(`${date} 的日程未能加载。 `, retry);
    } else {
      content.replaceChildren(element('div', { className: 'panel empty' }, retry));
    }
  } finally {
    if (revision === state.revision) content.setAttribute('aria-busy', 'false');
  }
}

function renderSchedule(equipment, schedule, date) {
  const search = element('input', {
    id: 'equipment-search', type: 'search', placeholder: '名称、位置或说明', maxLength: 100, value: state.query,
  });
  const categories = [...new Set(equipment.map((item) => item.category))].sort((a, b) => a.localeCompare(b, 'zh-CN'));
  if (!categories.includes(state.category)) state.category = '';
  const category = selectMenu('category-filter', [['', '所有类别'], ...categories.map((value) => [value, value])]);
  category.value = state.category;
  const previous = button('‹', () => showDate(changeDay(state.date, -1)), 'icon');
  const next = button('›', () => showDate(changeDay(state.date, 1)), 'icon');
  previous.setAttribute('aria-label', '前一天');
  next.setAttribute('aria-label', '后一天');
  const dateInput = element('input', { type: 'date', value: date, min: '0001-01-01', max: '9999-12-31' });
  dateInput.setAttribute('aria-label', '选择预约日期');
  function showDate(nextDate) {
    if (!validDay(nextDate)) {
      dateInput.value = state.date;
      notify('请输入有效的预约日期。', true);
      return;
    }
    if (nextDate === state.date) return;
    state.date = nextDate;
    dateInput.value = nextDate;
    notify('');
    refresh();
  }
  dateInput.onchange = () => showDate(dateInput.value);
  const scroll = element('div', { className: 'schedule-scroll', tabIndex: 0 });
  scroll.setAttribute('role', 'region');
  scroll.setAttribute('aria-label', '器材半小时日程，可横向滚动');

  function filter() {
    state.query = search.value;
    state.category = category.value;
    const query = search.value.trim().toLowerCase();
    const filtered = equipment.filter((item) =>
      (!state.category || item.category === state.category) &&
      [item.name, item.location, item.description].join(' ').toLowerCase().includes(query));
    scroll.replaceChildren(scheduleGrid(filtered, schedule, date));
  }

  search.oninput = filter;
  category.onchange = filter;
  filter();
  const dateLabel = new Intl.DateTimeFormat('zh-CN', {
    month: 'long', day: 'numeric', weekday: 'long', timeZone: 'UTC',
  }).format(new Date(`${date}T00:00:00Z`));
  content.replaceChildren(element('div', { className: 'panel' },
    element('div', { className: 'schedule-controls' },
      element('div', {}, element('h2', {}, dateLabel),
        element('div', { className: 'button-row' }, previous, dateInput, next,
          button('今天', () => showDate(chinaNow().slice(0, 10)))),
      ),
      element('div', { className: 'filter-toolbar' }, field('搜索器材', search), field('器材类别', category))),
    element('div', { className: 'legend' },
      element('span', {}, '空闲'), element('span', { className: 'is-booked' }, '已占用'),
      element('span', { className: 'is-maintenance' }, '维护'), element('span', { className: 'is-past' }, '已过期')),
    scroll,
    element('p', { className: 'schedule-foot' }, isWorkday(date)
      ? '工作日 09:00–18:00 开放，每格 30 分钟。预约可选 30–120 分钟。'
      : '周末暂停预约，请选择工作日。'),
  ));
}

function active(record) {
  return record.status === 'confirmed';
}

function scheduleGrid(equipment, schedule, date) {
  if (!equipment.length) return element('p', { className: 'empty' }, '没有符合条件的器材。');
  const grid = element('div', { className: 'schedule-grid' }, element('div', { className: 'equipment-head' }, '器材 / 位置'));
  const now = chinaNow();
  const isWeekend = !isWorkday(date);
  for (let index = 0; index < halfHour.length - 1; index += 2) {
    grid.append(element('div', { className: 'time-head' }, halfHour[index]));
  }
  for (const item of equipment) {
    const records = schedule.filter((record) => record.equipment_id === item.id && active(record));
    grid.append(element('div', { className: 'equipment-label', title: item.description || item.name },
      element('strong', {}, item.name), element('small', {}, `${item.category} · ${item.location}`)));
    for (let index = 0; index < halfHour.length - 1; index += 1) {
      const start = `${date}T${halfHour[index]}`;
      const end = `${date}T${halfHour[index + 1]}`;
      const record = records.find((entry) => entry.start < end && entry.end > start);
      const span = `${item.name} ${halfHour[index]}–${halfHour[index + 1]}`;
      let slot;
      if (record) {
        const isMaintenance = record.kind === 'maintenance';
        const status = isMaintenance ? '维护' : '占用';
        const detail = [span, status, `编号 #${record.id}`, record.owner, record.reason].filter(Boolean).join(' · ');
        slot = element('div', { className: `slot ${isMaintenance ? 'is-maintenance' : 'is-booked'}`, title: detail }, status);
        slot.setAttribute('aria-label', detail);
      } else if (isWeekend || start <= now) {
        slot = element('div', { className: 'slot is-past', title: `${span} ${isWeekend ? '周末关闭' : '已过期'}` });
      } else {
        slot = element('button', {
          type: 'button', className: 'slot is-free', title: span,
          onclick: () => openTimeEditor(item, date, halfHour[index], records),
        });
        slot.setAttribute('aria-label', `预约${span}`);
      }
      if (index % 2 === 0) slot.classList.add('hour-start');
      grid.append(slot);
    }
  }
  return grid;
}

function panel(title, detail, body) {
  return element('div', { className: 'panel' },
    element('header', { className: 'panel-heading' }, element('h2', {}, title), element('p', {}, detail)), body);
}

function statusTag(label, extra = '') {
  return element('span', { className: `status ${extra}` }, label);
}

function bookingsPanel(bookings, title, own) {
  const list = element('ul', { className: 'data-list' });
  for (const record of bookings) {
    const isMaintenance = record.kind === 'maintenance';
    const isActive = active(record);
    const start = record.start.replace('T', ' ');
    const time = `${start}–${record.end.slice(-5)}`;
    const tag = !isActive ? statusTag('已取消', 'cancelled') : isMaintenance
      ? statusTag('维护', 'maintenance') : statusTag('已预约');
    const mayCancel = isActive && record.start > chinaNow() && (own ? !isMaintenance : isMaintenance);
    const cancel = mayCancel ? button(isMaintenance ? '取消维护' : '取消预约', () => confirmCancel(record), 'danger') : null;
    list.append(element('li', {}, element('div', { className: 'record' },
      element('div', { className: 'record-title' }, element('strong', {}, record.equipment_name || '器材'), tag),
      element('p', {}, [`编号 #${record.id}`, time, own ? null : record.owner, record.reason].filter(Boolean).join(' · ')),
    ), cancel));
  }
  return panel(title, `${bookings.length} 条记录`, bookings.length ? list : element('p', { className: 'empty' }, '暂无记录。'));
}

function renderAdmin(equipment, bookings) {
  const list = element('ul', { className: 'data-list' });
  for (const item of equipment) {
    list.append(element('li', {}, element('div', { className: 'record' },
      element('div', { className: 'record-title' }, element('strong', {}, item.name),
        item.active ? statusTag('可预约') : statusTag('已归档', 'archived')),
      element('p', {}, [item.category, item.location, item.description].filter(Boolean).join(' · '))),
      element('div', { className: 'button-row' },
        item.active ? button('安排维护', () => openTimeEditor(item, state.date)) : null,
        button(item.active ? '归档' : '重新启用', () => confirmEquipmentState(item))),
    ));
  }
  content.replaceChildren(panel('器材目录', `${equipment.length} 台器材`,
    equipment.length ? list : element('p', { className: 'empty' }, '暂无器材。')), bookingsPanel(bookings, '全部预约和维护', false));
}

function openEditor(title, submitLabel, fields, action, onConflict = null) {
  editorAction = action;
  handleEditorConflict = onConflict;
  warning(byId('editor-error'), '');
  byId('editor-title').textContent = title;
  submitEditor.textContent = submitLabel;
  submitEditor.disabled = false;
  editorFields.replaceChildren(...fields);
  editor.showModal();
}

function openTimeEditor(equipment, date, initialStart, records = []) {
  const isMaintenance = !initialStart;
  const dateInput = element('input', {
    id: 'interval-date', type: 'date', value: date, min: chinaNow().slice(0, 10), max: '9999-12-31',
    required: true, disabled: !isMaintenance,
  });
  if (dateInput.value < dateInput.min) dateInput.value = dateInput.min;
  const startInput = selectMenu('interval-start', []);
  const endInput = selectMenu('interval-end', []);
  startInput.required = true;
  endInput.required = true;
  const reason = element('textarea', {
    id: 'interval-reason', rows: 3, required: isMaintenance,
  });
  const retryAvailability = button('重新读取可用时段', loadMaintenanceSchedule);
  retryAvailability.hidden = true;
  let loadRevision = 0;

  function updateEnd() {
    const previous = endInput.value;
    const startIndex = halfHour.indexOf(startInput.value);
    const maxSlots = isMaintenance ? halfHour.length : 4;
    const nextStarts = startIndex < 0 ? [] : halfHour.slice(startIndex + 1, startIndex + 1 + maxSlots);
    const intervals = nextStarts.filter((time) => !records.some((entry) =>
      entry.start < `${dateInput.value}T${time}` && entry.end > `${dateInput.value}T${startInput.value}`));
    endInput.replaceChildren(...intervals.map((time) => element('option', { value: time }, time)));
    if (intervals.includes(previous)) endInput.value = previous;
    endInput.disabled = !endInput.value;
    submitEditor.disabled = !startInput.value || !endInput.value;
  }

  function updateStart() {
    const now = chinaNow();
    const date = dateInput.value;
    const starts = halfHour.slice(0, -1).filter((time, index) => {
      const start = `${date}T${time}`;
      const next = `${date}T${halfHour[index + 1]}`;
      return start > now && !records.some((entry) => entry.start < next && entry.end > start);
    });
    startInput.replaceChildren(...starts.map((time) => element('option', { value: time }, time)));
    if (starts.includes(initialStart)) startInput.value = initialStart;
    startInput.disabled = !startInput.value;
    updateEnd();
    warning(byId('editor-error'), starts.length ? '' : '当天已无可选择的开始时间，请选择其他日期。');
  }

  async function loadMaintenanceSchedule() {
    const revision = ++loadRevision;
    const day = dateInput.value;
    // A date change or a new dialog can overtake an outstanding response.
    const stillOpen = () => revision === loadRevision && dateInput.value === day && editor.open && editorFields.contains(dateInput);
    retryAvailability.hidden = true;
    startInput.replaceChildren();
    startInput.disabled = true;
    updateEnd();
    if (!validDay(day) || !dateInput.validity.valid) {
      warning(byId('editor-error'), '请选择今天或以后的有效日期。');
      return;
    }
    if (!isWorkday(day)) {
      warning(byId('editor-error'), '周末暂停维护，请选择工作日。');
      return;
    }
    warning(byId('editor-error'), '正在读取可用时段…');
    try {
      const schedule = await readSchedule(day);
      if (!stillOpen()) return;
      records = schedule.filter((entry) => entry.equipment_id === equipment.id && active(entry));
      updateStart();
    } catch (error) {
      if (!stillOpen()) return;
      warning(byId('editor-error'), `未能读取当天日程。${error.message}`);
      retryAvailability.hidden = false;
    }
  }

  startInput.onchange = updateEnd;
  dateInput.onchange = loadMaintenanceSchedule;
  const action = isMaintenance ? '安排维护' : '预约器材';
  openEditor(action, isMaintenance ? '确认维护' : '确认预约', [
    element('p', {}, `${equipment.name} · ${equipment.location}`),
    field('日期（北京时间）', dateInput),
    element('div', { className: 'paired-fields' }, field('开始', startInput), field('结束', endInput)),
    retryAvailability,
    field(isMaintenance ? '维护原因' : '预约备注（可选）', reason),
  ], async () => {
    // Python str.strip() also treats U+001C–U+001F as whitespace.
    const note = reason.value.replace(/^[\p{White_Space}\u001c-\u001f]+|[\p{White_Space}\u001c-\u001f]+$/gu, '');
    if (isMaintenance && !note) throw new Error('请填写维护原因。');
    if (Array.from(note).length > 200) throw new Error('去除首尾空白后最多可输入 200 个字符。');
    await request(isMaintenance ? '/maintenance' : '/bookings', 'POST', {
      equipment_id: equipment.id,
      start: `${dateInput.value}T${startInput.value}`,
      end: `${dateInput.value}T${endInput.value}`,
      reason: note,
    });
    return isMaintenance ? '维护已安排。' : '预约成功。';
  }, (message) => {
    state.date = dateInput.value;
    showView('schedule', { message, nextStep: isMaintenance ? '请回到器材管理重新安排维护。' : '请重新选择可用时段。' });
  });
  if (isMaintenance) loadMaintenanceSchedule();
  else updateStart();
}

function confirmCancel(record) {
  const noun = record.kind === 'maintenance' ? '维护' : '预约';
  const resource = record.kind === 'maintenance' ? 'maintenance' : 'bookings';
  openEditor(`取消${noun}`, `确认取消${noun}`, [element('p', {},
    `${record.equipment_name || '器材'} · ${record.start.replace('T', ' ')}–${record.end.slice(-5)}`),
  ], async () => {
    await request(`/${resource}/${encodeURIComponent(record.id)}/cancel`, 'POST');
    return `已取消${noun}。`;
  });
}

function confirmEquipmentState(item) {
  const action = item.active ? '归档' : '重新启用';
  openEditor(`${action}器材`, `确认${action}`, [element('p', {}, item.name)], async () => {
    await request(`/equipment/${encodeURIComponent(item.id)}`, 'PATCH', { active: !item.active });
    return `器材已${action}。`;
  });
}

function openEquipmentEditor() {
  const entries = [['name', '器材名称', 80], ['category', '类别', 40], ['location', '位置', 100], ['description', '说明（可选）', 200]];
  const inputs = entries.map(([name, , maxLength]) => element(name === 'description' ? 'textarea' : 'input', {
    id: `equipment-${name}`, name, required: name !== 'description', maxLength,
  }));
  openEditor('新增器材', '保存器材', inputs.map((input, index) => field(entries[index][1], input)), async () => {
    const details = Object.fromEntries(inputs.map((input) => [input.name, input.value.trim()]));
    await request('/equipment', 'POST', details);
    return '已新增器材。';
  });
}

editorForm.onsubmit = async (event) => {
  event.preventDefault();
  if (submitEditor.disabled) return;
  submitEditor.disabled = true;
  editorFields.inert = true;
  const dismissButtons = [byId('close-editor'), byId('cancel-editor')];
  dismissButtons.forEach((item) => { item.disabled = true; });
  warning(byId('editor-error'), '');
  try {
    const message = await editorAction();
    editor.close();
    notify(message);
    refresh();
  } catch (error) {
    if (error.status === 409 && handleEditorConflict) {
      editor.close();
      handleEditorConflict(error.message);
    } else {
      warning(byId('editor-error'), error.message);
    }
  } finally {
    editorFields.inert = false;
    submitEditor.disabled = false;
    dismissButtons.forEach((item) => { item.disabled = false; });
  }
};

byId('close-editor').onclick = () => editor.close();
byId('cancel-editor').onclick = () => editor.close();
editor.addEventListener('cancel', (event) => {
  if (byId('cancel-editor').disabled) event.preventDefault();
});

for (const item of navigation) item.onclick = () => showView(item.dataset.view);

const loginForm = byId('login-form');
loginForm.onsubmit = async (event) => {
  event.preventDefault();
  const submit = loginForm.querySelector('button[type="submit"]');
  const controls = [...loginForm.querySelectorAll('button')];
  controls.forEach((item) => { item.disabled = true; });
  submit.textContent = '正在登录…';
  warning(byId('login-error'), '');
  try {
    await request('/login', 'POST', { username: byId('username').value.trim(), password: byId('password').value });
    await refreshSession();
    loginForm.reset();
  } catch (error) {
    warning(byId('login-error'), error.message);
  } finally {
    controls.forEach((item) => { item.disabled = false; });
    submit.textContent = '登录';
  }
};

const demos = [
  ['成员', 'member', 'member-demo-2026'],
  ['组员', 'teammate', 'teammate-demo-2026'],
  ['管理员', 'admin', 'admin-demo-2026'],
];
for (const [label, username, password] of demos) {
  byId('demo-buttons').append(button(label, () => {
    byId('username').value = username;
    byId('password').value = password;
    loginForm.requestSubmit();
  }));
}

byId('logout').onclick = async () => {
  const logout = byId('logout');
  logout.disabled = true;
  try {
    await request('/logout', 'POST');
    await refreshSession();
    byId('username').focus();
  } catch (error) {
    notify(error.message, true);
  } finally {
    logout.disabled = false;
  }
};

refreshSession().catch((error) => warning(byId('login-error'), error.message));

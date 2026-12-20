// Визуальные схемы и макеты интерфейса Home Assistant для второй шестёрки
// страниц возможностей. Только семантический HTML и общие классы `.ha-mock*`
// на CSS-переменных темы — без встроенных скриптов и жёстких цветов.
import type { FeatureVisual } from "./feature-types";

export type FeatureVisualPart2Id =
  | "camera-archive"
  | "frigate"
  | "balance"
  | "dnd"
  | "multi-address"
  | "home-invite";

export const FEATURE_VISUALS_PART_2: Record<FeatureVisualPart2Id, FeatureVisual> = {
  "camera-archive": {
    caption:
      "Дерево раздела «Мультимедиа» в Home Assistant: записи разложены по адресу, камере и дням, а текущее движение помечено отдельно.",
    html: `<div class="ha-mock" role="img" aria-label="Схема раздела «Мультимедиа» в Home Assistant с записями камер">
  <div class="ha-mock-head">
    <span>Мультимедиа · Дом.ру и Электронный город</span>
    <span class="ha-mock-badge is-accent">Медиабраузер HA</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-crumbs">
      <span class="ha-mock-chip">Дом</span>
      <span class="ha-mock-sep" aria-hidden="true">›</span>
      <span class="ha-mock-chip">Подъезд 2</span>
      <span class="ha-mock-sep" aria-hidden="true">›</span>
      <span class="ha-mock-chip">Сегодня</span>
    </div>
    <div class="ha-mock-list">
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>14:25 · Текущее движение</strong>
          <span class="ha-mock-sub">Просмотр с начала события</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-badge is-warn">● Идёт запись</span>
          <span class="ha-mock-pill is-primary">Смотреть</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>14:22 · Движение</strong>
          <span class="ha-mock-sub">Длительность 42 сек</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">MP4</span>
          <span class="ha-mock-pill">Открыть</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>11:08 · Движение</strong>
          <span class="ha-mock-sub">Длительность 1 мин 15 сек</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">MP4</span>
          <span class="ha-mock-pill">Открыть</span>
        </div>
      </div>
    </div>
  </div>
</div>`,
  },

  frigate: {
    caption:
      "Интеграция сама обновляет истекающие ссылки оператора в go2rtc, а Frigate держит постоянный локальный RTSP-поток без обрывов.",
    html: `<div class="ha-mock ha-mock-wide" role="img" aria-label="Схема публикации камеры оператора во Frigate через go2rtc">
  <div class="ha-mock-head">
    <span>Публикация RTSP для Frigate / NVR</span>
    <span class="ha-mock-badge">Автообновление</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-flow">
      <div class="ha-mock-step">
        <strong>1. Камера оператора</strong>
        <span>Временная ссылка потока</span>
      </div>
      <div class="ha-mock-step">
        <strong>2. Интеграция HA</strong>
        <span>Обновляет токен каждые 28,5 мин</span>
      </div>
      <div class="ha-mock-step">
        <strong>3. Внешний go2rtc</strong>
        <code>rtsp://…:8554/eg_&lt;id&gt;</code>
      </div>
      <div class="ha-mock-step">
        <strong>4. Frigate / NVR</strong>
        <span>Стабильный локальный RTSP</span>
      </div>
    </div>
    <div class="ha-mock-result">
      <div class="ha-mock-kv">
        <span class="ha-mock-kv-key">Датчик «Опубликованные RTSP-потоки»</span>
        <span class="ha-mock-pill is-ok">Готово · 2 потока</span>
      </div>
    </div>
  </div>
</div>`,
  },

  balance: {
    caption:
      "Карточка устройства адреса в Home Assistant: баланс, остаток дней до отключения и признак блокировки договора.",
    html: `<div class="ha-mock" role="img" aria-label="Карточка датчиков баланса и блокировки договора в Home Assistant">
  <div class="ha-mock-head">
    <span>Устройство адреса · ул. Примерная, 10</span>
    <span class="ha-mock-badge is-accent">Датчики</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-list">
      <div class="ha-mock-row">
        <span class="ha-mock-label">Баланс аккаунта</span>
        <span class="ha-mock-pill is-ok">650 ₽</span>
      </div>
      <div class="ha-mock-row">
        <span class="ha-mock-label">Дней до блокировки</span>
        <span class="ha-mock-pill is-warn">4 дн.</span>
      </div>
      <div class="ha-mock-row">
        <span class="ha-mock-label">Аккаунт заблокирован</span>
        <span class="ha-mock-chip">Выкл</span>
      </div>
    </div>
    <div class="ha-mock-result">
      <div class="ha-mock-kv">
        <span class="ha-mock-kv-key">Дополнительные атрибуты</span>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip"><code>amount_sum</code></span>
          <span class="ha-mock-chip"><code>target_date</code></span>
          <span class="ha-mock-chip"><code>payment_link</code></span>
        </div>
      </div>
    </div>
  </div>
</div>`,
  },

  dnd: {
    caption:
      "Три переключателя «Не беспокоить» на устройстве адреса: зависимые пункты работают, пока включён главный тумблер.",
    html: `<div class="ha-mock" role="img" aria-label="Переключатели режима «Не беспокоить» на устройстве адреса">
  <div class="ha-mock-head">
    <span>Режим «Не беспокоить» · Устройство адреса</span>
    <span class="ha-mock-badge">Синхронизировано с оператором</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-list">
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Не беспокоить</strong>
          <span class="ha-mock-sub">Главный тумблер тишины</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-state">Вкл</span>
          <span class="ha-mock-toggle is-on" aria-hidden="true"></span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Без звонков с домофона</strong>
          <span class="ha-mock-sub">Не беспокоит ни телефон, ни HA</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-state">Вкл</span>
          <span class="ha-mock-toggle is-on" aria-hidden="true"></span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Без уведомлений от УК</strong>
          <span class="ha-mock-sub">Звонки управляющей компании</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-state">Выкл</span>
          <span class="ha-mock-toggle" aria-hidden="true"></span>
        </div>
      </div>
    </div>
  </div>
</div>`,
  },

  "multi-address": {
    caption:
      "Две записи интеграции и три адреса в одном Home Assistant: договоры Дом.ру и Электронного города работают бок о бок.",
    html: `<div class="ha-mock" role="img" aria-label="Несколько договоров и адресов в одном Home Assistant">
  <div class="ha-mock-head">
    <span>Дом.ру и Электронный город</span>
    <span class="ha-mock-badge is-accent">2 записи · 3 адреса</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-list">
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Квартира</strong>
          <span class="ha-mock-sub">Договор Дом.ру</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Дом.ру</span>
          <span class="ha-mock-pill">2 двери · 3 камеры</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Дача</strong>
          <span class="ha-mock-sub">Второй адрес того же договора</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Дом.ру</span>
          <span class="ha-mock-pill">1 калитка · 1 камера</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Дом родителей</strong>
          <span class="ha-mock-sub">Отдельная запись интеграции</span>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Электронный город</span>
          <span class="ha-mock-pill">1 дверь · 2 камеры</span>
        </div>
      </div>
    </div>
  </div>
</div>`,
  },

  "home-invite": {
    caption:
      "Где нажать в Home Assistant: Инструменты разработчика → Действия → «Пригласить в дом» → выбрать адрес → «Выполнить действие».",
    html: `<div class="ha-mock" role="img" aria-label="Экран «Инструменты разработчика → Действия» для создания приглашения в дом">
  <div class="ha-mock-head">
    <span>Инструменты разработчика → Действия</span>
    <span class="ha-mock-badge is-warn">Только администратор</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-list">
      <div class="ha-mock-row">
        <span class="ha-mock-label">Действие</span>
        <span class="ha-mock-chip">Дом.ру и Электронный город: Пригласить в дом</span>
      </div>
      <div class="ha-mock-row">
        <span class="ha-mock-label">Адрес</span>
        <span class="ha-mock-chip">ул. Примерная, 10 (устройство адреса)</span>
      </div>
      <div class="ha-mock-row">
        <span class="ha-mock-label">Запуск</span>
        <span class="ha-mock-pill is-primary">Выполнить действие</span>
      </div>
    </div>
    <div class="ha-mock-result">
      <div class="ha-mock-kv">
        <strong>Ответ действия</strong>
        <span class="ha-mock-badge">Готово</span>
      </div>
      <div class="ha-mock-kv">
        <code class="ha-mock-kv-key">link:</code>
        <code class="ha-mock-kv-val">https://myhome.proptech.ru/invite/…</code>
      </div>
      <div class="ha-mock-kv">
        <code class="ha-mock-kv-key">message:</code>
        <span class="ha-mock-kv-val">Приглашение в дом (действует 30 минут)</span>
      </div>
    </div>
  </div>
</div>`,
  },
};

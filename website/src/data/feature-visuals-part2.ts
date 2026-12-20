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
    <span class="ha-mock-badge">Медиабраузер HA</span>
  </div>
  <div class="ha-mock-row">
    <span class="ha-mock-chip">Дом</span>
    <span class="ha-mock-chip">Подъезд 2</span>
    <span class="ha-mock-chip">Сегодня</span>
  </div>
  <div class="ha-mock-tree">
    <div class="ha-mock-row">
      <span class="ha-mock-badge" style="color:var(--warn)">● Идёт запись</span>
      <span>14:25 · с начала события</span>
      <span class="ha-mock-pill">Смотреть</span>
    </div>
    <div class="ha-mock-row">
      <span>14:22 · Движение</span>
      <span class="ha-mock-chip">42 сек</span>
      <span class="ha-mock-pill">MP4</span>
    </div>
    <div class="ha-mock-row">
      <span>11:08 · Движение</span>
      <span class="ha-mock-chip">1 мин 15 сек</span>
      <span class="ha-mock-pill">MP4</span>
    </div>
  </div>
</div>`,
  },

  frigate: {
    caption:
      "Интеграция сама обновляет истекающие ссылки оператора в go2rtc, а Frigate держит постоянный локальный RTSP-поток без обрывов.",
    html: `<div class="ha-mock" role="img" aria-label="Схема публикации камеры оператора во Frigate через go2rtc">
  <div class="ha-mock-head">
    <span>Публикация RTSP для Frigate / NVR</span>
    <span class="ha-mock-badge" style="color:var(--success)">Автообновление</span>
  </div>
  <div class="ha-mock-flow">
    <div class="ha-mock-step">
      <strong>Камера оператора</strong>
      <span>Временная ссылка</span>
    </div>
    <div class="ha-mock-step">
      <strong>Интеграция HA</strong>
      <span>Обновляет токен каждые 28,5 мин</span>
    </div>
    <div class="ha-mock-step">
      <strong>go2rtc</strong>
      <code>rtsp://…/eg_&lt;id&gt;</code>
    </div>
    <div class="ha-mock-step">
      <strong>Frigate / NVR</strong>
      <span>Стабильный RTSP</span>
    </div>
  </div>
  <div class="ha-mock-result">
    <div class="ha-mock-row">
      <span>Датчик «Опубликованные RTSP-потоки»</span>
      <span class="ha-mock-pill">Готово · 2 потока</span>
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
    <span class="ha-mock-badge">Датчики</span>
  </div>
  <div class="ha-mock-row">
    <span>Баланс аккаунта</span>
    <strong class="ha-mock-pill" style="color:var(--success)">650 ₽</strong>
  </div>
  <div class="ha-mock-row">
    <span>Дней до блокировки</span>
    <strong class="ha-mock-pill" style="color:var(--warn)">4 дн.</strong>
  </div>
  <div class="ha-mock-row">
    <span>Аккаунт заблокирован</span>
    <span class="ha-mock-chip">Выкл</span>
  </div>
  <div class="ha-mock-result">
    <span class="ha-mock-chip">amount_sum</span>
    <span class="ha-mock-chip">target_date</span>
    <span class="ha-mock-chip">payment_link</span>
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
  <div class="ha-mock-row">
    <span>Не беспокоить</span>
    <span class="ha-mock-toggle" data-state="on" style="color:var(--accent)">Вкл</span>
  </div>
  <div class="ha-mock-row">
    <span>Без звонков с домофона</span>
    <span class="ha-mock-toggle" data-state="on" style="color:var(--accent)">Вкл</span>
  </div>
  <div class="ha-mock-row">
    <span>Без уведомлений от УК</span>
    <span class="ha-mock-toggle" data-state="off" style="color:var(--ink-2)">Выкл</span>
  </div>
</div>`,
  },

  "multi-address": {
    caption:
      "Две записи интеграции и три адреса в одном Home Assistant: договоры Дом.ру и Электронного города работают бок о бок.",
    html: `<div class="ha-mock" role="img" aria-label="Несколько договоров и адресов в одном Home Assistant">
  <div class="ha-mock-head">
    <span>Дом.ру и Электронный город</span>
    <span class="ha-mock-badge">2 записи · 3 адреса</span>
  </div>
  <div class="ha-mock-tree">
    <div class="ha-mock-row">
      <strong>Квартира</strong>
      <span class="ha-mock-chip">Дом.ру</span>
      <span class="ha-mock-pill">2 двери · 3 камеры</span>
    </div>
    <div class="ha-mock-row">
      <strong>Дача</strong>
      <span class="ha-mock-chip">Дом.ру</span>
      <span class="ha-mock-pill">1 калитка · 1 камера</span>
    </div>
    <div class="ha-mock-row">
      <strong>Дом родителей</strong>
      <span class="ha-mock-chip">Электронный город</span>
      <span class="ha-mock-pill">1 дверь · 2 камеры</span>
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
    <span class="ha-mock-badge" style="color:var(--warn)">Только администратор</span>
  </div>
  <div class="ha-mock-row">
    <span>Действие</span>
    <span class="ha-mock-chip">Дом.ру и Электронный город: Пригласить в дом</span>
  </div>
  <div class="ha-mock-row">
    <span>Адрес</span>
    <span class="ha-mock-chip">ул. Примерная, 10 (устройство адреса)</span>
  </div>
  <div class="ha-mock-row">
    <span>Запуск</span>
    <span class="ha-mock-pill" style="color:var(--accent)">Выполнить действие</span>
  </div>
  <div class="ha-mock-result">
    <div class="ha-mock-row">
      <strong>Ответ</strong>
      <span class="ha-mock-badge" style="color:var(--success)">Готово</span>
    </div>
    <div class="ha-mock-row">
      <code>link:</code>
      <code>https://myhome.proptech.ru/invite/…</code>
    </div>
    <div class="ha-mock-row">
      <code>message:</code>
      <span>Приглашение в дом (действует 30 минут)</span>
    </div>
  </div>
</div>`,
  },
};

// Визуальные иллюстрации и макеты интерфейса для первых шести страниц
// возможностей (вынесены из features-part1.ts ради читаемости и лимита строк).
// Используются только реальные скриншоты из public/assets/ с префиксом %ROOT%
// и общие классы .ha-mock* / .ntf* без жёстко заданных цветов и inline-скриптов.
import type { FeatureVisual } from "./feature-types";

export type FeaturePart1Id =
  | "video"
  | "unlock"
  | "ring-notifications"
  | "alice"
  | "talk"
  | "call-history";

export const FEATURE_VISUALS_PART_1: Readonly<Record<FeaturePart1Id, FeatureVisual>> = {
  video: {
    caption:
      "Камеры домофона, калитки, двора и соседних подъездов появляются в Home Assistant автоматически — как отдельные сущности camera.",
    html: `<div class="ha-mock" role="img" aria-label="Макет списка камер адреса в Home Assistant: домофон, калитка, двор и соседний подъезд">
  <div class="ha-mock-head">
    <span>Камеры адреса · Home Assistant</span>
    <span class="ha-mock-badge">go2rtc · со звуком</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-list">
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Подъезд 2</strong>
          <code>camera.podezd</code>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Домофон</span>
          <span class="ha-mock-pill">Видео + звук</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Калитка во двор</strong>
          <code>camera.kalitka</code>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Калитка</span>
          <span class="ha-mock-pill">Видео + звук</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Двор и парковка</strong>
          <code>camera.dvor</code>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Общая камера</span>
          <span class="ha-mock-pill is-ok">Прямой поток</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Соседний подъезд</strong>
          <code>camera.sosednii_podezd</code>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Соседние подъезды</span>
          <span class="ha-mock-pill is-muted">Только видео</span>
        </div>
      </div>
    </div>
  </div>
</div>`,
  },

  unlock: {
    caption:
      "Замки подъезда и калиток работают как обычные сущности lock, а в карточке вызова открытие защищено сдвигом от случайного касания.",
    html: `<div class="ha-mock" role="img" aria-label="Макет управления дверями в Home Assistant: список замков и защищённый слайдер открытия двери">
  <div class="ha-mock-head">
    <span>Двери адреса · Home Assistant</span>
    <span class="ha-mock-badge is-accent">lock.unlock</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-list">
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Подъезд 2 · Замок</strong>
          <code>lock.podezd_lock</code>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-chip">Закрыт</span>
          <span class="ha-mock-pill is-primary">Открыть</span>
        </div>
      </div>
      <div class="ha-mock-row">
        <div class="ha-mock-meta">
          <strong>Внешняя калитка · Замок</strong>
          <code>lock.kalitka</code>
        </div>
        <div class="ha-mock-tags">
          <span class="ha-mock-pill is-ok">Открыт · 5 с</span>
          <span class="ha-mock-chip">Защёлка</span>
        </div>
      </div>
    </div>
    <div class="ha-mock-slider">
      <span>Сдвиньте, чтобы открыть →</span>
      <span class="ha-mock-badge">Без случайного тапа</span>
    </div>
    <div class="ha-mock-flow">
      <div class="ha-mock-step">
        <strong>1. Открытие при звонке</strong>
        <span>Из карточки, пуша или голосом</span>
      </div>
      <div class="ha-mock-step">
        <strong>2. Замок открыт</strong>
        <span>Защёлка срабатывает на ~5 с</span>
      </div>
      <div class="ha-mock-step">
        <strong>3. Вызов снят</strong>
        <span>Звонок завершается и на панели</span>
      </div>
    </div>
  </div>
</div>`,
  },

  "ring-notifications": {
    caption:
      "Пример уведомления Home Assistant Companion при входящем звонке: мгновенный пуш по FCM с кадром камеры и кнопкой «Открыть дверь».",
    html: `<div class="ha-mock-flow" role="img" aria-label="Цепочка доставки звонка: FCM push без опроса, событие ring меньше секунды, пуш или колонка">
  <div class="ha-mock-step">
    <strong>FCM push</strong>
    <span>Без облачного опроса</span>
  </div>
  <div class="ha-mock-step">
    <strong>Событие ring</strong>
    <span>Меньше секунды до HA</span>
  </div>
  <div class="ha-mock-step">
    <strong>Автоматизация</strong>
    <span>Пуш · Свет · Колонка</span>
  </div>
</div>
<div class="ntf" role="img" aria-label="Макет уведомления Home Assistant о звонке в домофон с кадром камеры и кнопкой открытия двери">
  <div class="ntf-h">
    <span>Home Assistant</span>
    <span class="ntf-dot">·</span>
    <span>сейчас</span>
  </div>
  <div class="ntf-t">🔔 Звонок в домофон</div>
  <div class="ntf-s">Подъезд 2</div>
  <div class="ntf-img">
    <img src="%ROOT%assets/guest.jpg" alt="Кадр с камеры домофона в уведомлении Home Assistant (сгенерированный гость)" loading="lazy" width="1280" height="720" />
  </div>
  <div class="ntf-a">
    <span>🔓 Открыть дверь</span>
  </div>
</div>`,
  },

  alice: {
    caption:
      "Яндекс Станция приглушает музыку, объявляет звонящую дверь, играет мелодию и ждёт команду «Алиса, открой» или «Алиса, сброс».",
    html: `<div class="ha-mock" role="img" aria-label="Макет сценария звонка домофона на Яндекс Станции: объявление, мелодия и голосовые команды Алисе">
  <div class="ha-mock-head">
    <span>Яндекс Станция · Гостиная и Кухня</span>
    <span class="ha-mock-badge">Локальный режим</span>
  </div>
  <div class="ha-mock-body">
    <div class="ha-mock-flow">
      <div class="ha-mock-step">
        <strong>Пауза музыки</strong>
        <span>Громкость 40 %</span>
      </div>
      <div class="ha-mock-step">
        <strong>Мелодия</strong>
        <span>doorbell_ring.mp3</span>
      </div>
      <div class="ha-mock-step">
        <strong>Окно ответа</strong>
        <span>Звонок + 2 мин</span>
      </div>
    </div>
    <div class="ha-mock-chat">
      <div class="ha-mock-bubble">
        <strong>Алиса:</strong> «Звонок в домофон. Подъезд 2»
      </div>
      <div class="ha-mock-bubble is-user">
        <strong>Вы:</strong> «Алиса, открой»
      </div>
      <div class="ha-mock-bubble">
        <strong>Алиса:</strong> «Открываю» · замок открыт, музыка и громкость возвращаются
      </div>
    </div>
    <div class="ha-mock-result">
      <div class="ha-mock-kv">
        <span class="ha-mock-kv-key"><strong>«Алиса, сброс»</strong> — выключает мелодию и снимает вызов</span>
        <span class="ha-mock-pill">hangup</span>
      </div>
    </div>
  </div>
</div>`,
  },

  talk: {
    caption:
      "Карточка eg-intercom-call-card в тёмной и светлой теме Home Assistant: видео гостя, сдвиг для открытия двери, микрофон, звук и отбой.",
    html: `<img class="shot-d" src="%ROOT%assets/wall-panel.jpg" alt="Карточка экрана вызова eg-intercom-call-card в тёмной теме: видео гостя, слайдер «Открыть дверь», микрофон, звук и завершение (демонстрация)" loading="lazy" width="1280" height="704" /><img class="shot-l" src="%ROOT%assets/wall-panel-light.jpg" alt="Карточка экрана вызова eg-intercom-call-card в светлой теме: видео гостя, слайдер «Открыть дверь», микрофон, звук и завершение (демонстрация)" loading="lazy" width="1280" height="704" />`,
  },

  "call-history": {
    caption:
      "Карточка eg-event-history-card в тёмной и светлой теме: принятые и пропущенные звонки по дням, фильтр устройств и догрузка старых страниц.",
    html: `<img class="shot-d" src="%ROOT%assets/history.png" alt="Карточка истории звонков eg-event-history-card в тёмной теме: принятые и пропущенные вызовы по дням с фильтром устройств (демонстрация)" loading="lazy" width="1280" height="704" /><img class="shot-l" src="%ROOT%assets/history-light.png" alt="Карточка истории звонков eg-event-history-card в светлой теме: принятые и пропущенные вызовы по дням с фильтром устройств (демонстрация)" loading="lazy" width="1280" height="704" />`,
  },
};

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
    <strong>Камеры адреса · Home Assistant</strong>
    <span class="ha-mock-badge">go2rtc · со звуком</span>
  </div>
  <div class="ha-mock-row">
    <div>
      <strong>Подъезд 2</strong>
      <div><code>camera.podezd</code></div>
    </div>
    <div>
      <span class="ha-mock-chip">Домофон</span>
      <span class="ha-mock-pill">Видео + звук</span>
    </div>
  </div>
  <div class="ha-mock-row">
    <div>
      <strong>Калитка во двор</strong>
      <div><code>camera.kalitka</code></div>
    </div>
    <div>
      <span class="ha-mock-chip">Калитка</span>
      <span class="ha-mock-pill">Видео + звук</span>
    </div>
  </div>
  <div class="ha-mock-row">
    <div>
      <strong>Двор и парковка</strong>
      <div><code>camera.dvor</code></div>
    </div>
    <div>
      <span class="ha-mock-chip">Общая камера</span>
      <span class="ha-mock-pill">Прямой поток</span>
    </div>
  </div>
  <div class="ha-mock-row">
    <div>
      <strong>Соседний подъезд</strong>
      <div><code>camera.sosednii_podezd</code></div>
    </div>
    <div>
      <span class="ha-mock-chip">Соседние подъезды</span>
      <span class="ha-mock-pill">Только видео</span>
    </div>
  </div>
</div>`,
  },

  unlock: {
    caption:
      "Замки подъезда и калиток работают как обычные сущности lock, а в карточке вызова открытие защищено сдвигом от случайного касания.",
    html: `<div class="ha-mock" role="img" aria-label="Макет управления дверями в Home Assistant: список замков и защищённый слайдер открытия двери">
  <div class="ha-mock-head">
    <strong>Двери адреса · Home Assistant</strong>
    <span class="ha-mock-badge">lock.unlock</span>
  </div>
  <div class="ha-mock-row">
    <div>
      <strong>Подъезд 2 · Замок</strong>
      <div><code>lock.podezd_lock</code></div>
    </div>
    <div>
      <span class="ha-mock-chip">Закрыт</span>
      <span class="ha-mock-pill">Открыть</span>
    </div>
  </div>
  <div class="ha-mock-row">
    <div>
      <strong>Внешняя калитка · Замок</strong>
      <div><code>lock.kalitka</code></div>
    </div>
    <div>
      <span class="ha-mock-chip">Открыт · 5 с</span>
      <span class="ha-mock-pill">Защёлка</span>
    </div>
  </div>
  <div class="ha-mock-slider">
    <span>Сдвиньте, чтобы открыть дверь →</span>
    <span class="ha-mock-badge">Защита от случайного нажатия</span>
  </div>
  <div class="ha-mock-flow">
    <span class="ha-mock-step">Открытие во время звонка</span>
    <span class="ha-mock-step">Дверь открыта</span>
    <span class="ha-mock-step">Звонок завершён и на панели</span>
  </div>
</div>`,
  },

  "ring-notifications": {
    caption:
      "Пример уведомления Home Assistant Companion при входящем звонке: мгновенный пуш по FCM с кадром камеры и кнопкой «Открыть дверь».",
    html: `<div class="ha-mock" role="img" aria-label="Макет уведомления Home Assistant о звонке в домофон с кадром камеры и кнопкой открытия двери">
  <div class="ha-mock-flow">
    <span class="ha-mock-step">FCM push без опроса</span>
    <span class="ha-mock-step">event: ring (меньше 1 с)</span>
    <span class="ha-mock-step">Пуш · Свет · Колонка</span>
  </div>
  <div class="ntf">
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
  </div>
</div>`,
  },

  alice: {
    caption:
      "Яндекс Станция приглушает музыку, объявляет звонящую дверь, играет мелодию и ждёт команду «Алиса, открой» или «Алиса, сброс».",
    html: `<div class="ha-mock" role="img" aria-label="Макет сценария звонка домофона на Яндекс Станции: объявление, мелодия и голосовые команды Алисе">
  <div class="ha-mock-head">
    <strong>Яндекс Станция · Гостиная и Кухня</strong>
    <span class="ha-mock-badge">Локальный режим</span>
  </div>
  <div class="ha-mock-flow">
    <span class="ha-mock-step">Музыка на паузу · 40 %</span>
    <span class="ha-mock-step">Мелодия doorbell_ring.mp3</span>
    <span class="ha-mock-step">Окно открытия: звонок + 2 мин</span>
  </div>
  <div class="ha-mock-bubble">
    <strong>Алиса:</strong> «Звонок в домофон. Подъезд 2»
  </div>
  <div class="ha-mock-bubble">
    <strong>Вы:</strong> «Алиса, открой»
  </div>
  <div class="ha-mock-bubble">
    <strong>Алиса:</strong> «Открываю» · замок открыт, музыка и громкость возвращаются
  </div>
  <div class="ha-mock-row">
    <div>
      <strong>Голосовой отбой</strong>
      <div>«Алиса, сброс» выключает мелодию и снимает вызов</div>
    </div>
    <span class="ha-mock-pill">hangup</span>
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

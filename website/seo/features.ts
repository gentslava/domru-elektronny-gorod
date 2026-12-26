// Страницы возможностей: хаб `features/`, 12 страниц `features/<id>/` и
// единая сетка `#features` на главной и страницах операторов. HTML собирается
// при сборке из src/data/features.ts — второй копии текста нет.
import { AUTOMATIONS, type AutomationRecipe } from "../src/data/automations";
import {
  FEATURE_CATEGORIES,
  FEATURES,
  featureCardSummary,
  type FeatureEntry,
  type FeatureOperator,
} from "../src/data/features";
import { codeBlockHtml } from "../src/lib/code-markup";
import { icon } from "../src/lib/icons";
import {
  DESCRIPTION_MAX,
  FEATURES_PATH,
  SCENARIOS_PATH,
  SOFTWARE_APPLICATION,
  TITLE_MAX,
} from "./config";
import { scenarioCard } from "./scenarios";
import {
  BRANDS,
  breadcrumbLd,
  crumbsHtml,
  esc,
  fitSentences,
  iconHtml,
  shell,
  virtualPagesPlugin,
} from "./shell";

/** Сколько возможностей предлагает блок «Другие возможности». */
const MORE_COUNT = 6;
/** Метка единой сетки возможностей в разметке главной и операторов. */
export const FEATURES_GRID_MARKER = "<!-- eg:features-grid -->";

const VALID_OPERATORS = new Set<FeatureOperator>(["home", "domru", "eg"]);
const AUTOMATIONS_BY_ID = new Map<string, AutomationRecipe>(
  AUTOMATIONS.map((recipe) => [recipe.id, recipe]),
);

export const featureUrl = (feature: FeatureEntry): string =>
  `%SITE_URL%${FEATURES_PATH}${feature.id}/`;

const categoryTitleOf = (feature: FeatureEntry): string =>
  FEATURE_CATEGORIES.find((c) => c.id === feature.category)?.title ?? "";

/**
 * title страницы возможности: запрос, бренды и Home Assistant; если с брендами
 * длиннее TITLE_MAX — без брендов (они остаются в description и на странице).
 */
export function featureTitle(feature: FeatureEntry): string {
  const title = [
    `${feature.seo} — ${BRANDS} в Home Assistant`,
    `${feature.seo} — Home Assistant`,
  ].find((t) => t.length <= TITLE_MAX);
  if (!title) {
    throw new Error(`Возможности: seo «${feature.seo}» не помещается в title (${TITLE_MAX})`);
  }
  return title;
}

const DESCRIPTION_TAIL = `Интеграция ${BRANDS} для Home Assistant.`;
const SHORT_TAIL = `Home Assistant: ${BRANDS}.`;

/**
 * description: целые предложения вводного абзаца и бренды в пределах
 * DESCRIPTION_MAX. Если первое предложение слишком длинное, берётся короткий
 * хвост или описание карточки, чтобы сниппет всегда оставался целым.
 */
export function featureDescription(feature: FeatureEntry): string {
  const desc =
    fitSentences(feature.lead, DESCRIPTION_TAIL, DESCRIPTION_MAX) ??
    fitSentences(feature.lead, SHORT_TAIL, DESCRIPTION_MAX) ??
    fitSentences(feature.cardSummary, SHORT_TAIL, DESCRIPTION_MAX);
  if (!desc) {
    throw new Error(`Возможности: описание «${feature.id}» не помещается в description (${DESCRIPTION_MAX})`);
  }
  return desc;
}

/** Карточка-ссылка на возможность (для хаба и блока «Другие возможности»). */
function featureLinkCard(feature: FeatureEntry, href: string): string {
  return `<li><a class="scn-card" href="${href}">${iconHtml(feature.icon, feature.color)}<span><span class="scn-card-t">${esc(feature.title)}</span><span class="scn-card-s">${esc(feature.cardSummary)}</span></span></a></li>`;
}

/* ---------------- Страница возможности ---------------- */

/** Возможности для блока «Другие возможности»: следующие по списку, по кругу. */
export function moreFeatures(feature: FeatureEntry): FeatureEntry[] {
  const index = FEATURES.findIndex((f) => f.id === feature.id);
  return Array.from(
    { length: Math.min(MORE_COUNT, FEATURES.length - 1) },
    (_, i) => FEATURES[(index + 1 + i) % FEATURES.length] as FeatureEntry,
  );
}

export function featureJsonLd(feature: FeatureEntry): unknown[] {
  const url = featureUrl(feature);
  return [
    breadcrumbLd([
      { name: "Домофон в Home Assistant", url: "%SITE_URL%" },
      { name: "Возможности", url: `%SITE_URL%${FEATURES_PATH}` },
      { name: feature.title, url },
    ]),
    {
      "@context": "https://schema.org",
      "@type": "TechArticle",
      headline: feature.seo,
      alternativeHeadline: feature.title,
      description: feature.lead,
      url,
      inLanguage: "ru",
      about: {
        "@type": "SoftwareApplication",
        name: SOFTWARE_APPLICATION.name,
        url: "%SITE_URL%",
      },
      isPartOf: { "@type": "CollectionPage", url: `%SITE_URL%${FEATURES_PATH}` },
    },
  ];
}

function renderRelatedScenarios(ids: string[], root: string): string {
  if (!ids.length) return "";
  const cards = ids
    .map((id) => {
      const recipe = AUTOMATIONS_BY_ID.get(id);
      if (!recipe) {
        throw new Error(`Возможности: неизвестный связанный сценарий «${id}»`);
      }
      return scenarioCard(recipe, `${root}${SCENARIOS_PATH}${recipe.id}/`);
    })
    .join("\n          ");
  return `
    <section class="station" id="scenarios" aria-label="Готовые сценарии">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Готовые сценарии</h2>
        <ul class="scn-cards">
          ${cards}
        </ul>
      </div>
    </section>`;
}

function renderExampleSection(feature: FeatureEntry): string {
  if (!feature.exampleCode) return "";
  return `
    <section class="station" id="example" aria-label="Пример конфигурации">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>${esc(feature.exampleCode.title)}</h2>
        <p class="lead">${esc(feature.exampleCode.note)}</p>
        <div class="feat-code">
          ${codeBlockHtml(feature.exampleCode.yaml, feature.id)}
        </div>
      </div>
    </section>`;
}

function renderFaqSection(feature: FeatureEntry): string {
  if (!feature.faq.length) return "";
  const items = feature.faq
    .map(
      (item) =>
        `<details>
            <summary>${esc(item.question)}</summary>
            <div class="faq-a"><p>${esc(item.answer)}</p></div>
          </details>`,
    )
    .join("\n          ");
  return `
    <section class="station" id="faq" aria-label="Частые вопросы">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Частые вопросы</h2>
        <div class="faq-list">
          ${items}
        </div>
      </div>
    </section>`;
}

export function renderFeaturePage(feature: FeatureEntry): string {
  const root = "../../";
  const visualHtml = feature.visual.html.replaceAll("%ROOT%", root);
  const whereItems = feature.whereInHa.items
    .map((item) => `<li>${esc(item)}</li>`)
    .join("\n            ");
  const steps = feature.steps
    .map(
      (step) => `<li>
            <h3>${esc(step.title)}</h3>
            ${step.path ? `<p class="feat-step-path">${esc(step.path)}</p>\n            ` : ""}<p>${esc(step.text)}</p>
          </li>`,
    )
    .join("\n          ");
  const notes = feature.goodToKnow
    .map((note) => `<li>${esc(note)}</li>`)
    .join("\n          ");
  const more = moreFeatures(feature)
    .map((other) => featureLinkCard(other, `../${other.id}/`))
    .join("\n          ");

  const main = `
    <section class="hero hero-sub feat-hero" id="hero" aria-label="Возможность">
      <div class="wrap">
        ${crumbsHtml([
          { name: "Домофон в Home Assistant", href: root },
          { name: "Возможности", href: "../" },
          { name: feature.title },
        ])}
        <div class="scn-title">${iconHtml(feature.icon, feature.color, true)}<h1>${esc(feature.seo)}</h1></div>
        <p class="lead">${esc(feature.lead)}</p>
        <div class="hero-badges"><span class="badge">${esc(categoryTitleOf(feature))}</span><span class="chip">${BRANDS}</span></div>
      </div>
    </section>

    <section class="station" id="visual" aria-label="Как это выглядит">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <figure class="feat-visual-wrap">
          <div class="feat-visual">${visualHtml}</div>
          <figcaption>${esc(feature.visual.caption)}</figcaption>
        </figure>
      </div>
    </section>

    <section class="station" id="where" aria-label="Где найти в Home Assistant">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Где найти в Home Assistant</h2>
        <div class="feat-where">
          <p class="feat-path">${esc(feature.whereInHa.menuPath)}</p>
          <p class="feat-where-summary">${esc(feature.whereInHa.summary)}</p>
          <ul class="feat-where-list">
            ${whereItems}
          </ul>
        </div>
      </div>
    </section>

    <section class="station" id="steps" aria-label="Как это работает и как настроить">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Как это работает и как настроить</h2>
        <ol class="steps feat-steps">
          ${steps}
        </ol>
      </div>
    </section>
${renderExampleSection(feature)}
    <section class="station" id="notes" aria-label="Важно знать">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Важно знать</h2>
        <ul class="feat-notes">
          ${notes}
        </ul>
      </div>
    </section>
${renderRelatedScenarios(feature.relatedScenarios, root)}${renderFaqSection(feature)}
    <section class="station" id="more" aria-label="Другие возможности">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>Другие возможности</h2>
        <ul class="scn-cards">
          ${more}
        </ul>
        <p class="scn-all"><a href="../">Все возможности — ${FEATURES.length}</a></p>
      </div>
    </section>
`;

  return shell({
    root,
    path: `${FEATURES_PATH}${feature.id}/`,
    title: featureTitle(feature),
    description: featureDescription(feature),
    ogTitle: feature.seo,
    jsonLd: featureJsonLd(feature),
    main,
  });
}

/* ---------------- Хаб возможностей ---------------- */

export const FEATURES_HUB_TITLE =
  "Возможности интеграции Дом.ру и Электронного города в Home Assistant";
export const FEATURES_HUB_H1 = "Возможности интеграции в Home Assistant";
export const FEATURES_HUB_DESCRIPTION =
  "Все 12 возможностей интеграции Дом.ру и Электронного города для Home Assistant: звонки, видео и разговор с гостем, открытие двери, Алиса, архив, Frigate, баланс и тишина.";

function hubOrderedFeatures(): FeatureEntry[] {
  return FEATURE_CATEGORIES.flatMap((cat) =>
    FEATURES.filter((feature) => feature.category === cat.id),
  );
}

export function featureHubJsonLd(): unknown[] {
  const url = `%SITE_URL%${FEATURES_PATH}`;
  return [
    breadcrumbLd([
      { name: "Домофон в Home Assistant", url: "%SITE_URL%" },
      { name: "Возможности", url },
    ]),
    {
      "@context": "https://schema.org",
      "@type": "CollectionPage",
      name: FEATURES_HUB_H1,
      description: FEATURES_HUB_DESCRIPTION,
      url,
      inLanguage: "ru",
      mainEntity: {
        "@type": "ItemList",
        itemListElement: hubOrderedFeatures().map((f, i) => ({
          "@type": "ListItem",
          position: i + 1,
          name: f.title,
          url: featureUrl(f),
        })),
      },
    },
  ];
}

export function renderFeatureHub(): string {
  const groups = FEATURE_CATEGORIES.map((category) => {
    const items = FEATURES.filter((f) => f.category === category.id);
    if (!items.length) return "";
    return `
    <section class="station" id="cat-${category.id}" aria-label="${esc(category.title)}">
      <div class="wrap" data-reveal>
        <i class="node" aria-hidden="true"></i>
        <h2>${esc(category.title)}</h2>
        <p class="lead">${esc(category.lead)}</p>
        <ul class="scn-cards feat-hub-cards">
          ${items.map((f) => featureLinkCard(f, `./${f.id}/`)).join("\n          ")}
        </ul>
      </div>
    </section>`;
  }).join("\n");

  const main = `
    <section class="hero hero-sub feat-hero" id="hero" aria-label="Главное">
      <div class="wrap">
        ${crumbsHtml([{ name: "Домофон в Home Assistant", href: "../" }, { name: "Возможности" }])}
        <h1>${FEATURES_HUB_H1}</h1>
        <p class="lead">Подробно о каждой функции интеграции «${BRANDS}»: где найти в интерфейсе Home Assistant, как настроить и какие ограничения важно знать.</p>
      </div>
    </section>
${groups}
`;

  return shell({
    root: "../",
    path: FEATURES_PATH,
    title: FEATURES_HUB_TITLE,
    description: FEATURES_HUB_DESCRIPTION,
    ogTitle: FEATURES_HUB_H1,
    jsonLd: featureHubJsonLd(),
    main,
  });
}

/* ---------------- Единая сетка #features на главной и страницах операторов ---------------- */

/**
 * Подставляет 12 кликабельных карточек возможностей вместо маркера
 * `<!-- eg:features-grid -->` на главной и страницах операторов.
 */
export function renderFeaturesGrid(html: string): string {
  if (!html.includes(FEATURES_GRID_MARKER)) return html;
  const match = html.match(/<div class="feat-cols"([^>]*)>\s*<!-- eg:features-grid -->/);
  const attrs = match?.[1] ?? "";
  const base = attrs.match(/\bdata-features="([^"]+)"/)?.[1];
  const operator = attrs.match(/\bdata-operator="([^"]+)"/)?.[1] as FeatureOperator | undefined;
  if (!match || !base || !operator || !VALID_OPERATORS.has(operator)) {
    throw new Error(
      `Возможности: метка ${FEATURES_GRID_MARKER} должна стоять в <div class="feat-cols" data-features="…" data-operator="home|domru|eg">`,
    );
  }
  const cards = FEATURES.map((feature) => {
    const summary = featureCardSummary(feature, operator);
    return (
      `<a class="feat feat-link" href="${base}${feature.id}/">` +
      `<span class="ic" style="--c:${feature.color}" aria-hidden="true">${icon(feature.icon)}</span>` +
      `<h3>${esc(feature.title)}</h3>` +
      `<p>${esc(summary)}</p>` +
      `<span class="feat-more">Подробнее <span aria-hidden="true">→</span></span>` +
      `</a>`
    );
  }).join("");
  return html.replace(FEATURES_GRID_MARKER, cards);
}

/** Строки llms.txt: страница каждой возможности и её описание. */
export const featureLlmsList = (): string =>
  FEATURES.map((f) => `- [${f.seo}](${featureUrl(f)}): ${f.lead}`).join("\n");

/* ---------------- Плагин ---------------- */

/** Разметка сгенерированной страницы возможностей по её пути от корня сайта. */
export function featureSource(path: string): string | undefined {
  if (path === FEATURES_PATH) return renderFeatureHub();
  const feature = FEATURES.find((f) => `${FEATURES_PATH}${f.id}/` === path);
  return feature ? renderFeaturePage(feature) : undefined;
}

/**
 * Плагин страниц возможностей и единой сетки `#features`.
 */
export const featurePages = () =>
  virtualPagesPlugin({
    name: "eg-feature-pages",
    prefix: FEATURES_PATH,
    source: featureSource,
    transformHtml: renderFeaturesGrid,
  });
